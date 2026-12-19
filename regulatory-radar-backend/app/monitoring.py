# monitoring.py — sbor publikacij iz istochnikov (RSS, Atom, JSON) i planirovshchik
import hashlib
import json
import logging
import threading
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit
from uuid import NAMESPACE_URL, uuid5

import httpx

from . import config, db, pravo, security
from .edition_recheck import recheck_effective_editions
from .official_editions import sync_official_catalog
from .publication_impact import check_published_impacts

logger = logging.getLogger(__name__)


OFFICIAL_SOURCES = {
    "official-cbr": ("Банк России", "https://cbr.ru/rss/navr"),
    "official-pravo-federal": (
        "Портал правовой информации · Федеральные законы и акты Президента",
        "https://publication.pravo.gov.ru/api/rss?block=president&pageSize=100",
    ),
    "official-pravo-government": (
        "Портал правовой информации · Правительство",
        "https://publication.pravo.gov.ru/api/rss?block=government&pageSize=100",
    ),
}


def register_official_sources():
    for source_id, (name, url) in OFFICIAL_SOURCES.items():
        db.create_source({
            "id": source_id,
            "org_id": "official-publications",
            "name": name,
            "url": url,
            "interval_hours": 6,
            "created_by": None,
            "created_at": db.sejchas_utc(),
        }, if_missing=True)


def _official_date(value: str | None) -> str | None:
    if not value:
        return None
    for parse in (datetime.fromisoformat, parsedate_to_datetime):
        try:
            return parse(value).date().isoformat()
        except (TypeError, ValueError, OverflowError):
            continue
    try:
        return datetime.strptime(value, "%d.%m.%Y").date().isoformat()
    except ValueError:
        return None


def fetch_url(url: str) -> bytes:
    if urlsplit(url).hostname == pravo.HOST:
        content, _ = pravo.get_publication(url, max_bytes=4 * 1024 * 1024)
        return content
    with httpx.Client(timeout=20, follow_redirects=True, headers={"User-Agent": "RegRadar/0.2"}) as client:
        response = client.get(url)
        response.raise_for_status()
        return response.content


def _local(tag: str) -> str:
    return tag.split("}")[-1]


def _child_text(elem, names):
    for child in elem:
        if _local(child.tag) in names:
            return (child.text or "").strip()
    return None


def _child_link(elem):
    for child in elem:
        if _local(child.tag) == "link":
            if child.attrib.get("href"):
                return child.attrib["href"]
            if child.text:
                return child.text.strip()
    return None


class _LinkParser(HTMLParser):
    """Sobiraet ssylki <a href> s tekstom iz HTML-stranicy."""

    def __init__(self, base_url: str = ""):
        super().__init__()
        self.base_url = base_url
        self.links = []
        self._href = None
        self._buf = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            href = dict(attrs).get("href")
            if href:
                self._href = href
                self._buf = []

    def handle_data(self, data):
        if self._href is not None:
            self._buf.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self._href is not None:
            title = " ".join("".join(self._buf).split())
            url = urljoin(self.base_url, self._href)
            if len(title) >= 10 and url.startswith("http"):
                self.links.append({"title": title, "url": url})
            self._href = None
            self._buf = []


def _parse_html(text: str, base_url: str = "") -> list[dict]:
    parser = _LinkParser(base_url)
    try:
        parser.feed(text)
    except Exception:
        return []
    out = []
    seen = set()
    for link in parser.links[:80]:
        if link["url"] in seen:
            continue
        seen.add(link["url"])
        out.append(
            {
                "title": link["title"],
                "url": link["url"],
                "text": "",
                "published_at": None,
                "external_id": link["url"],
            }
        )
    return out


