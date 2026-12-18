"""Import source texts from official publication records and version tracked legal provisions."""

import hashlib
import logging
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from html import unescape
from io import BytesIO
from urllib.parse import urldefrag, urljoin, urlsplit

import httpx
from pypdf import PdfReader
from pypdf.errors import PyPdfError

from . import db, official_rules, pravo

logger = logging.getLogger(__name__)

_MONTHS = "января февраля марта апреля мая июня июля августа сентября октября ноября декабря".split()
_DATE = rf"(?:[«\"]?\d{{1,2}}[»\"]?\s+(?:{'|'.join(_MONTHS)})\s+\d{{4}}\s+года|\d{{1,2}}\.\d{{1,2}}\.\d{{4}})"
_ENTRY = re.compile(
    r"\bнастоящ[а-я]+\s+(?:федеральный закон|закон|указание|положение|постановление|указ)\s+"
    rf"вступает\s+в\s+силу\s+(?:с\s+)?(?P<date>{_DATE})(?P<tail>[^.?!]*)", re.I,
)
_RELATIVE_ENTRY = re.compile(
    r"\bнастоящ[а-я]+\s+(?:федеральный закон|закон|указание|положение|постановление|указ)\s+"
    r"вступает\s+в\s+силу\s+(?P<when>по истечении\s+(?P<days>\d{1,3})\s+"
    r"(?:календарных\s+)?дней\s+(?:после|со)\s+дня|со дня)\s+"
    r"(?:его\s+)?официального\s+опубликования(?P<tail>[^.?!]*)", re.I,
)
_OTHER_TIMING = re.compile(r"\b(?:вступа(?:ет|ют)\s+в\s+силу)\b", re.I)
_EXCEPTION = re.compile(r"за исключением|кроме|но не ранее|действует до", re.I)
_REPLACEMENT = r"\s+изложить\s+в\s+следующей\s+редакции\s*:\s*[«\"](?P<new>[^»\"]{15,6000})[»\"]"
_TRACKED = (
    ("gk-367-2", "гражданск", r"пункт\s+2\s+статьи\s+367"),
    ("gk-367-3", "гражданск", r"пункт\s+3\s+статьи\s+367"),
    ("tk-136-dates", "трудов", r"часть\s+шестую\s+статьи\s+136"),
    ("tk-140-dismissal", "трудов", r"статью\s+140"),
)
_MAX_PDF_BYTES = 12 * 1024 * 1024
_MAX_TEXT = 750_000
_ARTICLE_START = re.compile(r"(?im)^[ \t]*статья[ \t]+(\d+(?:[.^-]\d+)*)\b")
_NUMBER_LIST = r"\d+(?:(?:\s*[,–—-]\s*|\s+и\s+)\d+)*"
_ARTICLE_REFERENCE = re.compile(
    rf"\bстать(?:я|и|ю|е|ями)\s+({_NUMBER_LIST})\b", re.I,
)
_PART_REFERENCE = re.compile(rf"\bчаст(?:ь|и|ями)\s+({_NUMBER_LIST})\s*$", re.I)
_SEPARATE_TERMS = re.compile(
    r"за исключением положений, для которых настоящей стать[её]й установлены иные сроки вступления", re.I,
)
_CBR_SITE = "https://www.cbr.ru"
_ISSUE_LINK = re.compile(r'<a\b[^>]*href="(?P<link>/Queries/XsltBlock/File/[^"]+)"[^>]*>(?P<text>.{0,650}?)</a>', re.S | re.I)
_HEADING = re.compile(
    rf"^[ \t]*\d{{1,2}}[ \t\u00a0]+(?:{'|'.join(_MONTHS)})[ \t\u00a0]+\d{{4}}[ \t\u00a0]+года"
    r"[\s\u3000]*№[ \t\u00a0]*(?P<number>\d{1,6}[ ‑–-]+[а-яё]{1,4})[ \t]*\n"
    r"[ \t]*(?:УКАЗАНИЕ|ПОЛОЖЕНИЕ|ИНСТРУКЦИЯ|ПРИКАЗ|РАСПОРЯЖЕНИЕ|ОФИЦИАЛЬНОЕ РАЗЪЯСНЕНИЕ)\b", re.I | re.M,
)
_SIGNATURE = re.compile(r"(?im)^[ \t]*председатель\s+центрального банка")
_WRAPPED_WORD = re.compile(r"(?<=[а-яёА-ЯЁ])[-‑\u00ad][ \t]*\n[ \t]*(?=[а-яё])")


