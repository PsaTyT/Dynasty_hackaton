# tests/test_stage2.py — testy etapa 2: monitoring, pochta, PDF, uvedomleniya
import io
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path

if "RADAR_DB" not in os.environ:
    _tmp = tempfile.mkdtemp(prefix="radar_stage2_")
    os.environ["RADAR_DB"] = str(Path(_tmp) / "test.db")
    os.environ["RADAR_UPLOADS"] = str(Path(_tmp) / "uploads")
    os.environ["RADAR_MAX_MB"] = "1"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import db, monitoring  # noqa: E402
from app.main import app  # noqa: E402

DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>Feed</title>
<item><title>Первое требование</title><link>https://example.org/1</link><description>Текст 1</description><guid>req-1</guid></item>
<item><title>Второе требование</title><link>https://example.org/2</link><description>Текст 2</description><guid>req-2</guid></item>
</channel></rss>""".encode("utf-8")

ATOM = """<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom"><title>Feed</title>
<entry><title>Атом требование</title><link href="https://example.org/a1"/><summary>Описание</summary><id>atom-1</id><updated>2026-03-01T10:00:00Z</updated></entry>
</feed>""".encode("utf-8")

JSON_FEED = (
    '{"items": [{"title": "JSON требование", "url": "https://example.org/j1", '
    '"summary": "Текст", "id": "j-1", "published_at": "2026-02-01"}]}'
).encode("utf-8")


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _reg(client, email: str, name: str = "Test"):
    r = client.post(
        "/api/auth/register",
        json={"email": email, "password": "secret123", "display_name": name},
    )
    assert r.status_code == 201, r.text
    return r.json()


def _docx_bytes() -> bytes:
    import docx

    d = docx.Document()
    d.add_paragraph("Внутренний регламент банка о хранении документов.")
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="module")
def owner(client):
    return _reg(client, "s2_owner@bank.ru", "Owner")


@pytest.fixture(scope="module")
def org(client, owner):
    r = client.post(
        "/api/orgs",
        json={"name": "Stage2 Bank", "inn": "7700222333"},
        headers=_auth(owner["token"]),
    )
    assert r.status_code == 201, r.text
    return r.json()


def _add_member(client, owner, org, email, role, name):
    u = _reg(client, email, name)
    r = client.post(
        f"/api/orgs/{org['id']}/members",
        json={"email": email, "role": role},
        headers=_auth(owner["token"]),
    )
    assert r.status_code == 201, r.text
    return u


# ---------- pochta / podtverzhdenie ----------
def test_podtverzhdenie_email(client):
    u = _reg(client, "s2_verify@bank.ru", "Verify")
    assert u["email_verification_token"]
    assert u["user"]["email_verified"] is False

    r = client.get("/api/auth/me", headers=_auth(u["token"]))
    assert r.json()["user"]["email_verified"] is False

    token = u["email_verification_token"]
    r2 = client.post("/api/auth/verify-email", json={"token": token})
    assert r2.status_code == 200, r2.text

    r3 = client.get("/api/auth/me", headers=_auth(u["token"]))
    assert r3.json()["user"]["email_verified"] is True

    # povtornoe ispolzovanie tokena
    r4 = client.post("/api/auth/verify-email", json={"token": token})
    assert r4.status_code == 409

    # resend uzhe podtverzhdennomu
    r5 = client.post("/api/auth/resend-verification", headers=_auth(u["token"]))
    assert r5.status_code == 200
    assert r5.json()["dev_token"] is None


def test_resend_verification_novyj_token(client):
    u = _reg(client, "s2_resend@bank.ru", "Resend")
    old = u["email_verification_token"]

    r = client.post("/api/auth/resend-verification", headers=_auth(u["token"]))
    assert r.status_code == 200
    new = r.json()["dev_token"]
    assert new and new != old

    # staryj token invalidirovan
    assert client.post("/api/auth/verify-email", json={"token": old}).status_code == 404
    assert client.post("/api/auth/verify-email", json={"token": new}).status_code == 200


def test_sbros_parolya(client):
    u = _reg(client, "s2_reset@bank.ru", "Reset")

    r = client.post("/api/auth/forgot-password", json={"email": "s2_reset@bank.ru"})
    assert r.status_code == 200
    token = r.json()["dev_token"]
    assert token

    r2 = client.post(
        "/api/auth/reset-password", json={"token": token, "new_password": "newsecret1"}
    )
    assert r2.status_code == 200, r2.text

    # staryj parol ne podhodit, novyj — da
    assert (
        client.post(
            "/api/auth/login", json={"email": "s2_reset@bank.ru", "password": "secret123"}
        ).status_code
        == 401
    )
    assert (
        client.post(
            "/api/auth/login", json={"email": "s2_reset@bank.ru", "password": "newsecret1"}
        ).status_code
        == 200
    )

    # povtornoe ispolzovanie tokena
    r3 = client.post(
        "/api/auth/reset-password", json={"token": token, "new_password": "another1"}
    )
    assert r3.status_code == 409

    # neizvestnyj email — bez raskrytiya
    r4 = client.post("/api/auth/forgot-password", json={"email": "nobody@bank.ru"})
    assert r4.status_code == 200
    assert r4.json()["dev_token"] is None


# ---------- parsing istochnikov ----------
def test_parse_rss_atom_json():
    rss = monitoring.parse_publikacii(RSS)
    assert len(rss) == 2
    assert rss[0]["title"] == "Первое требование"
    assert rss[0]["external_id"] == "req-1"

    atom = monitoring.parse_publikacii(ATOM)
    assert len(atom) == 1
    assert atom[0]["title"] == "Атом требование"
    assert atom[0]["url"] == "https://example.org/a1"
    assert atom[0]["external_id"] == "atom-1"

    js = monitoring.parse_publikacii(JSON_FEED, "application/json")
    assert len(js) == 1
    assert js[0]["title"] == "JSON требование"
    assert js[0]["external_id"] == "j-1"


def test_official_publications_feed(client, owner, monkeypatch):
    official_rss = RSS.replace(b"https://example.org/", b"https://cbr.ru/")
    official_rss = official_rss.replace(
        b"<guid>req-1</guid>",
        b"<guid>req-1</guid><pubDate>Tue, 15 Dec 2026 10:00:00 +0300</pubDate>",
    )
    monkeypatch.setattr(monitoring, "fetch_url", lambda url: official_rss)
    assert monitoring.check_source("official-cbr")["created"] == 2
    assert monitoring.check_source("official-cbr")["created"] == 0

    headers = _auth(owner["token"])
    response = client.get("/api/requirements/official", headers=headers, params={
        "source": "official-cbr",
        "q": "ПЕРВОЕ",
        "published_from": "2026-12-15",
        "published_to": "2026-12-15",
    })
    assert response.status_code == 200, response.text
    item, = response.json()["items"]
    assert item["source_url"] == "https://cbr.ru/1"
    assert item["published_at"] == "2026-12-15"
    assert item["effective_at"] is None
    assert client.get("/api/requirements/official").status_code == 401


def test_is_due():
    now = datetime.now(timezone.utc)
    assert monitoring._is_due({"last_checked_at": None}, now) is True
    assert monitoring._is_due({"last_checked_at": now.isoformat(), "interval_hours": 24}, now) is False
    old = datetime.fromtimestamp(now.timestamp() - 2 * 3600, tz=timezone.utc).isoformat()
    assert monitoring._is_due({"last_checked_at": old, "interval_hours": 1}, now) is True

    # backoff pri oshibke: interval 1h * 2^1 = 2h
    old_15 = datetime.fromtimestamp(now.timestamp() - 5400, tz=timezone.utc).isoformat()
    assert (
        monitoring._is_due(
            {"last_checked_at": old_15, "interval_hours": 1, "last_status": "error", "fail_count": 1},
            now,
        )
        is False
    )
    old_3 = datetime.fromtimestamp(now.timestamp() - 3 * 3600, tz=timezone.utc).isoformat()
    assert (
        monitoring._is_due(
            {"last_checked_at": old_3, "interval_hours": 1, "last_status": "error", "fail_count": 1},
            now,
        )
        is True
    )


HTML_PAGE = """<html><body>
<a href="/news/1">Новое требование ЦБ</a>
<a href="https://example.org/news/2">Второе новое требование</a>
<a href="#">Коротко</a>
</body></html>"""


def test_parse_html():
    items = monitoring.parse_publikacii(HTML_PAGE.encode("utf-8"), base_url="https://example.org/")
    assert len(items) == 2
    assert items[0]["url"] == "https://example.org/news/1"
    assert items[1]["url"] == "https://example.org/news/2"
    assert items[0]["external_id"] == items[0]["url"]


# ---------- istochniki: CRUD + check ----------
def test_istochniki_lifecycle(client, owner, org):
    # viewer ne mozhet sozdavat
    v = _reg(client, "s2_viewer_src@bank.ru", "Viewer")
    client.post(
        f"/api/orgs/{org['id']}/members",
        json={"email": "s2_viewer_src@bank.ru", "role": "VIEWER"},
        headers=_auth(owner["token"]),
    )
    body = {"name": "Тестовый источник", "url": "https://example.org/feed.xml", "category": "ПДн"}
    assert (
        client.post(
            "/api/sources", params={"org_id": org["id"]}, json=body, headers=_auth(v["token"])
        ).status_code
        == 403
    )

    # invalid url
    bad = {"name": "Плохой", "url": "ftp://example.org/feed"}
    assert (
        client.post(
            "/api/sources", params={"org_id": org["id"]}, json=bad, headers=_auth(owner["token"])
        ).status_code
        == 422
    )

    r = client.post("/api/sources", params={"org_id": org["id"]}, json=body, headers=_auth(owner["token"]))
    assert r.status_code == 201, r.text
    src = r.json()
    assert src["name"] == "Тестовый источник"
    assert src["is_active"] is True

    r2 = client.get("/api/sources", params={"org_id": org["id"]}, headers=_auth(v["token"]))
    assert r2.status_code == 200
    assert src["id"] in [x["id"] for x in r2.json()]

    r3 = client.patch(
        f"/api/sources/{src['id']}",
        json={"interval_hours": 0},
        headers=_auth(owner["token"]),
    )
    assert r3.status_code == 422

    r4 = client.patch(
        f"/api/sources/{src['id']}",
        json={"interval_hours": 6, "is_active": False},
        headers=_auth(owner["token"]),
    )
    assert r4.status_code == 200
    assert r4.json()["interval_hours"] == 6
    assert r4.json()["is_active"] is False

    r5 = client.delete(f"/api/sources/{src['id']}", headers=_auth(owner["token"]))
    assert r5.status_code == 200
    assert client.get(f"/api/sources/{src['id']}", headers=_auth(owner["token"])).status_code == 404


def test_source_check_i_uvedomleniya(client, owner, org, monkeypatch):
    src = client.post(
        "/api/sources",
        params={"org_id": org["id"]},
        json={"name": "RSS-источник", "url": "https://example.org/feed.xml", "category": "ПДн"},
        headers=_auth(owner["token"]),
    ).json()

    monkeypatch.setattr(monitoring, "fetch_url", lambda url: RSS)

    r = client.post(f"/api/sources/{src['id']}/check", headers=_auth(owner["token"]))
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["ok"] is True
    assert data["fetched"] == 2
    assert data["created"] == 2

    # dedup — povtornyj check nichego ne sozdaet
    r2 = client.post(f"/api/sources/{src['id']}/check", headers=_auth(owner["token"]))
    assert r2.json()["created"] == 0

    # trebovaniya sozdaны i svyazany s istochnikom
    reqs = client.get("/api/requirements", params={"q": "требование"}, headers=_auth(owner["token"]))
    assert reqs.status_code == 200
    assert any(x["source_id"] == src["id"] for x in reqs.json())

    # status istochnika obnovlen
    r3 = client.get(f"/api/sources/{src['id']}", headers=_auth(owner["token"]))
    assert r3.json()["last_status"] == "ok"
    assert r3.json()["last_checked_at"]

    # uvedomlenie administratoru/analitiku
    notes = client.get("/api/notifications", headers=_auth(owner["token"])).json()
    assert any(n["kind"] == "monitoring_new" for n in notes)

    # audit
    aud = client.get(
        f"/api/orgs/{org['id']}/audit",
        params={"action": "source.check"},
        headers=_auth(owner["token"]),
    )
    assert aud.status_code == 200
    assert len(aud.json()) >= 1


def test_source_check_oauth_oshibka(client, owner, org, monkeypatch):
    src = client.post(
        "/api/sources",
        params={"org_id": org["id"]},
        json={"name": "Сломанный источник", "url": "https://example.org/broken.xml"},
        headers=_auth(owner["token"]),
    ).json()

    def boom(url):
        raise RuntimeError("network down")

    monkeypatch.setattr(monitoring, "fetch_url", boom)
    r = client.post(f"/api/sources/{src['id']}/check", headers=_auth(owner["token"]))
    assert r.status_code == 200
    assert r.json()["ok"] is False
    assert "network down" in (r.json()["error"] or "")

    r2 = client.get(f"/api/sources/{src['id']}", headers=_auth(owner["token"]))
    assert r2.json()["last_status"] == "error"
    assert r2.json()["fail_count"] >= 1


# ---------- PDF ----------
def test_pdf_otchet(client, owner, org):
    r = client.get("/api/reports/summary.pdf", params={"org_id": org["id"]}, headers=_auth(owner["token"]))
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("application/pdf")
    assert r.content.startswith(b"%PDF")
    assert len(r.content) > 500


def test_compare_saved_report_with_uploaded_reference(client, owner, org):
    from docx import Document

    from app.schemas import DocumentReport

    headers = _auth(owner["token"])
    source_text = "Сотрудник обязан передать пакет документов в архив в течение десяти рабочих дней после подписания."

    def upload(name, text):
        document = Document()
        document.add_paragraph(text)
        stream = io.BytesIO()
        document.save(stream)
        response = client.post(
            "/api/documents/upload", headers=headers, params={"org_id": org["id"]},
            files={"file": (name, stream.getvalue(), DOCX_MIME)},
        )
        assert response.status_code == 201, response.text
        return response.json()["document"]["id"]

    source_id = upload("Эталон.docx", source_text)
    target_id = upload("Сверка.docx", source_text.replace("десяти", "пятнадцати"))
    db.queue_analysis(target_id)
    db.claim_analysis(target_id)
    db.finish_analysis(target_id, report=DocumentReport(
        document_id=target_id, document_name="Сверка.docx", checked_at=db.sejchas_utc(),
        normative_basis_verified_on=None, scope="Проверка", model="test", extracted_fragments=1,
        summary={}, findings=[],
    ).model_dump_json())

    report_url = f"/api/documents/{target_id}/report"
    params = {"source_document_id": source_id}
    for _ in range(2):
        response = client.post(f"{report_url}/compare", headers=headers, params=params)
        assert response.status_code == 200, response.text
        check, = response.json()["document_checks"]
        assert check["status"] == "needs_review"
        assert check["evidence"][0]["page_or_para"] == 1
    saved = client.get(report_url, headers=headers).json()
    assert saved["review_summary"]["needs_review"] == 1
    assert saved["document_checks"][0]["reference_document_id"] == source_id


# ---------- uvedomlenie ob analize ----------
def test_uvedomlenie_analiz_gotov(client, owner, org):
    up = client.post(
        f"/api/documents/upload?org_id={org['id']}",
        files={"file": ("analiz.docx", _docx_bytes(), DOCX_MIME)},
        headers=_auth(owner["token"]),
    )
    assert up.status_code == 201, up.text
    doc_id = up.json()["document"]["id"]

    assert db.queue_analysis(doc_id) is not None
    assert db.claim_analysis(doc_id) is not None
    db.finish_analysis(doc_id, report='{"summary": {}}')

    notes = client.get("/api/notifications", headers=_auth(owner["token"])).json()
    assert any(n["kind"] == "analysis_ready" for n in notes)