def parse_publikacii(content: bytes, content_type: str = "", base_url: str = "") -> list[dict]:
    """RSS/Atom/JSON -> spisok publikacij {title, url, text, published_at, external_id}."""
    text = content.decode("utf-8", errors="replace").strip()
    if not text:
        return []

    # JSON?
    if "json" in (content_type or "").lower() or text[0] in "[{":
        try:
            data = json.loads(text)
        except Exception:
            data = None
        if data is not None:
            items = data
            if isinstance(data, dict):
                for key in ("items", "results", "news", "publications", "data"):
                    if isinstance(data.get(key), list):
                        items = data[key]
                        break
                else:
                    items = [data] if (data.get("title") or data.get("name")) else []
            out = []
            if isinstance(items, list):
                for it in items:
                    if not isinstance(it, dict):
                        continue
                    title = it.get("title") or it.get("name") or ""
                    url = it.get("url") or it.get("link") or it.get("href") or ""
                    body = (
                        it.get("summary")
                        or it.get("description")
                        or it.get("text")
                        or it.get("content")
                        or ""
                    )
                    if isinstance(body, (dict, list)):
                        body = json.dumps(body, ensure_ascii=False)
                    ext = it.get("id") or it.get("guid") or url or None
                    if not ext and title:
                        ext = "h:" + hashlib.sha1((title + "\n" + str(body)).encode("utf-8")).hexdigest()
                    if title:
                        out.append(
                            {
                                "title": str(title),
                                "url": str(url or ""),
                                "text": str(body or ""),
                                "published_at": it.get("published_at")
                                or it.get("published")
                                or it.get("date")
                                or it.get("pubDate"),
                                "external_id": str(ext) if ext else None,
                            }
                        )
            return out

    # XML (RSS/Atom)
    try:
        root = ET.fromstring(text)
    except Exception:
        return _parse_html(text, base_url)

    out = []
    for item in root.iter():
        if _local(item.tag) not in ("item", "entry"):
            continue
        title = _child_text(item, {"title"})
        link = _child_link(item)
        body = _child_text(item, {"description", "summary", "content"})
        published = _child_text(item, {"pubDate", "published", "updated", "date"})
        guid = _child_text(item, {"guid", "id"})
        ext = guid or link
        if not ext and title:
            ext = "h:" + hashlib.sha1((title + "\n" + (body or "")).encode("utf-8")).hexdigest()
        if title:
            out.append(
                {
                    "title": title,
                    "url": link or "",
                    "text": body or "",
                    "published_at": published,
                    "external_id": ext,
                }
            )
    if not out:
        html_out = _parse_html(text, base_url)
        if html_out:
            return html_out
    return out


def check_source(source_id: str) -> dict:
    source = db.get_source(source_id)
    if not source:
        raise ValueError("Source not found")

    try:
        content = fetch_url(source["url"])
        items = parse_publikacii(content, base_url=source["url"])
        if source_id in OFFICIAL_SOURCES:
            root = ET.fromstring(content)
            if _local(root.tag).lower() not in {"rss", "feed", "rdf"}:
                raise ValueError("Источник вернул ответ в неожиданном формате.")
    except Exception as e:
        db.mark_source_checked(source_id, "error", str(e))
        return {"ok": False, "fetched": 0, "created": 0, "requirement_ids": [], "error": str(e)}

    created_ids = []
    for it in items:
        title = (it.get("title") or "").strip()
        if not title:
            continue
        if source_id in OFFICIAL_SOURCES:
            link = urljoin(source["url"], it.get("url") or "")
            parsed = urlsplit(link)
            if not it.get("url") or parsed.scheme not in {"http", "https"} or parsed.hostname not in {
                "cbr.ru", "www.cbr.ru", "publication.pravo.gov.ru",
            }:
                continue
            it["url"] = link
            it["published_at"] = _official_date(it.get("published_at"))
        ext = it.get("external_id") or it.get("url") or (
            "h:" + hashlib.sha1(title.encode("utf-8")).hexdigest()
        )
        if source_id in {"official-pravo-federal", "official-pravo-government"}:
            number = pravo.publication_number(it["url"])
            if not number:
                continue
            if ext != number and db.get_requirement_by_source(source_id, ext):
                continue
            ext = number
        if db.get_requirement_by_source(source_id, ext):
            continue
        req = {
            "id": str(uuid5(NAMESPACE_URL, f"{source_id}:{ext}")) if source_id in OFFICIAL_SOURCES else security.novyj_id(),
            "title": title,
            "text": it.get("text") or "",
            "source_name": source["name"],
            "source_url": it.get("url") or source["url"],
            "category": source.get("category"),
            "applicability": source.get("applicability"),
            "published_at": it.get("published_at"),
            "effective_at": None,
            "status": "new",
            "source_id": source_id,
            "external_id": ext,
            "created_by": source.get("created_by"),
            "created_at": db.sejchas_utc(),
            "updated_at": None,
        }
        if source_id in OFFICIAL_SOURCES:
            if db.create_requirement(req, if_missing=True):
                created_ids.append(req["id"])
        else:
            db.create_requirement(req)
            created_ids.append(req["id"])

    db.mark_source_checked(source_id, "ok", None)

    if created_ids and source_id not in OFFICIAL_SOURCES:
        _uvedomit_o_novyh(source, len(created_ids))
        db.add_audit(
            source["org_id"],
            source.get("created_by"),
            "monitoring.new",
            "requirement",
            source_id,
            {"created": len(created_ids)},
        )

    return {
        "ok": True,
        "fetched": len(items),
        "created": len(created_ids),
        "requirement_ids": created_ids,
        "error": None,
    }