def effective_date(text: str, published_on: date | None = None) -> date | None:
    clean = " ".join(text.split())
    if len(_OTHER_TIMING.findall(clean)) != 1:
        return None
    return _entry_date(clean, published_on)


def _entry_date(clean: str, published_on: date | None = None) -> date | None:
    statement = _ENTRY.search(clean)
    relative = _RELATIVE_ENTRY.search(clean)
    if relative and published_on and not _EXCEPTION.search(relative["tail"]):
        days = int(relative["days"]) + 1 if relative["days"] else 0
        return published_on + timedelta(days=days)
    if not statement or _EXCEPTION.search(statement["tail"]):
        return None
    raw = statement["date"].strip().casefold()
    try:
        if "." in raw:
            return datetime.strptime(raw, "%d.%m.%Y").date()
        day, month, year, _ = raw.split()
        return date(int(year), _MONTHS.index(month) + 1, int(day.strip('«»"')))
    except ValueError:
        return None


def _numbers(value: str) -> set[str]:
    values = set()
    for element in re.split(r",|\bи\b", value):
        bounds = re.split(r"\s*[-–—]\s*", element.strip())
        if len(bounds) == 1:
            values.add(bounds[0])
        elif 0 <= int(bounds[1]) - int(bounds[0]) <= 300:
            values.update(map(str, range(int(bounds[0]), int(bounds[1]) + 1)))
    return values


@dataclass(frozen=True)
class ArticleDates:
    default: date
    enactment_article: str
    excluded_articles: frozenset[str]
    excluded_parts: dict[str, frozenset[str]]

    def for_passage(self, passage: official_rules.Passage) -> date | None:
        article, part = passage.article, passage.part
        if not article or article == self.enactment_article or article in self.excluded_articles:
            return None
        excluded = self.excluded_parts.get(article)
        if excluded and (not part or part in excluded or part.split(".")[0] in excluded):
            return None
        return self.default


def article_dates(body: str, published_on: date) -> ArticleDates | None:
    """Apply the general date only outside all named exceptions in the enactment article."""
    headings = list(_ARTICLE_START.finditer(body))
    plans = []
    for index, heading in enumerate(headings):
        end = headings[index + 1].start() if index + 1 < len(headings) else len(body)
        section = body[heading.end():end]
        if _SEPARATE_TERMS.search(" ".join(section.split())):
            plans.append((heading[1], section))
    if len(plans) != 1:
        return None
    article, section = plans[0]
    clauses = [line for line in re.split(r"(?m)^\s*\d+[.)][ \t]+", section) if line.strip()]
    default = None
    exceptions = set()
    part_exceptions: dict[str, set[str]] = {}
    for clause in clauses:
        clean = " ".join(clause.split())
        if separator := _SEPARATE_TERMS.search(clean):
            default = _entry_date(clean[:separator.start()].rstrip(", "), published_on)
            continue
        timing = _OTHER_TIMING.search(clean)
        if not timing:
            continue
        before = clean[:timing.start()]
        references = list(_ARTICLE_REFERENCE.finditer(before))
        if not references:
            return None
        previous = 0
        for reference in references:
            candidates = _numbers(reference[1])
            if not candidates:
                return None
            qualifier = _PART_REFERENCE.search(before[previous:reference.start()])
            if qualifier and len(candidates) == 1:
                part_exceptions.setdefault(next(iter(candidates)), set()).update(_numbers(qualifier[1]))
            else:
                exceptions.update(candidates)
            previous = reference.end()
    if not default or not (exceptions or part_exceptions):
        return None
    return ArticleDates(default, article, frozenset(exceptions),
                        {key: frozenset(values) for key, values in part_exceptions.items()})


