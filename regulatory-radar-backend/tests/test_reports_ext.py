# tests/test_reports_ext.py — rasshirennye otchety i PDF po dokumentu
import io
import json
import os
import tempfile
from pathlib import Path

if "RADAR_DB" not in os.environ:
    _tmp = tempfile.mkdtemp(prefix="radar_reports_")
    os.environ["RADAR_DB"] = str(Path(_tmp) / "test.db")
    os.environ["RADAR_UPLOADS"] = str(Path(_tmp) / "uploads")
    os.environ["RADAR_MAX_MB"] = "1"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import db  # noqa: E402
from app.main import app  # noqa: E402

DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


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
    d.add_paragraph("Регламент хранения документов.")
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="module")
def owner(client):
    return _reg(client, "rep_owner@bank.ru", "Owner")


@pytest.fixture(scope="module")
def org(client, owner):
    r = client.post(
        "/api/orgs",
        json={"name": "Reports Bank", "inn": "7700444555"},
        headers=_auth(owner["token"]),
    )
    assert r.status_code == 201, r.text
    return r.json()


@pytest.fixture(scope="module")
def analyst(client, owner, org):
    u = _reg(client, "rep_analyst@bank.ru", "Analyst")
    r = client.post(
        f"/api/orgs/{org['id']}/members",
        json={"email": "rep_analyst@bank.ru", "role": "COMPLIANCE_MANAGER"},
        headers=_auth(owner["token"]),
    )
    assert r.status_code == 201, r.text
    return u


def _fake_report():
    return {
        "summary": {"compliant": 1, "must_change": 1},
        "findings": [
            {
                "title": "Требование о хранении",
                "reference": "ст. 5",
                "status": "must_change",
                "explanation": "Не указан срок хранения",
                "recommendations": ["Указать срок"],
            },
            {
                "title": "Требование об уведомлении",
                "reference": "ст. 6",
                "status": "compliant",
                "explanation": "Соответствует",
                "recommendations": [],
            },
        ],
        "document_checks": [],
    }


def test_rasshirennye_otchety_i_pdf_dokumenta(client, owner, org, analyst):
    up = client.post(
        f"/api/documents/upload?org_id={org['id']}",
        files={"file": ("report_doc.docx", _docx_bytes(), DOCX_MIME)},
        headers=_auth(owner["token"]),
    )
    assert up.status_code == 201, up.text
    doc_id = up.json()["document"]["id"]

    assert db.queue_analysis(doc_id) is not None
    assert db.claim_analysis(doc_id) is not None
    db.finish_analysis(doc_id, report=json.dumps(_fake_report(), ensure_ascii=False))

    # otchet po dokumentam
    r = client.get("/api/reports/documents", params={"org_id": org["id"]}, headers=_auth(owner["token"]))
    assert r.status_code == 200, r.text
    found = next((d for d in r.json() if d["id"] == doc_id), None)
    assert found is not None
    assert found["findings_total"] == 2
    assert found["by_status"] == {"compliant": 1, "must_change": 1}

    # riski (tolko problemnye nahodki)
    r = client.get("/api/reports/risks", params={"org_id": org["id"]}, headers=_auth(owner["token"]))
    assert r.status_code == 200
    risk = next((d for d in r.json() if d["document_id"] == doc_id), None)
    assert risk is not None
    assert len(risk["findings"]) == 1
    assert risk["findings"][0]["status"] == "must_change"
    assert risk["findings"][0]["recommendations"] == ["Указать срок"]

    # raspredelenie zadach
    t = client.post(
        "/api/tasks",
        params={"org_id": org["id"]},
        json={"title": "Задача для отчёта", "assignee_id": analyst["user"]["id"]},
        headers=_auth(owner["token"]),
    )
    assert t.status_code == 201
    r = client.get("/api/reports/tasks", params={"org_id": org["id"]}, headers=_auth(owner["token"]))
    assert r.status_code == 200
    data = r.json()
    assert data["total"] >= 1
    assert any(
        a["assignee_id"] == analyst["user"]["id"] and a["total"] >= 1
        for a in data["by_assignee"]
    )

    # trebovaniya za period (spisok)
    r = client.get(
        "/api/reports/requirements", params={"org_id": org["id"]}, headers=_auth(owner["token"])
    )
    assert r.status_code == 200
    assert isinstance(r.json(), list)

    # PDF po otchetu dokumenta
    r = client.get(f"/api/documents/{doc_id}/report.pdf", headers=_auth(owner["token"]))
    assert r.status_code == 200, r.text
    assert r.content.startswith(b"%PDF")

    # analitik (report.read) tozhe vidit
    r = client.get("/api/reports/tasks", params={"org_id": org["id"]}, headers=_auth(analyst["token"]))
    assert r.status_code == 200

    # chuzhoj polzovatel — 403
    outsider = _reg(client, "rep_outsider@bank.ru", "Outsider")
    r = client.get("/api/reports/tasks", params={"org_id": org["id"]}, headers=_auth(outsider["token"]))
    assert r.status_code == 403
