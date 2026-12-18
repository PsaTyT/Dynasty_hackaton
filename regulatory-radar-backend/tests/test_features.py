# tests/test_features.py — testy novyh vozmozhnostej: requirements, tasks, reports,
# audit, invitations, notifications, polya organizacii i prava.
import os
import tempfile
from pathlib import Path

# esli test_api uzhe zadal vremennye puti — ispolzuem ih; inache sozdaem svoi
if "RADAR_DB" not in os.environ:
    _tmp = tempfile.mkdtemp(prefix="radar_feat_")
    os.environ["RADAR_DB"] = str(Path(_tmp) / "test.db")
    os.environ["RADAR_UPLOADS"] = str(Path(_tmp) / "uploads")
    os.environ["RADAR_MAX_MB"] = "1"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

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
    return _reg(client, "feat_owner@bank.ru", "Owner")


@pytest.fixture(scope="module")
def org(client, owner):
    r = client.post(
        "/api/orgs",
        json={
            "name": "Feature Bank",
            "inn": "7700111222",
            "country": "RU",
            "industry": "Банки",
            "site": "https://feature.bank",
            "contact_email": "info@feature.bank",
        },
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
def analyst(client, owner, org):
    return _add_member(client, owner, org, "feat_analyst@bank.ru", "COMPLIANCE_MANAGER", "Analyst")


@pytest.fixture(scope="module")
def manager(client, owner, org):
    return _add_member(client, owner, org, "feat_manager@bank.ru", "EMPLOYEE", "Manager")


@pytest.fixture(scope="module")
def viewer(client, owner, org):
    return _add_member(client, owner, org, "feat_viewer@bank.ru", "VIEWER", "Viewer")


def test_polya_organizacii_i_patch(client, owner, org, viewer):
    assert org["country"] == "RU"
    assert org["industry"] == "Банки"
    assert org["site"] == "https://feature.bank"
    assert org["contact_email"] == "info@feature.bank"

    r = client.patch(
        f"/api/orgs/{org['id']}",
        json={"industry": "Финансы", "site": "https://fin.bank"},
        headers=_auth(owner["token"]),
    )
    assert r.status_code == 200, r.text
    assert r.json()["industry"] == "Финансы"
    assert r.json()["site"] == "https://fin.bank"

    # viewer ne mozhet menyat organizaciyu
    r2 = client.patch(
        f"/api/orgs/{org['id']}",
        json={"industry": "Нельзя"},
        headers=_auth(viewer["token"]),
    )
    assert r2.status_code == 403

    # slishkom korotkoe imya
    r3 = client.patch(
        f"/api/orgs/{org['id']}",
        json={"name": "X"},
        headers=_auth(owner["token"]),
    )
    assert r3.status_code == 422


def test_trebovaniya_lifecycle_i_prava(client, owner, analyst, manager, viewer):
    payload = {
        "title": "Требование ЦБ о хранении документов",
        "text": "Организация обязана хранить документы не менее 5 лет.",
        "source_name": "Банк России",
        "source_url": "https://cbr.ru/example",
        "category": "Персональные данные",
        "applicability": "Кредитные организации",
        "published_at": "2026-01-10",
        "effective_at": "2026-03-01",
        "status": "new",
    }

    # bez prava requirement.manage
    assert client.post("/api/requirements", json=payload, headers=_auth(viewer["token"])).status_code == 403
    assert client.post("/api/requirements", json=payload, headers=_auth(manager["token"])).status_code == 403

    # sozdaet analyst (pravo est)
    r = client.post("/api/requirements", json=payload, headers=_auth(analyst["token"]))
    assert r.status_code == 201, r.text
    req = r.json()
    assert req["title"] == payload["title"]
    assert req["status"] == "new"

    # chitat mogut vse
    r2 = client.get("/api/requirements", headers=_auth(viewer["token"]))
    assert r2.status_code == 200
    assert req["id"] in [x["id"] for x in r2.json()]

    # filtr po kategorii i poluchenie po id
    r3 = client.get("/api/requirements", params={"category": "Персональные данные"}, headers=_auth(owner["token"]))
    assert r3.status_code == 200
    assert req["id"] in [x["id"] for x in r3.json()]

    # poisk po tekstu
    r3b = client.get("/api/requirements", params={"q": "хранить"}, headers=_auth(owner["token"]))
    assert r3b.status_code == 200
    assert req["id"] in [x["id"] for x in r3b.json()]

    r4 = client.get(f"/api/requirements/{req['id']}", headers=_auth(owner["token"]))
    assert r4.status_code == 200

    # smena statusa
    r5 = client.patch(
        f"/api/requirements/{req['id']}",
        json={"status": "reviewing"},
        headers=_auth(owner["token"]),
    )
    assert r5.status_code == 200
    assert r5.json()["status"] == "reviewing"

    # nevalidnyj status
    r6 = client.patch(
        f"/api/requirements/{req['id']}",
        json={"status": "krivoj"},
        headers=_auth(owner["token"]),
    )
    assert r6.status_code == 422

    # udalenie
    r7 = client.delete(f"/api/requirements/{req['id']}", headers=_auth(owner["token"]))
    assert r7.status_code == 200
    assert client.get(f"/api/requirements/{req['id']}", headers=_auth(owner["token"])).status_code == 404


def test_zadachi_lifecycle_i_roli(client, owner, analyst, manager, viewer, org):
    # viewer i manager ne mogut sozdavat
    assert client.post(
        "/api/tasks", params={"org_id": org["id"]}, json={"title": "Нельзя"}, headers=_auth(viewer["token"])
    ).status_code == 403
    assert client.post(
        "/api/tasks", params={"org_id": org["id"]}, json={"title": "Нельзя"}, headers=_auth(manager["token"])
    ).status_code == 403

    # owner sozdaet i naznachaet manageru
    r = client.post(
        "/api/tasks",
        params={"org_id": org["id"]},
        json={
            "title": "Проверить регламент хранения",
            "description": "Сверить с новым требованием ЦБ",
            "assignee_id": manager["user"]["id"],
            "due_date": "2026-01-31",
            "priority": "high",
            "status": "new",
        },
        headers=_auth(owner["token"]),
    )
    assert r.status_code == 201, r.text
    task = r.json()
    assert task["assignee_id"] == manager["user"]["id"]
    assert task["assignee_email"] == "feat_manager@bank.ru"

    # manager vidit tolko svoi
    r2 = client.get("/api/tasks", params={"org_id": org["id"]}, headers=_auth(manager["token"]))
    assert r2.status_code == 200
    assert [t["id"] for t in r2.json()] == [task["id"]]

    # viewer vidit pustoj spisok (svoih net)
    r3 = client.get("/api/tasks", params={"org_id": org["id"]}, headers=_auth(viewer["token"]))
    assert r3.status_code == 200
    assert r3.json() == []

    # manager menyaet status svoej zadachi
    r4 = client.patch(
        f"/api/tasks/{task['id']}",
        json={"status": "in_progress"},
        headers=_auth(manager["token"]),
    )
    assert r4.status_code == 200
    assert r4.json()["status"] == "in_progress"

    # no izmenit nazvanie manageru nelzya
    r5 = client.patch(
        f"/api/tasks/{task['id']}",
        json={"title": "Другое название"},
        headers=_auth(manager["token"]),
    )
    assert r5.status_code == 403

    # zadacha dlya analitika: manager chuzhuyu ne vidit
    r6 = client.post(
        "/api/tasks",
        params={"org_id": org["id"]},
        json={"title": "Закрыть пробел", "assignee_id": analyst["user"]["id"]},
        headers=_auth(owner["token"]),
    )
    assert r6.status_code == 201
    other_task = r6.json()
    assert client.get(f"/api/tasks/{other_task['id']}", headers=_auth(manager["token"])).status_code == 403

    # owner menyaet ispolnitelya
    r7 = client.patch(
        f"/api/tasks/{task['id']}",
        json={"assignee_id": analyst["user"]["id"], "status": "review"},
        headers=_auth(owner["token"]),
    )
    assert r7.status_code == 200
    assert r7.json()["assignee_id"] == analyst["user"]["id"]

    # neuchastnik ne mozhet byt ispolnitelem
    outsider = _reg(client, "feat_outsider@bank.ru", "Outsider")
    r8 = client.patch(
        f"/api/tasks/{task['id']}",
        json={"assignee_id": outsider["user"]["id"]},
        headers=_auth(owner["token"]),
    )
    assert r8.status_code == 422

    # udalyat mozhet tolko upravlyayuschij
    assert client.delete(f"/api/tasks/{task['id']}", headers=_auth(viewer["token"])).status_code == 403
    assert client.delete(f"/api/tasks/{task['id']}", headers=_auth(owner["token"])).status_code == 200
    assert client.get(f"/api/tasks/{task['id']}", headers=_auth(owner["token"])).status_code == 404


def test_otchet_svodka(client, owner, analyst, viewer, org):
    r = client.get("/api/reports/summary", params={"org_id": org["id"]}, headers=_auth(owner["token"]))
    assert r.status_code == 200, r.text
    data = r.json()
    for key in ("org_id", "generated_at", "members", "documents", "analyses", "requirements", "tasks"):
        assert key in data
    assert data["members"] >= 4
    assert "total" in data["documents"] and "by_status" in data["documents"]
    assert "by_status" in data["tasks"]
    assert "findings_total" in data["analyses"]

    # viewer tozhe vidit otchet
    assert client.get("/api/reports/summary", params={"org_id": org["id"]}, headers=_auth(viewer["token"])).status_code == 200

    # outsider ne vidit
    outsider = _reg(client, "feat_outsider2@bank.ru", "Outsider2")
    r2 = client.get("/api/reports/summary", params={"org_id": org["id"]}, headers=_auth(outsider["token"]))
    assert r2.status_code == 403


def test_audit_zhurnal(client, owner, analyst, org):
    # sozdaem dejstvie, chtoby bylo chto logirovat
    client.post(
        "/api/tasks",
        params={"org_id": org["id"]},
        json={"title": "Задача для аудита"},
        headers=_auth(owner["token"]),
    )

    r = client.get(f"/api/orgs/{org['id']}/audit", headers=_auth(owner["token"]))
    assert r.status_code == 200, r.text
    actions = [a["action"] for a in r.json()]
    assert "org.create" in actions
    assert "task.create" in actions

    # filtr po action
    r2 = client.get(
        f"/api/orgs/{org['id']}/audit",
        params={"action": "task.create"},
        headers=_auth(owner["token"]),
    )
    assert r2.status_code == 200
    assert all(a["action"] == "task.create" for a in r2.json())

    # ne-admin ne chitaet audit
    assert client.get(f"/api/orgs/{org['id']}/audit", headers=_auth(analyst["token"])).status_code == 403


def test_priglasheniya(client, owner, analyst, org):
    # analyst ne mozhet sozdavat priglashenie
    r0 = client.post(
        f"/api/orgs/{org['id']}/invitations",
        json={"email": "feat_invited@bank.ru", "role": "EMPLOYEE"},
        headers=_auth(analyst["token"]),
    )
    assert r0.status_code == 403

    # owner sozdaet priglashenie
    r = client.post(
        f"/api/orgs/{org['id']}/invitations",
        json={"email": "feat_invited@bank.ru", "role": "EMPLOYEE"},
        headers=_auth(owner["token"]),
    )
    assert r.status_code == 201, r.text
    inv = r.json()
    assert inv["token"]
    assert inv["status"] == "pending"

    # spisok priglashenij
    r2 = client.get(f"/api/orgs/{org['id']}/invitations", headers=_auth(owner["token"]))
    assert r2.status_code == 200
    assert inv["id"] in [i["id"] for i in r2.json()]

    # registriruem priglashennogo i smotrim "moi priglasheniya"
    invited = _reg(client, "feat_invited@bank.ru", "Invited")
    r3 = client.get("/api/invitations/my", headers=_auth(invited["token"]))
    assert r3.status_code == 200
    assert inv["id"] in [i["id"] for i in r3.json()]

    # prinimaem
    r4 = client.post("/api/invitations/accept", json={"token": inv["token"]}, headers=_auth(invited["token"]))
    assert r4.status_code == 200, r4.text
    assert r4.json()["role"] == "EMPLOYEE"
    assert client.get(f"/api/orgs/{org['id']}", headers=_auth(invited["token"])).status_code == 200

    # povtornoe prinyatie
    r5 = client.post("/api/invitations/accept", json={"token": inv["token"]}, headers=_auth(invited["token"]))
    assert r5.status_code == 409

    # priglashenie na drugoy email
    r6 = client.post(
        f"/api/orgs/{org['id']}/invitations",
        json={"email": "feat_invited2@bank.ru", "role": "VIEWER"},
        headers=_auth(owner["token"]),
    )
    inv2 = r6.json()
    other = _reg(client, "feat_other@bank.ru", "Other")
    r7 = client.post("/api/invitations/accept", json={"token": inv2["token"]}, headers=_auth(other["token"]))
    assert r7.status_code == 403

    # otmena priglasheniya
    r8 = client.post(
        f"/api/orgs/{org['id']}/invitations",
        json={"email": "feat_revoke@bank.ru", "role": "VIEWER"},
        headers=_auth(owner["token"]),
    )
    inv3 = r8.json()
    assert client.delete(
        f"/api/orgs/{org['id']}/invitations/{inv3['id']}", headers=_auth(owner["token"])
    ).status_code == 200
    rev = _reg(client, "feat_revoke@bank.ru", "Revoked")
    r9 = client.post("/api/invitations/accept", json={"token": inv3["token"]}, headers=_auth(rev["token"]))
    assert r9.status_code == 404


def test_uvedomleniya(client, owner, manager, viewer, org):
    # owner stavit zadachu manageru -> uvedomlenie
    r = client.post(
        "/api/tasks",
        params={"org_id": org["id"]},
        json={"title": "Задача с уведомлением", "assignee_id": manager["user"]["id"]},
        headers=_auth(owner["token"]),
    )
    assert r.status_code == 201

    r2 = client.get("/api/notifications", params={"unread_only": True}, headers=_auth(manager["token"]))
    assert r2.status_code == 200
    notifs = r2.json()
    assert any(n["kind"] == "task_assigned" and not n["is_read"] for n in notifs)

    nid = notifs[0]["id"]
    # chuzhoe uvedomlenie chitat nelzya
    assert client.patch(f"/api/notifications/{nid}/read", headers=_auth(viewer["token"])).status_code == 403

    # prochitat odno
    assert client.patch(f"/api/notifications/{nid}/read", headers=_auth(manager["token"])).status_code == 200
    r3 = client.get("/api/notifications", params={"unread_only": True}, headers=_auth(manager["token"]))
    assert nid not in [n["id"] for n in r3.json()]

    # prochitat vse
    assert client.post("/api/notifications/read-all", headers=_auth(manager["token"])).status_code == 200
    r4 = client.get("/api/notifications", params={"unread_only": True}, headers=_auth(manager["token"]))
    assert r4.json() == []


def test_profil_i_smena_parolya(client):
    u = _reg(client, "feat_profile@bank.ru", "OldName")

    r = client.patch("/api/auth/me", json={"display_name": "NewName"}, headers=_auth(u["token"]))
    assert r.status_code == 200
    assert r.json()["display_name"] == "NewName"

    # nevernyj staryj parol
    r2 = client.post(
        "/api/auth/change-password",
        json={"old_password": "wrong", "new_password": "newsecret1"},
        headers=_auth(u["token"]),
    )
    assert r2.status_code == 401

    # uspeshnaya smena
    r3 = client.post(
        "/api/auth/change-password",
        json={"old_password": "secret123", "new_password": "newsecret1"},
        headers=_auth(u["token"]),
    )
    assert r3.status_code == 200

    # vhod novym parolom rabotaet, starym — net
    assert (
        client.post(
            "/api/auth/login", json={"email": "feat_profile@bank.ru", "password": "newsecret1"}
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/auth/login", json={"email": "feat_profile@bank.ru", "password": "secret123"}
        ).status_code
        == 401
    )
