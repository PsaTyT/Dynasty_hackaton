# tests/test_api.py — avtotesty na zagruzku i poluchenie dokumentov
import io
import os
import tempfile
from pathlib import Path

# perebivaem puti na vremennye, chtoby ne trogat realnye dannya
_tmp = tempfile.mkdtemp(prefix="radar_test_")
os.environ["RADAR_DB"] = str(Path(_tmp) / "test.db")
os.environ["RADAR_UPLOADS"] = str(Path(_tmp) / "uploads")
os.environ["RADAR_MAX_MB"] = "1"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


@pytest.fixture(scope="module")
def client():
    # with = zapuskaem lifespan (sozdanie katalogov + bazy)
    with TestClient(app) as c:
        yield c


def _validnyj_docx() -> bytes:
    """Sozdajom nastoyashij docx s abzacem cherez python-docx."""
    import docx

    d = docx.Document()
    d.add_paragraph("Eto vnutrennij reglament banka o vnutrennem kontrole.")
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _validnyj_pdf() -> bytes:
    """Sozdajom validnyj pdf s odnoj pustoj stranicej cherez pypdf."""
    from pypdf import PdfWriter

    w = PdfWriter()
    w.add_blank_page(width=612, height=792)
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()


def _zagruzit(client, imya, content, mime):
    return client.post("/api/documents/upload", files={"file": (imya, content, mime)})


@pytest.fixture(scope="module")
def doc(client):
    r = _zagruzit(client, "reglament.docx", _validnyj_docx(), DOCX_MIME)
    assert r.status_code == 201, r.text
    return r.json()["document"]


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "alive"


def test_zagruzka_docx_ok(client):
    r = _zagruzit(client, "reglament.docx", _validnyj_docx(), DOCX_MIME)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["ok"] is True
    doc = body["document"]
    assert doc["id"]
    assert doc["status"] == "pending"
    assert doc["ext"] == "docx"
    assert doc["original_name"] == "reglament.docx"
    assert doc["pages_or_paras"] >= 1


def test_zagruzka_pdf_ok(client):
    r = _zagruzit(client, "postanovlenie.pdf", _validnyj_pdf(), "application/pdf")
    assert r.status_code == 201, r.text
    doc = r.json()["document"]
    assert doc["ext"] == "pdf"
    assert doc["pages_or_paras"] == 1


def test_nedopustimyj_format(client):
    r = _zagruzit(client, "otchet.txt", b"prosto tekst", "text/plain")
    assert r.status_code == 422
    assert "Nedopustimyj" in r.json()["detail"]


def test_pustoj_fajl(client):
    r = _zagruzit(client, "empty.pdf", b"", "application/pdf")
    assert r.status_code == 422
    assert "pustoj" in r.json()["detail"].lower()


def test_slishkom_bolshoj_fajl(client):
    # limit v testah = 1 MB, dayom chut bolshe
    big = b"0" * (1024 * 1024 + 10)
    r = _zagruzit(client, "big.pdf", big, "application/pdf")
    assert r.status_code == 422
    assert "bolshoj" in r.json()["detail"].lower()


def test_biyj_pdf(client):
    r = _zagruzit(client, "broken.pdf", b"eto ne pdf vovse", "application/pdf")
    assert r.status_code == 422


def test_biyj_docx(client):
    r = _zagruzit(client, "broken.docx", b"eto ne docx vovse", DOCX_MIME)
    assert r.status_code == 422


def test_spisok_i_poluchenie(client, doc):
    r = client.get("/api/documents")
    assert r.status_code == 200
    docs = r.json()["documents"]
    assert len(docs) >= 1

    r2 = client.get(f"/api/documents/{doc['id']}")
    assert r2.status_code == 200
    assert r2.json()["document"]["id"] == doc["id"]

    r3 = client.get("/api/documents/ne-sushestvuet")
    assert r3.status_code == 404


def test_skachivanie(client, doc):
    r = client.get(f"/api/documents/{doc['id']}/download")
    assert r.status_code == 200
    assert len(r.content) > 0


def test_smena_statusa(client, doc):
    r = client.patch(f"/api/documents/{doc['id']}/status", json={"status": "ready"})
    assert r.status_code == 200
    assert r.json()["document"]["status"] == "ready"

    r2 = client.patch(f"/api/documents/{doc['id']}/status", json={"status": "krivoj"})
    assert r2.status_code == 422
