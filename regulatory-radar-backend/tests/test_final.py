# tests/test_final.py — dashboard, filtry dokumentov, statistika uchastnikov, audit restricted
import io
import json
import os
import tempfile
from pathlib import Path

if "RADAR_DB" not in os.environ:
    _tmp = tempfile.mkdtemp(prefix="radar_final_")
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
    d.add_paragraph("Финальный тестовый документ.")
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _upload(client, token: str, org_id: str, name: str):
    r = client.post(
        f"/api/documents/upload?org_id={org_id}",
        files={"file": (name, _docx_bytes(), DOCX_MIME)},
        headers=_auth(token),
    )
    assert r.status_code == 201, r.text
    return r.json()["document"]


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="module")
def owner(client):
    return _reg(client, "final_owner@bank.ru", "Final Owner")


@pytest.fixture(scope="module")
def org(client, owner):
    r = client.post(
        "/api/orgs",
        json={"name": "Final Org", "inn": "7700555000", "country": "RU"},
        headers=_auth(owner["token"]),
    )
    assert r.status_code == 201, r.text
    return r.json()


@pytest.fixture(scope="module")
def employee(client, owner, org):
    u = _reg(client, "final_employee@bank.ru", "Final Employee")
    r = client.post(
        f"/api/orgs/{org['id']}/members",
        json={"email": "final_employee@bank.ru", "role": "EMPLOYEE"},
        headers=_auth(owner["token"]),
    )
    assert r.status_code == 201, r.text
    return u


@pytest.fixture(scope="module")
def viewer(client, owner, org):
    u = _reg(client, "final_viewer@bank.ru", "Final Viewer")
    r = client.post(
        f"/api/orgs/{org['id']}/members",
        json={"email": "final_viewer@bank.ru", "role": "VIEWER"},
        headers=_auth(owner["token"]),
    )
    assert r.status_code == 201, r.text
    return u


def test_dashboard_agregaty(client, owner, org, employee, viewer):
    h_owner = _auth(owner["token"])
    doc = _upload(client, owner["token"], org["id"], "dash_owner.docx")
    doc_id = doc["id"]
    _upload(client, employee["token"], org["id"], "dash_emp.docx")

    # imitaciya analiza: otchet s odnim riskom i odnim ok
    assert db.queue_analysis(doc_id) is not None
    assert db.claim_analysis(doc_id) is not None
    report = {
        "summary": {"must_change": 1, "ok": 1},
        "findings": [{"status": "must_change"}, {"status": "ok"}],
    }
    db.finish_analysis(doc_id, report=json.dumps(report, ensure_ascii=False))

    t = client.post(
        "/api/tasks",
        params={"org_id": org["id"]},
        json={
            "title": "Final overdue task",
            "assignee_id": employee["user"]["id"],
            "due_date": "2000-01-01",
            "priority": "high",
        },
        headers=h_owner,
    )
    assert t.status_code == 201, t.text

    r = client.get("/api/reports/dashboard", params={"org_id": org["id"]}, headers=h_owner)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["documents_total"] >= 2
    assert d["documents_by_status"].get("ready", 0) >= 1
    assert d["risks_total"] >= 1
    assert d["risks_by_status"].get("must_change", 0) >= 1
    assert d["tasks_total"] >= 1
    assert d["tasks_overdue"] >= 1
    assert any(x["id"] == doc_id for x in d["recent_documents"])
    assert "recent_requirements" in d

    # EMPLOYEE vidit tolko svoi zadachi i dostupnye emu dokumenty
    e = client.get(
        "/api/reports/dashboard", params={"org_id": org["id"]}, headers=_auth(employee["token"])
    ).json()
    assert e["tasks_total"] == 1
    assert e["tasks_overdue"] == 1
    assert e["documents_total"] >= 1
    assert all(x["id"] != doc_id for x in e["recent_documents"])

    # VIEWER bez grantov nichego ne vidit
    v = client.get(
        "/api/reports/dashboard", params={"org_id": org["id"]}, headers=_auth(viewer["token"])
    ).json()
    assert v["documents_total"] == 0
    assert v["risks_total"] == 0
    assert v["tasks_total"] == 0
    assert v["recent_documents"] == []

    # chuzhaya organizaciya — 403
    assert (
        client.get(
            "/api/reports/dashboard", params={"org_id": "no-such-org"}, headers=h_owner
        ).status_code
        == 403
    )