def extract_replacements(text: str) -> dict[str, str]:
    """Accept explicit full replacements of tracked provisions; never infer a patch from a summary."""
    clean = " ".join(text.split())
    editions = {}
    for norm_id, code, locator in _TRACKED:
        pattern = re.compile(
            rf"\b{locator}(?P<code>\s+(?:гражданск|трудов)[а-я]*\s+кодекс[а-я]*"
            rf"(?:\s+российской федерации)?)?{_REPLACEMENT}", re.I,
        )
        matches = []
        for match in pattern.finditer(clean):
            context = match["code"] or clean[:min(match.start(), 850)]
            codes = set(re.findall(r"\b(гражданск|трудов)[а-я]*\s+кодекс[а-я]*\b", context, re.I))
            if {item.casefold() for item in codes} == {code}:
                matches.append(match["new"].strip())
        if len(matches) == 1:
            editions[norm_id] = matches[0]
    return editions


def official_pdf_url(url: str) -> str:
    parsed = urlsplit(url)
    if parsed.username or parsed.password or parsed.port not in (None, 443, 80):
        raise ValueError("Неподдерживаемый адрес официального акта.")
    host, path = parsed.hostname, parsed.path
    if host in {"cbr.ru", "www.cbr.ru"} and re.fullmatch(r"/Queries/(?:UniDbQuery|XsltBlock)/File/(?:-?\d+/)*\d+", path, re.I):
        return f"https://{host}{path}"
    if number := pravo.publication_number(url):
        return f"https://{pravo.HOST}/file/pdf?eoNumber={number}"
    raise ValueError("Нет поддерживаемой ссылки на PDF официального акта.")


def _pdf_reader(data: bytes) -> PdfReader:
    payload = BytesIO(data)
    payload.seek(0)
    if payload.read(5) != b"%PDF-":
        raise ValueError("Источник не вернул PDF.")
    payload.seek(0)
    return PdfReader(payload)


def _official_pdf(url: str) -> PdfReader:
    with httpx.Client(timeout=12, follow_redirects=False) as client:
        return _pdf_reader(pravo.read_bounded(client, official_pdf_url(url), _MAX_PDF_BYTES))


@dataclass(frozen=True)
class PublicationText:
    body: str
    source_url: str
    pdf_url: str = ""
    pages: tuple[str, ...] = ()


def fetch_official_text(url: str) -> str | PublicationText:
    if number := pravo.publication_number(url):
        try:
            text = pravo.original_text(number, max_chars=_MAX_TEXT)
        except (httpx.HTTPError, ValueError) as error:
            logger.info("Текстовая версия опубликования %s недоступна (%s).", number, type(error).__name__)
        else:
            if text and readable(text):
                return PublicationText(text, f"http://{pravo.HOST}/document/{number}")
        data, fetched_url = pravo.get_publication(official_pdf_url(url), max_bytes=_MAX_PDF_BYTES)
        pages = _pdf_text(_pdf_reader(data))
        return PublicationText(
            "\n".join(pages), f"{urlsplit(fetched_url).scheme}://{pravo.HOST}/document/{number}", fetched_url, pages,
        )
    pdf_url = official_pdf_url(url)
    pages = _pdf_text(_official_pdf(url))
    return PublicationText("\n".join(pages), pdf_url, pdf_url, pages)


def _pdf_text(reader: PdfReader) -> tuple[str, ...]:
    if len(reader.pages) > 350:
        raise ValueError("В PDF слишком много страниц.")
    fragments, size = [], 0
    for page in reader.pages:
        text = _WRAPPED_WORD.sub("", page.extract_text() or "")
        size += len(text)
        if size > _MAX_TEXT:
            raise ValueError("Текст акта превышает допустимый размер.")
        fragments.append(text)
    return tuple(fragments)


