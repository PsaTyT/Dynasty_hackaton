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
