# tests/test_api.py — avtotesty RegRadar: auth, organizacii, roli, dokumenty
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


def _validnyj_docx() -> bytes:
    import docx

    d = docx.Document()
    d.add_paragraph("Eto vnutrennij reglament banka o vnutrennem kontrole.")
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _validnyj_pdf() -> bytes:
    from pypdf import PdfWriter

    w = PdfWriter()
    w.add_blank_page(width=612, height=792)
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _reg(client, email: str, name: str = "Test"):
    r = client.post(
        "/api/auth/register",
        json={"email": email, "password": "secret123", "display_name": name},
    )
    assert r.status_code == 201, r.text
    return r.json()


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="module")
def admin(client):
    return _reg(client, "admin@bank.ru", "Admin")


@pytest.fixture(scope="module")
def org(client, admin):
    r = client.post(
        "/api/orgs",
        json={"name": "Bank Test", "inn": "7700000000"},
        headers=_auth(admin["token"]),
    )
    assert r.status_code == 201, r.text
    return r.json()


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "alive"


def test_register_i_me(client):
    data = _reg(client, "me@bank.ru", "Ya")
    assert data["token"]
    assert data["user"]["email"] == "me@bank.ru"

    r = client.get("/api/auth/me", headers=_auth(data["token"]))
    assert r.status_code == 200
    assert r.json()["user"]["email"] == "me@bank.ru"


def test_povtor_email(client):
    _reg(client, "dup@bank.ru")
    r = client.post("/api/auth/register", json={"email": "dup@bank.ru", "password": "secret123"})
    assert r.status_code == 409


def test_login_nevernyj_parol(client):
    _reg(client, "log@bank.ru")
    r = client.post("/api/auth/login", json={"email": "log@bank.ru", "password": "wrong"})
    assert r.status_code == 401


def test_login_ok(client):
    _reg(client, "log2@bank.ru")
    r = client.post("/api/auth/login", json={"email": "log2@bank.ru", "password": "secret123"})
    assert r.status_code == 200
    assert r.json()["token"]


def test_organizaciya_sozdalas(client, org):
    assert org["name"] == "Bank Test"
    assert org["role"] == "admin"


def test_moi_organizacii(client, admin, org):
    r = client.get("/api/orgs", headers=_auth(admin["token"]))
    assert r.status_code == 200
    assert org["id"] in [o["id"] for o in r.json()]


def test_uchastniki(client, admin, org):
    r = client.get(f"/api/orgs/{org['id']}/members", headers=_auth(admin["token"]))
    assert r.status_code == 200
    assert any(m["email"] == "admin@bank.ru" for m in r.json())


def test_zagruzka_bez_tokena(client, org):
    r = client.post(
        f"/api/documents/upload?org_id={org['id']}",
        files={"file": ("x.docx", _validnyj_docx(), DOCX_MIME)},
    )
    assert r.status_code == 401


def test_zagruzka_docx(client, admin, org):
    r = client.post(
        f"/api/documents/upload?org_id={org['id']}",
        files={"file": ("reglament.docx", _validnyj_docx(), DOCX_MIME)},
        headers=_auth(admin["token"]),
    )
    assert r.status_code == 201, r.text
    d = r.json()["document"]
    assert d["org_id"] == org["id"]
    assert d["status"] == "pending"
    assert d["pages_or_paras"] >= 1


def test_zagruzka_pdf(client, admin, org):
    r = client.post(
        f"/api/documents/upload?org_id={org['id']}",
        files={"file": ("postanovlenie.pdf", _validnyj_pdf(), "application/pdf")},
        headers=_auth(admin["token"]),
    )
    assert r.status_code == 201, r.text
    assert r.json()["document"]["ext"] == "pdf"


def test_spisok_dokumentov(client, admin, org):
    r = client.get(f"/api/documents?org_id={org['id']}", headers=_auth(admin["token"]))
    assert r.status_code == 200
    assert len(r.json()) >= 2


def test_dokument_i_skachivanie(client, admin, org):
    docs = client.get(f"/api/documents?org_id={org['id']}", headers=_auth(admin["token"])).json()
    doc_id = docs[0]["id"]
    r = client.get(f"/api/documents/{doc_id}", headers=_auth(admin["token"]))
    assert r.status_code == 200
    r2 = client.get(f"/api/documents/{doc_id}/download", headers=_auth(admin["token"]))
    assert r2.status_code == 200
    assert len(r2.content) > 0