def _source_words(text: str) -> str:
    return " ".join(re.findall(r"[а-яёa-z0-9]+", _WRAPPED_WORD.sub("", text).casefold()))


def _source_page(
    source: PublicationText, pages: tuple[str, ...], requirement: str, reference: str,
) -> str | None:
    words = _source_words(requirement).split()
    matches = []
    if len(words) >= 8:
        phrase = " ".join(words[:12])
        matches = [index for index, page in enumerate(pages, 1) if phrase in page]
    if len(matches) != 1 and (locator := re.match(r"П\. (\d+(?:\.\d+)+) ", reference)):
        number = re.compile(rf"(?m)^[ \t]*{re.escape(locator[1])}[.)][ \t]+")
        snippets = {" ".join(words[start:start + 6]) for start in range(min(10, len(words) - 5))}
        matches = [index for index, page in enumerate(source.pages, 1)
                   if number.search(page) and any(snippet in pages[index - 1] for snippet in snippets)]
    return f"{urldefrag(source.pdf_url).url}#page={matches[0]}" if len(matches) == 1 else None


def readable(text: str) -> bool:
    words = re.findall(r"[a-zа-яё]{3,}", text, re.I)
    mixed = sum(bool(re.search("[a-z]", word, re.I) and re.search("[а-яё]", word, re.I)) for word in words)
    return len(words) >= 12 and mixed * 10 < len(words)


@lru_cache(maxsize=6)
def _bulletin_archive(year: int, cache_slot: int) -> tuple[tuple[date, str], ...]:
    response = httpx.get(f"{_CBR_SITE}/about_br/publ/vestnik/year/{year}/", timeout=9)
    response.raise_for_status()
    links = []
    for item in _ISSUE_LINK.finditer(response.text):
        day = re.search(r"\b\d{2}\.\d{2}\.\d{4}\b", unescape(item["text"]))
        if day:
            links.append((datetime.strptime(day[0], "%d.%m.%Y").date(), urljoin(_CBR_SITE, item["link"])))
    return tuple(links)


@lru_cache(maxsize=5)
def _bulletin_pages(url: str) -> tuple[str, ...]:
    pdf = _official_pdf(url)
    return tuple(page.extract_text() or "" for page in pdf.pages[:100])


def _bulletin_act(pages: tuple[str, ...], number: str) -> str | None:
    text = "\n".join(pages[3:])
    for heading in _HEADING.finditer(text):
        if official_rules.act_number(f"№ {heading['number']}") != number:
            continue
        after = text[heading.end():]
        signature = _SIGNATURE.search(after)
        if signature:
            after = after[:signature.start()]
        next_heading = _HEADING.search(after)
        if next_heading:
            after = after[:next_heading.start()]
        after = re.sub(r"(?im)^.*Вестник Банка России.*(?:\n[^\n]*№\s*\d+\s*\(\d+\)[^\n]*)?", "", after)
        after = re.sub(r"(?m)^\s*\d+\s*$|^Официальные документы\s*$", "", after)
        after = _WRAPPED_WORD.sub("", after).replace("\u00ad", "")
        if readable(after):
            return after
    return None


