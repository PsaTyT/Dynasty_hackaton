# tests/test_e2e.py — skvoznoj scenarij: registraciya -> dokument -> analiz -> otchety -> zadacha
import io
import json
import os
import tempfile
from pathlib import Path

if "RADAR_DB" not in os.environ:
    _tmp = tempfile.mkdtemp(prefix="radar_e2e_")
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
    d.add_paragraph("Внутренний регламент хранения документов.")
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _report(doc_id: str, doc_name: str) -> dict:
    return {
        "document_id": doc_id,
        "document_name": doc_name,
        "checked_at": "2026-01-01T00:00:00Z",
        "normative_basis_verified_on": None,
        "scope": "full_document",
        "model": "demo-model",
        "extracted_fragments": 1,
        "summary": {"must_change": 1},
        "findings": [
            {
                "title": "Хранение документов",
                "reference": "ст. 5",
                "requirement_text": "Хранить документы 5 лет",
                "source_url": "https://example.org/req",
                "status": "must_change",
                "explanation": "В регламенте не указан срок хранения",
                "matches": [],
                "related_fragments": [],
                "problems": ["Не указан срок"],
                "recommendations": ["Указать срок 5 лет"],
            }
        ],
        "document_checks": [],
    }


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def test_skvoznoj_scenarij(client):
    # 1. registraciya + podtverzhdenie email
    reg = _reg(client, "e2e_owner@bank.ru", "E2E Owner")
    assert reg["email_verification_token"]
    assert (
        client.post(
            "/api/auth/verify-email", json={"token": reg["email_verification_token"]}
        ).status_code
        == 200
    )
    h = _auth(reg["token"])

    # 2. organizaciya
    org = client.post(
        "/api/orgs",
        json={
            "name": "E2E Bank",
            "inn": "7700999888",
            "country": "RU",
            "industry": "Банки",
        },
        headers=h,
    )
    assert org.status_code == 201, org.text
    org_id = org.json()["id"]

    # 3. analyst + viewer v organizacii
    a = _reg(client, "e2e_analyst@bank.ru", "E2E Analyst")
    ha = _auth(a["token"])
    assert (
        client.post(
            f"/api/orgs/{org_id}/members",
            json={"email": "e2e_analyst@bank.ru", "role": "COMPLIANCE_MANAGER"},
            headers=h,
        ).status_code
        == 201
    )

    v = _reg(client, "e2e_viewer@bank.ru", "E2E Viewer")
    hv = _auth(v["token"])
    assert (
        client.post(
            f"/api/orgs/{org_id}/members",
            json={"email": "e2e_viewer@bank.ru", "role": "VIEWER"},
            headers=h,
        ).status_code
        == 201
    )

    # 4. zagruzka dokumenta
    up = client.post(
        f"/api/documents/upload?org_id={org_id}",
        files={"file": ("e2e_reglament.docx", _docx_bytes(), DOCX_MIME)},
        headers=h,
    )
    assert up.status_code == 201, up.text
    doc = up.json()["document"]
    doc_id = doc["id"]
    assert doc["status"] == "pending"

    # 5. imitaciya GigaChat-analiza: queue -> claim -> finish
    assert db.queue_analysis(doc_id) is not None
    assert db.claim_analysis(doc_id) is not None
    db.finish_analysis(
        doc_id, report=json.dumps(_report(doc_id, doc["original_name"]), ensure_ascii=False)
    )

    got = client.get(f"/api/documents/{doc_id}", headers=h)
    assert got.json()["status"] == "ready"

    rep = client.get(f"/api/documents/{doc_id}/report", headers=h)
    assert rep.status_code == 200, rep.text
    assert rep.json()["findings"][0]["status"] == "must_change"

    pdf = client.get(f"/api/documents/{doc_id}/report.pdf", headers=h)
    assert pdf.status_code == 200
    assert pdf.content.startswith(b"%PDF")

    # 6. normativnoe trebovanie
    req = client.post(
        "/api/requirements",
        json={"title": "E2E требование", "text": "Хранить документы 5 лет", "status": "new"},
        headers=ha,
    )
    assert req.status_code == 201, req.text
    req_id = req.json()["id"]

    # 7. zadacha: naznachaem analitiku, on menyayet status
    task = client.post(
        "/api/tasks",
        params={"org_id": org_id},
        json={
            "title": "E2E задача",
            "assignee_id": a["user"]["id"],
            "requirement_id": req_id,
            "priority": "high",
        },
        headers=ha,
    )
    assert task.status_code == 201, task.text
    task_id = task.json()["id"]

    my = client.get("/api/tasks", params={"org_id": org_id}, headers=ha).json()
    assert any(t["id"] == task_id for t in my)
    upd = client.patch(f"/api/tasks/{task_id}", json={"status": "in_progress"}, headers=ha)
    assert upd.status_code == 200
    assert upd.json()["status"] == "in_progress"

    # 8. svodnye otchety
    s = client.get("/api/reports/summary", params={"org_id": org_id}, headers=h)
    assert s.status_code == 200
    sj = s.json()
    assert sj["documents"]["total"] >= 1
    assert sj["analyses"]["documents_with_report"] >= 1
    assert sj["analyses"]["findings_total"] >= 1
    assert sj["tasks"]["total"] >= 1

    risks = client.get("/api/reports/risks", params={"org_id": org_id}, headers=h).json()
    assert any(r["document_id"] == doc_id for r in risks)

    docs_rep = client.get("/api/reports/documents", params={"org_id": org_id}, headers=h).json()
    drow = next(d for d in docs_rep if d["id"] == doc_id)
    assert drow["findings_total"] == 1

    pdf_sum = client.get("/api/reports/summary.pdf", params={"org_id": org_id}, headers=h)
    assert pdf_sum.status_code == 200
    assert pdf_sum.content.startswith(b"%PDF")

    # 9. uvedomleniya
    an = client.get("/api/notifications", headers=ha).json()
    assert any(n["kind"] == "task_assigned" for n in an)
    on = client.get("/api/notifications", headers=h).json()
    assert any(n["kind"] == "analysis_ready" for n in on)

    # 10. audit
    aud = client.get(f"/api/orgs/{org_id}/audit", headers=h).json()
    actions = {x["action"] for x in aud}
    assert {"org.create", "document.upload", "task.create", "task.update"} <= actions

    # 11. ACL: organichennyj dokument vidit tolko po vydannomu dostupu
    assert (
        client.patch(
            f"/api/documents/{doc_id}/access-level",
            json={"access_level": "restricted"},
            headers=h,
        ).status_code
        == 200
    )
    assert client.get(f"/api/documents/{doc_id}", headers=hv).status_code == 403
    grant = client.post(
        f"/api/documents/{doc_id}/access",
        json={"user_id": v["user"]["id"]},
        headers=h,
    )
    assert grant.status_code == 201
    assert client.get(f"/api/documents/{doc_id}", headers=hv).status_code == 200