def test_smena_statusa(client, admin, org):
    docs = client.get(f"/api/documents?org_id={org['id']}", headers=_auth(admin["token"])).json()
    doc_id = docs[0]["id"]
    r = client.patch(
        f"/api/documents/{doc_id}/status",
        json={"status": "ready"},
        headers=_auth(admin["token"]),
    )
    assert r.status_code == 200
    assert r.json()["status"] == "ready"

    r2 = client.patch(
        f"/api/documents/{doc_id}/status",
        json={"status": "krivoj"},
        headers=_auth(admin["token"]),
    )
    assert r2.status_code == 422


def test_proverki_fajla(client, admin, org):
    # ne tot format
    r = client.post(
        f"/api/documents/upload?org_id={org['id']}",
        files={"file": ("otchet.txt", b"tekst", "text/plain")},
        headers=_auth(admin["token"]),
    )
    assert r.status_code == 422

    # pustoj
    r = client.post(
        f"/api/documents/upload?org_id={org['id']}",
        files={"file": ("empty.pdf", b"", "application/pdf")},
        headers=_auth(admin["token"]),
    )
    assert r.status_code == 422

    # slishkom bolshoj (limit v testah 1 MB)
    big = b"0" * (1024 * 1024 + 10)
    r = client.post(
        f"/api/documents/upload?org_id={org['id']}",
        files={"file": ("big.pdf", big, "application/pdf")},
        headers=_auth(admin["token"]),
    )
    assert r.status_code == 422

    # bityj pdf
    r = client.post(
        f"/api/documents/upload?org_id={org['id']}",
        files={"file": ("broken.pdf", b"eto ne pdf", "application/pdf")},
        headers=_auth(admin["token"]),
    )
    assert r.status_code == 422

    # bityj docx
    r = client.post(
        f"/api/documents/upload?org_id={org['id']}",
        files={"file": ("broken.docx", b"eto ne docx", DOCX_MIME)},
        headers=_auth(admin["token"]),
    )
    assert r.status_code == 422


def test_roli_razgranichenie(client, admin, org):
    v = _reg(client, "viewer@bank.ru", "Viewer")
    r = client.post(
        f"/api/orgs/{org['id']}/members",
        json={"email": "viewer@bank.ru", "role": "viewer"},
        headers=_auth(admin["token"]),
    )
    assert r.status_code == 201, r.text

    # viewer chitaet — mozhno
    r2 = client.get(f"/api/documents?org_id={org['id']}", headers=_auth(v["token"]))
    assert r2.status_code == 200

    # viewer zagruzhaet — nelzya
    r3 = client.post(
        f"/api/documents/upload?org_id={org['id']}",
        files={"file": ("v.docx", _validnyj_docx(), DOCX_MIME)},
        headers=_auth(v["token"]),
    )
    assert r3.status_code == 403


def test_smena_roli(client, admin, org):
    u = _reg(client, "analyst@bank.ru", "Analyst")
    client.post(
        f"/api/orgs/{org['id']}/members",
        json={"email": "analyst@bank.ru", "role": "viewer"},
        headers=_auth(admin["token"]),
    )
    r = client.patch(
        f"/api/orgs/{org['id']}/members/{u['user']['id']}",
        json={"role": "analyst"},
        headers=_auth(admin["token"]),
    )
    assert r.status_code == 200
    assert r.json()["role"] == "analyst"

    # teper analityk mozhet zagruzhat
    r2 = client.post(
        f"/api/documents/upload?org_id={org['id']}",
        files={"file": ("a.docx", _validnyj_docx(), DOCX_MIME)},
        headers=_auth(u["token"]),
    )
    assert r2.status_code == 201


def test_poslednij_admin(client, admin, org):
    r = client.delete(
        f"/api/orgs/{org['id']}/members/{admin['user']['id']}",
        headers=_auth(admin["token"]),
    )
    assert r.status_code == 409


def test_udalit_dokument(client, admin, org):
    docs = client.get(f"/api/documents?org_id={org['id']}", headers=_auth(admin["token"])).json()
    doc_id = docs[-1]["id"]
    r = client.delete(f"/api/documents/{doc_id}", headers=_auth(admin["token"]))
    assert r.status_code == 200
    assert r.json()["deleted"] == doc_id
