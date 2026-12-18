# tests/test_roles5.py — 5-rolnaya matrica iz TZ i migraciya so staryh rolej
import io
import os
import tempfile
from pathlib import Path

if "RADAR_DB" not in os.environ:
    _tmp = tempfile.mkdtemp(prefix="radar_roles5_")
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
    d.add_paragraph("Тестовый внутренний регламент.")
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="module")
def owner(client):
    return _reg(client, "r5_owner@bank.ru", "Owner")


@pytest.fixture(scope="module")
def org(client, owner):
    r = client.post(
        "/api/orgs",
        json={"name": "Roles5 Bank", "inn": "7700123000"},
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
def admin(client, owner, org):
    return _add_member(client, owner, org, "r5_admin@bank.ru", "ORG_ADMIN", "Admin")


@pytest.fixture(scope="module")
def compliance(client, owner, org):
    return _add_member(
        client, owner, org, "r5_compliance@bank.ru", "COMPLIANCE_MANAGER", "Compliance"
    )


@pytest.fixture(scope="module")
def employee(client, owner, org):
    return _add_member(client, owner, org, "r5_employee@bank.ru", "EMPLOYEE", "Employee")


@pytest.fixture(scope="module")
def viewer(client, owner, org):
    return _add_member(client, owner, org, "r5_viewer@bank.ru", "VIEWER", "Viewer")


def test_owner_i_spisok_uchastnikov(client, owner, org, admin, compliance, employee, viewer):
    assert org["role"] == "OWNER"
    me = client.get("/api/auth/me", headers=_auth(owner["token"])).json()
    my_org = next(o for o in me["organizations"] if o["id"] == org["id"])
    assert my_org["role"] == "OWNER"

    # member.view: OWNER, ORG_ADMIN, COMPLIANCE_MANAGER
    for u in (owner, admin, compliance):
        assert (
            client.get(f"/api/orgs/{org['id']}/members", headers=_auth(u["token"])).status_code
            == 200
        )
    # EMPLOYEE i VIEWER ne vidyat spisok sotrudnikov
    for u in (employee, viewer):
        assert (
            client.get(f"/api/orgs/{org['id']}/members", headers=_auth(u["token"])).status_code
            == 403
        )


def test_org_admin_ogranichenno_upravlyaet(client, owner, org, admin):
    newbie = _reg(client, "r5_newbie@bank.ru", "Newbie")
    assert (
        client.post(
            f"/api/orgs/{org['id']}/members",
            json={"email": "r5_newbie@bank.ru", "role": "EMPLOYEE"},
            headers=_auth(admin["token"]),
        ).status_code
        == 201
    )
    uid = newbie["user"]["id"]

    # ORG_ADMIN ne mozhet naznachit OWNER/ORG_ADMIN
    for role in ("ORG_ADMIN", "OWNER"):
        rr = client.patch(
            f"/api/orgs/{org['id']}/members/{uid}",
            json={"role": role},
            headers=_auth(admin["token"]),
        )
        assert rr.status_code == 403

    # ne mozhet menyat OWNER i drugih ORG_ADMIN
    assert (
        client.patch(
            f"/api/orgs/{org['id']}/members/{owner['user']['id']}",
            json={"role": "EMPLOYEE"},
            headers=_auth(admin["token"]),
        ).status_code
        == 403
    )
    assert (
        client.patch(
            f"/api/orgs/{org['id']}/members/{admin['user']['id']}",
            json={"role": "EMPLOYEE"},
            headers=_auth(admin["token"]),
        ).status_code
        == 403
    )
    assert (
        client.delete(
            f"/api/orgs/{org['id']}/members/{owner['user']['id']}",
            headers=_auth(admin["token"]),
        ).status_code
        == 403
    )

    # obychnymi sotrudnikami upravlyaet
    assert (
        client.patch(
            f"/api/orgs/{org['id']}/members/{uid}",
            json={"role": "VIEWER"},
            headers=_auth(admin["token"]),
        ).status_code
        == 200
    )
    assert (
        client.delete(
            f"/api/orgs/{org['id']}/members/{uid}", headers=_auth(admin["token"])
        ).status_code
        == 200
    )

    # ne mozhet priglashat OWNER/ORG_ADMIN
    for role in ("ORG_ADMIN", "OWNER"):
        rr = client.post(
            f"/api/orgs/{org['id']}/invitations",
            json={"email": "r5_invite@bank.ru", "role": role},
            headers=_auth(admin["token"]),
        )
        assert rr.status_code == 403


def test_owner_naznachaet_owner_i_zashchita_poslednego(client, owner, org):
    u = _reg(client, "r5_second@bank.ru", "Second")
    assert (
        client.post(
            f"/api/orgs/{org['id']}/members",
            json={"email": "r5_second@bank.ru", "role": "EMPLOYEE"},
            headers=_auth(owner["token"]),
        ).status_code
        == 201
    )
    uid = u["user"]["id"]

    # OWNER mozhet naznachit vtorogo OWNER
    r = client.patch(
        f"/api/orgs/{org['id']}/members/{uid}",
        json={"role": "OWNER"},
        headers=_auth(owner["token"]),
    )
    assert r.status_code == 200
    assert r.json()["role"] == "OWNER"

    # i demotirovat ego, poka est drugoj OWNER
    r = client.patch(
        f"/api/orgs/{org['id']}/members/{uid}",
        json={"role": "EMPLOYEE"},
        headers=_auth(owner["token"]),
    )
    assert r.status_code == 200

    # poslednego OWNER nelzya ubrat/udalit
    assert (
        client.patch(
            f"/api/orgs/{org['id']}/members/{owner['user']['id']}",
            json={"role": "EMPLOYEE"},
            headers=_auth(owner["token"]),
        ).status_code
        == 409
    )
    assert (
        client.delete(
            f"/api/orgs/{org['id']}/members/{owner['user']['id']}",
            headers=_auth(owner["token"]),
        ).status_code
        == 409
    )


def test_employee_svoj_dokument(client, owner, org, employee, viewer):
    up = client.post(
        f"/api/documents/upload?org_id={org['id']}",
        files={"file": ("r5_employee.docx", _docx_bytes(), DOCX_MIME)},
        headers=_auth(employee["token"]),
    )
    assert up.status_code == 201, up.text
    own_doc = up.json()["document"]["id"]

    up_owner = client.post(
        f"/api/documents/upload?org_id={org['id']}",
        files={"file": ("r5_owner.docx", _docx_bytes(), DOCX_MIME)},
        headers=_auth(owner["token"]),
    )
    assert up_owner.status_code == 201
    owner_doc = up_owner.json()["document"]["id"]

    # EMPLOYEE vidit svoj, no ne chuzhoj korporativnyj dokument
    assert client.get(f"/api/documents/{own_doc}", headers=_auth(employee["token"])).status_code == 200
    assert client.get(f"/api/documents/{owner_doc}", headers=_auth(employee["token"])).status_code == 403

    ids = [d["id"] for d in client.get(
        f"/api/documents?org_id={org['id']}", headers=_auth(employee["token"])
    ).json()]
    assert own_doc in ids
    assert owner_doc not in ids

    # document.update_own: employee menyayet status tolko svoego dokumenta
    assert (
        client.patch(
            f"/api/documents/{own_doc}/status",
            json={"status": "processing"},
            headers=_auth(employee["token"]),
        ).status_code
        == 200
    )
    assert (
        client.patch(
            f"/api/documents/{owner_doc}/status",
            json={"status": "processing"},
            headers=_auth(employee["token"]),
        ).status_code
        == 403
    )

    # EMPLOYEE ne upravlyaet ACL
    assert (
        client.patch(
            f"/api/documents/{own_doc}/access-level",
            json={"access_level": "restricted"},
            headers=_auth(employee["token"]),
        ).status_code
        == 403
    )

    # VIEWER ne mozhet zagruzhat
    assert (
        client.post(
            f"/api/documents/upload?org_id={org['id']}",
            files={"file": ("r5_viewer.docx", _docx_bytes(), DOCX_MIME)},
            headers=_auth(viewer["token"]),
        ).status_code
        == 403
    )

    # VIEWER ne vidit chuzhie dokumenty bez granta
    assert client.get(f"/api/documents/{owner_doc}", headers=_auth(viewer["token"])).status_code == 403


def test_compliance_vidit_korporativnye_dokumenty(client, owner, org, compliance):
    up = client.post(
        f"/api/documents/upload?org_id={org['id']}",
        files={"file": ("r5_comp_upload.docx", _docx_bytes(), DOCX_MIME)},
        headers=_auth(compliance["token"]),
    )
    assert up.status_code == 201, up.text

    up_owner = client.post(
        f"/api/documents/upload?org_id={org['id']}",
        files={"file": ("r5_comp_owner_doc.docx", _docx_bytes(), DOCX_MIME)},
        headers=_auth(owner["token"]),
    )
    assert up_owner.status_code == 201
    owner_doc = up_owner.json()["document"]["id"]

    # COMPLIANCE_MANAGER (document.read.all) vidit korporativnyj dokument
    assert client.get(f"/api/documents/{owner_doc}", headers=_auth(compliance["token"])).status_code == 200

    # no ne upravlyaet ACL (document.acl net)
    assert (
        client.patch(
            f"/api/documents/{owner_doc}/access-level",
            json={"access_level": "restricted"},
            headers=_auth(compliance["token"]),
        ).status_code
        == 403
    )


def test_migraciya_staryh_rolej(client):
    o = _reg(client, "r5_mig_owner@bank.ru", "MigOwner")
    org = client.post(
        "/api/orgs", json={"name": "Migr Org", "inn": "7700000001"}, headers=_auth(o["token"])
    ).json()
    org_id = org["id"]
    owner_id = o["user"]["id"]

    emails = {
        "adm": "r5_mig_adm@bank.ru",
        "an": "r5_mig_an@bank.ru",
        "mg": "r5_mig_mg@bank.ru",
        "vw": "r5_mig_vw@bank.ru",
    }
    ids = {}
    for key, email in emails.items():
        u = _reg(client, email, "Mig")
        r = client.post(
            f"/api/orgs/{org_id}/members",
            json={"email": email, "role": "EMPLOYEE"},
            headers=_auth(o["token"]),
        )
        assert r.status_code == 201, r.text
        ids[key] = u["user"]["id"]

    # imitiruem staruyu 4-rolnuyu model
    db.update_member_role(owner_id, org_id, "admin")
    db.update_member_role(ids["adm"], org_id, "admin")
    db.update_member_role(ids["an"], org_id, "analyst")
    db.update_member_role(ids["mg"], org_id, "manager")
    db.update_member_role(ids["vw"], org_id, "viewer")

    db._migrate_roles_to_5()

    assert db.get_membership(owner_id, org_id)["role"] == "OWNER"
    assert db.get_membership(ids["adm"], org_id)["role"] == "ORG_ADMIN"
    assert db.get_membership(ids["an"], org_id)["role"] == "COMPLIANCE_MANAGER"
    assert db.get_membership(ids["mg"], org_id)["role"] == "EMPLOYEE"
    assert db.get_membership(ids["vw"], org_id)["role"] == "VIEWER"
