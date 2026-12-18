# tests/test_profile_ext.py — profil: dolzhnost, email, nastrojki uvedomlenij, aktivnaya org
import os
import tempfile
from pathlib import Path

if "RADAR_DB" not in os.environ:
    _tmp = tempfile.mkdtemp(prefix="radar_profile_ext_")
    os.environ["RADAR_DB"] = str(Path(_tmp) / "test.db")
    os.environ["RADAR_UPLOADS"] = str(Path(_tmp) / "uploads")
    os.environ["RADAR_MAX_MB"] = "1"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import db  # noqa: E402
from app.main import app  # noqa: E402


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
def owner(client):
    return _reg(client, "pe_owner@bank.ru", "Owner")


@pytest.fixture(scope="module")
def org(client, owner):
    r = client.post(
        "/api/orgs",
        json={"name": "Profile Ext Bank", "inn": "7700555666"},
        headers=_auth(owner["token"]),
    )
    assert r.status_code == 201, r.text
    return r.json()


def test_dolzhnost_i_profil(client, owner, org):
    u = _reg(client, "pe_position@bank.ru", "Position")

    r = client.patch(
        "/api/auth/me",
        json={"position": "Специалист по комплаенсу"},
        headers=_auth(u["token"]),
    )
    assert r.status_code == 200, r.text
    assert r.json()["position"] == "Специалист по комплаенсу"

    me = client.get("/api/auth/me", headers=_auth(u["token"]))
    assert me.json()["user"]["position"] == "Специалист по комплаенсу"

    # dobavim v organizaciyu i proverim, chto dolzhnost vidna v spiske uchastnikov
    r2 = client.post(
        f"/api/orgs/{org['id']}/members",
        json={"email": "pe_position@bank.ru", "role": "COMPLIANCE_MANAGER"},
        headers=_auth(owner["token"]),
    )
    assert r2.status_code == 201
    assert r2.json()["position"] == "Специалист по комплаенсу"

    members = client.get(f"/api/orgs/{org['id']}/members", headers=_auth(owner["token"])).json()
    m = next(x for x in members if x["email"] == "pe_position@bank.ru")
    assert m["position"] == "Специалист по комплаенсу"


def test_smena_email(client, owner):
    _reg(client, "pe_email_old@bank.ru", "Old")
    _reg(client, "pe_email_busy@bank.ru", "Busy")

    u = _reg(client, "pe_email_cur@bank.ru", "Cur")
    h = _auth(u["token"])
    old_email = "pe_email_cur@bank.ru"

    # nevernyj parol
    r = client.post(
        "/api/auth/change-email",
        json={"new_email": "pe_email_new@bank.ru", "password": "wrongpass1"},
        headers=h,
    )
    assert r.status_code == 401

    # zanyatyj email
    r = client.post(
        "/api/auth/change-email",
        json={"new_email": "pe_email_busy@bank.ru", "password": "secret123"},
        headers=h,
    )
    assert r.status_code == 409

    # uspeshnaya smena
    r = client.post(
        "/api/auth/change-email",
        json={"new_email": "pe_email_new@bank.ru", "password": "secret123"},
        headers=h,
    )
    assert r.status_code == 200, r.text
    token = r.json()["dev_token"]
    assert token

    # staryj email bolshe ne loginit, novyj — da
    assert (
        client.post("/api/auth/login", json={"email": old_email, "password": "secret123"}).status_code
        == 401
    )
    login = client.post(
        "/api/auth/login", json={"email": "pe_email_new@bank.ru", "password": "secret123"}
    )
    assert login.status_code == 200

    # posle smeny email trebuet podtverzhdeniya
    me = client.get("/api/auth/me", headers=h)
    assert me.json()["user"]["email"] == "pe_email_new@bank.ru"
    assert me.json()["user"]["email_verified"] is False

    assert client.post("/api/auth/verify-email", json={"token": token}).status_code == 200
    me2 = client.get("/api/auth/me", headers=h)
    assert me2.json()["user"]["email_verified"] is True


def test_nastrojki_uvedomlenij(client):
    u = _reg(client, "pe_notify@bank.ru", "Notify")
    h = _auth(u["token"])
    uid = u["user"]["id"]

    r = client.get("/api/auth/notification-settings", headers=h)
    assert r.status_code == 200
    assert r.json() == {"tasks": True, "analysis": True, "monitoring": True, "membership": True}

    r = client.patch(
        "/api/auth/notification-settings",
        json={"tasks": False, "analysis": False},
        headers=h,
    )
    assert r.status_code == 200
    assert r.json()["tasks"] is False
    assert r.json()["analysis"] is False
    assert r.json()["monitoring"] is True

    # vyklyuchennye tipy ne sozdayutsya
    assert db.add_notification(uid, None, "Задача", kind="task_assigned") is None
    assert db.add_notification(uid, None, "Анализ", kind="analysis_ready") is None
    assert db.add_notification(uid, None, "Публикации", kind="monitoring_new") is not None

    notes = client.get("/api/notifications", headers=h).json()
    kinds = [n["kind"] for n in notes]
    assert "task_assigned" not in kinds
    assert "monitoring_new" in kinds

    # vklyuchaem obratno
    r = client.patch("/api/auth/notification-settings", json={"tasks": True}, headers=h)
    assert r.json()["tasks"] is True
    assert db.add_notification(uid, None, "Задача снова", kind="task_assigned") is not None


def test_aktivnaya_organizaciya(client, owner, org):
    u = _reg(client, "pe_active@bank.ru", "Active")
    h = _auth(u["token"])

    my_org = client.post(
        "/api/orgs", json={"name": "Active Org", "inn": "7700666777"}, headers=h
    )
    assert my_org.status_code == 201
    my_org_id = my_org.json()["id"]

    r = client.patch("/api/auth/active-org", json={"org_id": my_org_id}, headers=h)
    assert r.status_code == 200
    me = client.get("/api/auth/me", headers=h)
    assert me.json()["active_org_id"] == my_org_id

    # chuzhaya organizaciya — nelzya
    r2 = client.patch("/api/auth/active-org", json={"org_id": org["id"]}, headers=h)
    assert r2.status_code == 403


def test_aktivnaya_org_sbrasyvaetsya_pri_udalenii(client, owner, org):
    u = _reg(client, "pe_active_remove@bank.ru", "ActiveRem")
    h = _auth(u["token"])

    assert (
        client.post(
            f"/api/orgs/{org['id']}/members",
            json={"email": "pe_active_remove@bank.ru", "role": "EMPLOYEE"},
            headers=_auth(owner["token"]),
        ).status_code
        == 201
    )
    assert (
        client.patch("/api/auth/active-org", json={"org_id": org["id"]}, headers=h).status_code
        == 200
    )
    assert client.get("/api/auth/me", headers=h).json()["active_org_id"] == org["id"]

    assert (
        client.delete(
            f"/api/orgs/{org['id']}/members/{u['user']['id']}",
            headers=_auth(owner["token"]),
        ).status_code
        == 200
    )
    assert client.get("/api/auth/me", headers=h).json()["active_org_id"] is None