def test_filtry_i_statistika(client, owner, org, employee):
    h = _auth(owner["token"])
    d1 = _upload(client, owner["token"], org["id"], "Alpha_Reglament.docx")
    d2 = _upload(client, owner["token"], org["id"], "Beta_Policy.docx")
    d3 = _upload(client, employee["token"], org["id"], "Alpha_Employee.docx")

    # poisk po imeni (registronezavisimyj)
    r = client.get(f"/api/documents?org_id={org['id']}&q=alpha", headers=h).json()
    ids = {x["id"] for x in r}
    assert d1["id"] in ids and d3["id"] in ids and d2["id"] not in ids

    # filtr po avtoru zagruzki
    r = client.get(
        f"/api/documents?org_id={org['id']}&uploaded_by={employee['user']['id']}", headers=h
    ).json()
    ids = {x["id"] for x in r}
    assert d3["id"] in ids and d1["id"] not in ids

    # filtr po rasshireniyu
    r = client.get(f"/api/documents?org_id={org['id']}&ext=docx", headers=h).json()
    assert r and all(x["ext"] == "docx" for x in r)
    assert client.get(f"/api/documents?org_id={org['id']}&ext=pdf", headers=h).json() == []

    # filtr po statusu
    r = client.get(f"/api/documents?org_id={org['id']}&status=ready", headers=h).json()
    assert r and all(x["status"] == "ready" for x in r)

    # statistika uchastnikov: kolichestvo dokumentov i zadach
    mems = client.get(f"/api/orgs/{org['id']}/members", headers=h).json()
    emp = next(m for m in mems if m["user_id"] == employee["user"]["id"])
    assert emp["documents_count"] >= 2  # dash_emp.docx + Alpha_Employee.docx
    assert emp["tasks_count"] >= 1
    own = next(m for m in mems if m["user_id"] == owner["user"]["id"])
    assert own["documents_count"] >= 3  # dash_owner + Alpha_Reglament + Beta_Policy


def test_audit_chteniya_restricted(client, owner, org, viewer):
    doc = _upload(client, owner["token"], org["id"], "Secret_Restricted.docx")
    doc_id = doc["id"]

    assert (
        client.patch(
            f"/api/documents/{doc_id}/access-level",
            json={"access_level": "restricted"},
            headers=_auth(owner["token"]),
        ).status_code
        == 200
    )

    # VIEWER bez granta — 403, dostup k dokumentu ne fiksiruetsya
    assert client.get(f"/api/documents/{doc_id}", headers=_auth(viewer["token"])).status_code == 403
    aud = client.get(
        f"/api/orgs/{org['id']}/audit",
        params={"action": "document.read_restricted"},
        headers=_auth(owner["token"]),
    ).json()
    assert all(a["entity_id"] != doc_id for a in aud)

    # vydaem dostup — VIEWER chitaet, sobytie v zhurnale
    assert (
        client.post(
            f"/api/documents/{doc_id}/access",
            json={"user_id": viewer["user"]["id"]},
            headers=_auth(owner["token"]),
        ).status_code
        == 201
    )
    assert client.get(f"/api/documents/{doc_id}", headers=_auth(viewer["token"])).status_code == 200

    aud = client.get(
        f"/api/orgs/{org['id']}/audit",
        params={"action": "document.read_restricted"},
        headers=_auth(owner["token"]),
    ).json()
    assert any(
        a["entity_id"] == doc_id and a["user_id"] == viewer["user"]["id"] and a["action"] == "document.read_restricted"
        for a in aud
    )
