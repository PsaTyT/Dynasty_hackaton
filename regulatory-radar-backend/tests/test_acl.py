# tests/test_acl.py — ogranichennyj dostup k dokumentam
import io
import os
import tempfile
from pathlib import Path

if "RADAR_DB" not in os.environ:
    _tmp = tempfile.mkdtemp(prefix="radar_acl_")
    os.environ["RADAR_DB"] = str(Path(_tmp) / "test.db")
    os.environ["RADAR_UPLOADS"] = str(Path(_tmp) / "uploads")
    os.environ["RADAR_MAX_MB"] = "1"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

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
    d.add_paragraph("Ограниченный внутренний регламент.")
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="module")
def owner(client):
    return _reg(client, "acl_owner@bank.ru", "Owner")


@pytest.fixture(scope="module")
def org(client, owner):
    r = client.post(
        "/api/orgs",
        json={"name": "ACL Bank", "inn": "7700333444"},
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


@pytest.fixture(scope="module")
def viewer(client, owner, org):
    return _add_member(client, owner, org, "acl_viewer@bank.ru", "VIEWER", "Viewer")


@pytest.fixture(scope="module")
def manager(client, owner, org):
    return _add_member(client, owner, org, "acl_manager@bank.ru", "EMPLOYEE", "Manager")


@pytest.fixture(scope="module")
def compliance(client, owner, org):
    return _add_member(
        client, owner, org, "acl_compliance@bank.ru", "COMPLIANCE_MANAGER", "Compliance"
    )


def _upload(client, owner, org):
    r = client.post(
        f"/api/documents/upload?org_id={org['id']}",
        files={"file": ("acl.docx", _docx_bytes(), DOCX_MIME)},
        headers=_auth(owner["token"]),
    )
    assert r.status_code == 201, r.text
    return r.json()["document"]


def test_acl_restricted_document(client, owner, org, viewer, manager, compliance):
    doc = _upload(client, owner, org)
    assert doc["access_level"] == "org"
    doc_id = doc["id"]

    # korporativnyj dokument (access_level=org): OWNER i COMPLIANCE vidyat,
    # VIEWER i EMPLOYEE — tolko svoj/vydannyj (tak ih net)
    assert client.get(f"/api/documents/{doc_id}", headers=_auth(owner["token"])).status_code == 200
    assert client.get(f"/api/documents/{doc_id}", headers=_auth(compliance["token"])).status_code == 200
    assert client.get(f"/api/documents/{doc_id}", headers=_auth(viewer["token"])).status_code == 403
    assert client.get(f"/api/documents/{doc_id}", headers=_auth(manager["token"])).status_code == 403

    # viewer ne mozhet menyat uroven
    r = client.patch(
        f"/api/documents/{doc_id}/access-level",
        json={"access_level": "restricted"},
        headers=_auth(viewer["token"]),
    )
    assert r.status_code == 403

    # owner (OWNER s document.acl) delaet dokument ogranichennym
    r = client.patch(
        f"/api/documents/{doc_id}/access-level",
        json={"access_level": "restricted"},
        headers=_auth(owner["token"]),
    )
    assert r.status_code == 200
    assert r.json()["access_level"] == "restricted"

    # restricted: COMPLIANCE, VIEWER i EMPLOYEE bez vydannogo dostupa ne vidyat
    assert client.get(f"/api/documents/{doc_id}", headers=_auth(compliance["token"])).status_code == 403
    assert client.get(f"/api/documents/{doc_id}", headers=_auth(viewer["token"])).status_code == 403
    assert client.get(f"/api/documents/{doc_id}", headers=_auth(manager["token"])).status_code == 403

    # v spiske viewer dokumenta net
    vids = [
        d["id"]
        for d in client.get(
            f"/api/documents?org_id={org['id']}", headers=_auth(viewer["token"])
        ).json()
    ]
    assert doc_id not in vids

    # skachivanie tozhe zablokirovano
    assert (
        client.get(f"/api/documents/{doc_id}/download", headers=_auth(viewer["token"])).status_code
        == 403
    )

    # otchety tozhe ne raskryvayut restricted-dokument
    rep_viewer = client.get(
        "/api/reports/documents", params={"org_id": org["id"]}, headers=_auth(viewer["token"])
    )
    assert rep_viewer.status_code == 200
    assert all(d["id"] != doc_id for d in rep_viewer.json())

    rep_owner = client.get(
        "/api/reports/documents", params={"org_id": org["id"]}, headers=_auth(owner["token"])
    )
    assert any(d["id"] == doc_id for d in rep_owner.json())

    sum_viewer = client.get(
        "/api/reports/summary", params={"org_id": org["id"]}, headers=_auth(viewer["token"])
    ).json()
    assert sum_viewer["documents"]["total"] == 0

    sum_owner = client.get(
        "/api/reports/summary", params={"org_id": org["id"]}, headers=_auth(owner["token"])
    ).json()
    assert sum_owner["documents"]["total"] >= 1

    # owner vidit
    assert client.get(f"/api/documents/{doc_id}", headers=_auth(owner["token"])).status_code == 200

    # vydat dostup vieweru
    r = client.post(
        f"/api/documents/{doc_id}/access",
        json={"user_id": viewer["user"]["id"]},
        headers=_auth(owner["token"]),
    )
    assert r.status_code == 201, r.text
    assert client.get(f"/api/documents/{doc_id}", headers=_auth(viewer["token"])).status_code == 200

    sum_viewer2 = client.get(
        "/api/reports/summary", params={"org_id": org["id"]}, headers=_auth(viewer["token"])
    ).json()
    assert sum_viewer2["documents"]["total"] == 1

    vids = [
        d["id"]
        for d in client.get(
            f"/api/documents?org_id={org['id']}", headers=_auth(viewer["token"])
        ).json()
    ]
    assert doc_id in vids

    # spisok dostupa
    acc = client.get(f"/api/documents/{doc_id}/access", headers=_auth(owner["token"]))
    assert acc.status_code == 200
    assert [x["user_id"] for x in acc.json()] == [viewer["user"]["id"]]

    # otobrat dostup
    assert (
        client.delete(
            f"/api/documents/{doc_id}/access/{viewer['user']['id']}",
            headers=_auth(owner["token"]),
        ).status_code
        == 200
    )
    assert client.get(f"/api/documents/{doc_id}", headers=_auth(viewer["token"])).status_code == 403

    # neuchastnik organizacii ne mozhet poluchit dostup
    outsider = _reg(client, "acl_outsider@bank.ru", "Outsider")
    r = client.post(
        f"/api/documents/{doc_id}/access",
        json={"user_id": outsider["user"]["id"]},
        headers=_auth(owner["token"]),
    )
    assert r.status_code == 422

    # nevalidnyj uroven
    r = client.patch(
        f"/api/documents/{doc_id}/access-level",
        json={"access_level": "public"},
        headers=_auth(owner["token"]),
    )
    assert r.status_code == 422

    # audit sobytiya ACL
    aud = client.get(
        f"/api/orgs/{org['id']}/audit",
        params={"action": "document.acl_level"},
        headers=_auth(owner["token"]),
    )
    assert aud.status_code == 200
    assert len(aud.json()) >= 1