def fetch_cbr_bulletin(publication: dict, published_on: date) -> PublicationText | None:
    number = official_rules.act_number(publication["title"])
    if not number:
        return None
    stop = min(published_on + timedelta(days=35), date.today())
    cache_slot = int(datetime.now(timezone.utc).timestamp() // 14400)
    issues = []
    for year in range(published_on.year, stop.year + 1):
        try:
            issues.extend(issue for issue in _bulletin_archive(year, cache_slot) if published_on <= issue[0] <= stop)
        except httpx.HTTPError as error:
            logger.info("Архив Вестника за %s недоступен (%s).", year, type(error).__name__)
    for _, url in sorted(issues)[:5]:
        try:
            pages = _bulletin_pages(url)
        except (httpx.HTTPError, PyPdfError, OSError, ValueError) as error:
            logger.info("Выпуск Вестника недоступен (%s).", type(error).__name__)
            continue
        if text := _bulletin_act(pages, number):
            return PublicationText(text, url, url, pages)
    return None


def import_publication(publication: dict) -> str:
    published = publication.get("published_at")
    if not published:
        return "unknown_publication_date"
    published_on = date.fromisoformat(published[:10])
    snapshot = {
        "publication_id": publication["id"], "published_on": published,
        "fetched_at": db.sejchas_utc(), "body": None, "effective_on": None,
        "source_url": publication["source_url"], "title": publication["title"],
    }
    editions = {}
    effective_dates: dict[str, str] = {}
    catalog = []
    summary = None
    text, state = "", "unavailable"
    source = None
    try:
        fetched = fetch_official_text(publication["source_url"])
        if isinstance(fetched, PublicationText):
            source = fetched
            text, snapshot["source_url"] = fetched.body, fetched.source_url
        else:
            text = fetched
    except (httpx.HTTPError, PyPdfError, OSError, ValueError) as error:
        logger.info("Текст официальной публикации %s недоступен (%s).", publication["id"], type(error).__name__)
    if publication.get("source_id") == "official-cbr" and not readable(text):
        try:
            alternate = fetch_cbr_bulletin(publication, published_on)
        except (httpx.HTTPError, PyPdfError, OSError, ValueError) as error:
            logger.info("Вестник для %s недоступен (%s).", publication["id"], type(error).__name__)
        else:
            if alternate:
                source = alternate
                text, snapshot["source_url"] = alternate.body, alternate.source_url
    if text and not readable(text):
        state = "no_text"
    elif text:
        snapshot["body"] = text
        date_effective = effective_date(text, published_on)
        schedule = (article_dates(text, published_on)
                    if not date_effective and publication.get("source_id") == "official-pravo-federal" else None)
        if date_effective:
            snapshot["effective_on"] = date_effective.isoformat()
            if publication.get("source_id") == "official-pravo-federal":
                editions = extract_replacements(text)
        passages = official_rules.extract_passages(
            publication, text, tracked=editions, distinguish_articles=schedule is not None,
        )
        summary = official_rules.public_summary(passages, snapshot["effective_on"])
        if schedule:
            summary = summary.replace(
                "Дата вступления в силу требует подтверждения.",
                "У положений разные сроки действия. Для сверки используются положения с подтверждённой общей датой.",
                1,
            )
        if date_effective or schedule:
            for passage in passages:
                if schedule and not (starts := schedule.for_passage(passage)):
                    continue
                norm_id = official_rules.catalog_id(passage)
                catalog.append(dict(id=norm_id, profile=official_rules.PROFILE, reference=passage.reference,
                                    source_url=snapshot["source_url"], requirement=passage.text,
                                    candidate_pattern=passage.audience, local_rule=None, requires_evidence=True))
                editions[norm_id] = passage.text
                if schedule:
                    effective_dates[norm_id] = starts.isoformat()
        state = "indexed" if editions else ("stored" if date_effective else "unconfirmed_date")
    pages = tuple(map(_source_words, source.pages)) if source and editions else ()
    references = {row["id"]: row["reference"] for row in catalog}
    links = {key: page for key, wording in editions.items()
             if pages and (page := _source_page(source, pages, wording, references.get(key, "")))}
    identity = hashlib.sha256((snapshot["body"] or state).encode("utf-8")).hexdigest()
    snapshot.update(id=f"{publication['id']}:{identity}", state=state)
    db.save_official_snapshot(snapshot, editions, catalog=catalog, summary=summary, links=links,
                              effective_dates=effective_dates)
    return state


def sync_official_catalog(source_ids: tuple[str, ...], *, limit: int = 4, now: datetime | None = None) -> list[str]:
    now = now or datetime.now(timezone.utc)
    publications = db.pending_official_texts(
        source_ids, (now.date() - timedelta(days=90)).isoformat(),
        (now - timedelta(days=2)).isoformat(), limit,
    )
    return [import_publication(publication) for publication in publications]