def _uvedomit_o_novyh(source: dict, count: int):
    for m in db.list_members(source["org_id"]):
        if m.get("role") in ("OWNER", "ORG_ADMIN", "COMPLIANCE_MANAGER"):
            db.add_notification(
                m["user_id"],
                source["org_id"],
                "Новые нормативные публикации",
                f"Источник «{source['name']}»: новых публикаций — {count}",
                "monitoring_new",
            )


def _is_due(source: dict, now: datetime) -> bool:
    last = source.get("last_checked_at")
    if not last:
        return True
    try:
        last_dt = datetime.fromisoformat(last)
    except Exception:
        return True
    if source.get("id") in OFFICIAL_SOURCES and source.get("last_status") == "error":
        return (now - last_dt).total_seconds() >= 900
    interval = int(source.get("interval_hours") or 24)
    if source.get("last_status") == "error":
        # eksponencialnyj backoff pri oshibkah: interval * 2^fail_count, ne bolee nedeli
        fails = int(source.get("fail_count") or 1)
        interval = min(interval * (2 ** min(fails, 5)), 24 * 7)
    return (now - last_dt).total_seconds() >= interval * 3600


_thread = None
_stop = threading.Event()


def _loop(stop_event: threading.Event):
    while not stop_event.is_set():
        try:
            db.cleanup_expired()
            now = datetime.now(timezone.utc)
            for source in db.list_active_sources():
                if _is_due(source, now):
                    try:
                        check_source(source["id"])
                    except Exception:
                        pass
        except Exception:
            pass
        try:
            sync_official_catalog(tuple(OFFICIAL_SOURCES))
        except Exception:
            logger.exception("Не удалось синхронизировать тексты нормативных актов.")
        stop_event.wait(config.MONITORING_TICK_SECONDS)


def _recheck_loop(stop_event: threading.Event):
    while not stop_event.is_set():
        try:
            recheck_effective_editions()
        except Exception:
            logger.exception("Не удалось перепроверить документы по вступившим в силу редакциям.")
        stop_event.wait(config.MONITORING_TICK_SECONDS)


def _impact_loop(stop_event: threading.Event):
    while not stop_event.is_set():
        try:
            check_published_impacts(tuple(OFFICIAL_SOURCES))
        except Exception:
            logger.exception("Не удалось найти документы, затронутые новыми публикациями.")
        stop_event.wait(config.MONITORING_TICK_SECONDS)


def start_scheduler():
    global _thread, _stop
    if _thread and _thread.is_alive():
        return
    _stop = threading.Event()
    _thread = threading.Thread(target=_loop, args=(_stop,), name="regradar-monitoring", daemon=True)
    _thread.start()
    threading.Thread(target=_recheck_loop, args=(_stop,), name="regradar-norm-recheck", daemon=True).start()
    threading.Thread(target=_impact_loop, args=(_stop,), name="regradar-publication-impact", daemon=True).start()


def stop_scheduler():
    _stop.set()
