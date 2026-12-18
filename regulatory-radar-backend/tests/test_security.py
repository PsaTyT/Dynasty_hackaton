# tests/test_security.py — zashchita ot perebora i parolnaya politika
import os
import tempfile
from pathlib import Path

if "RADAR_DB" not in os.environ:
    _tmp = tempfile.mkdtemp(prefix="radar_security_")
    os.environ["RADAR_DB"] = str(Path(_tmp) / "test.db")
    os.environ["RADAR_UPLOADS"] = str(Path(_tmp) / "uploads")
    os.environ["RADAR_MAX_MB"] = "1"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def _reg(client, email, password="secret123"):
    return client.post(
        "/api/auth/register",
        json={"email": email, "password": password, "display_name": "Sec"},
    )


def test_parolnaya_politika(client):
    assert _reg(client, "sec_weak1@bank.ru", "short1").status_code == 422
    assert _reg(client, "sec_weak2@bank.ru", "abcdefgh").status_code == 422
    assert _reg(client, "sec_ok@bank.ru", "abcdefg1").status_code == 201


def test_parolnaya_politika_pri_smene(client):
    r = _reg(client, "sec_change@bank.ru")
    assert r.status_code == 201
    h = {"Authorization": f"Bearer {r.json()['token']}"}

    r2 = client.post(
        "/api/auth/change-password",
        json={"old_password": "secret123", "new_password": "short1"},
        headers=h,
    )
    assert r2.status_code == 422

    r3 = client.post(
        "/api/auth/change-password",
        json={"old_password": "secret123", "new_password": "newsecret1"},
        headers=h,
    )
    assert r3.status_code == 200


def test_blokirovka_posle_5_neudach(client):
    email = "sec_lock@bank.ru"
    assert _reg(client, email).status_code == 201
    for _ in range(5):
        assert (
            client.post("/api/auth/login", json={"email": email, "password": "wrongpass1"}).status_code
            == 401
        )
    # teper dazhe vernyj parol blokiruetsya
    assert (
        client.post("/api/auth/login", json={"email": email, "password": "secret123"}).status_code
        == 429
    )


def test_schetchik_sbrasyvaetsya_posle_uspeha(client):
    email = "sec_clear@bank.ru"
    assert _reg(client, email).status_code == 201
    for _ in range(4):
        assert (
            client.post("/api/auth/login", json={"email": email, "password": "wrongpass1"}).status_code
            == 401
        )
    assert (
        client.post("/api/auth/login", json={"email": email, "password": "secret123"}).status_code
        == 200
    )
    # schetchik sbroshen — odna oshibka snova dopuskaetsya
    assert (
        client.post("/api/auth/login", json={"email": email, "password": "wrongpass1"}).status_code
        == 401
    )
    assert (
        client.post("/api/auth/login", json={"email": email, "password": "secret123"}).status_code
        == 200
    )


def test_limit_forgot_password(client):
    email = "sec_forgot@bank.ru"
    assert _reg(client, email).status_code == 201
    for _ in range(5):
        assert client.post("/api/auth/forgot-password", json={"email": email}).status_code == 200
    assert client.post("/api/auth/forgot-password", json={"email": email}).status_code == 429


def test_security_headers(client):
    r = client.get("/health")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["referrer-policy"] == "no-referrer"

    r2 = client.get("/health")
    assert "no-store" not in r2.headers.get("cache-control", "")

    r3 = client.get("/api/documents")
    assert r3.headers.get("cache-control") == "no-store"


def test_cors(client):
    r = client.get("/health", headers={"Origin": "http://localhost:5173"})
    assert r.headers.get("access-control-allow-origin") in ("*", "http://localhost:5173")


def test_health_db(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["db"] == "ok"
    assert r.json()["status"] == "alive"


def test_cleanup_expired():
    from app import db

    db.create_session("expired_hash_for_test", "no-user", "2000-01-01T00:00:00+00:00")
    db.cleanup_expired()
    assert db.get_session("expired_hash_for_test") is None


def test_sessii_upravlenie(client):
    email = "sec_sessions@bank.ru"
    r = _reg(client, email)
    assert r.status_code == 201
    h1 = {"Authorization": f"Bearer {r.json()['token']}"}

    r2 = client.post("/api/auth/login", json={"email": email, "password": "secret123"})
    assert r2.status_code == 200
    h2 = {"Authorization": f"Bearer {r2.json()['token']}"}

    s = client.get("/api/auth/sessions", headers=h1)
    assert s.status_code == 200
    assert len(s.json()) >= 2
    assert sum(1 for x in s.json() if x["is_current"]) == 1

    # ottzyvaem vse, krome tekuschej (h2)
    assert client.post("/api/auth/sessions/revoke-others", headers=h2).status_code == 200
    assert client.get("/api/auth/me", headers=h1).status_code == 401
    assert client.get("/api/auth/me", headers=h2).status_code == 200

    # logout-all
    assert client.post("/api/auth/logout-all", headers=h2).status_code == 200
    assert client.get("/api/auth/me", headers=h2).status_code == 401


def test_smena_parolya_otzyvaet_drugie_sessii(client):
    email = "sec_chpw_sess@bank.ru"
    r = _reg(client, email)
    h1 = {"Authorization": f"Bearer {r.json()['token']}"}
    r2 = client.post("/api/auth/login", json={"email": email, "password": "secret123"})
    h2 = {"Authorization": f"Bearer {r2.json()['token']}"}

    r3 = client.post(
        "/api/auth/change-password",
        json={"old_password": "secret123", "new_password": "newsecret1"},
        headers=h2,
    )
    assert r3.status_code == 200
    # tekuschaya sessiya zhiva, drugaya otzyvaetsya
    assert client.get("/api/auth/me", headers=h2).status_code == 200
    assert client.get("/api/auth/me", headers=h1).status_code == 401
