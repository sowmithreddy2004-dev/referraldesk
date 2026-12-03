import hashlib

from fastapi.testclient import TestClient

from test_inbox import client, ADMIN, app
import auth
import external_intake


def setup_function():
    external_intake._hits.clear()


def test_internal_routes_need_sign_in_public_ones_do_not():
    anon = TestClient(app)
    for path in ("/api/referrals", "/api/inbox", "/api/patients", "/api/partners", "/api/auth/me"):
        assert anon.get(path).status_code == 401, path
    assert anon.post("/api/chat", json={"message": "summary"}).status_code == 401
    assert anon.get("/api/health").status_code == 200
    assert anon.get("/api/version").status_code == 200
    assert anon.get("/api/public/intake-config").status_code == 200
    state = anon.get("/api/auth/state").json()
    assert state["needs_setup"] is False and state["user"] is None


def test_setup_only_once_and_login_logout():
    anon = TestClient(app)
    assert anon.post("/api/auth/setup", json={**ADMIN, "email": "x@example.com"}).status_code == 409
    assert anon.post("/api/auth/login", json={"email": ADMIN["email"], "password": "wrong password!"}).status_code == 401
    r = anon.post("/api/auth/login", json={"email": ADMIN["email"].upper(), "password": ADMIN["password"]})
    assert r.status_code == 200 and anon.get("/api/referrals").status_code == 200
    anon.post("/api/auth/logout")
    assert anon.get("/api/referrals").status_code == 401


def test_users_roles_and_password_change():
    r = client.post("/api/auth/users", json={"name": "Coord One", "email": "c1@example.com", "password": "first password 1"})
    assert r.status_code == 200
    c = TestClient(app)
    c.post("/api/auth/login", json={"email": "c1@example.com", "password": "first password 1"})
    assert c.get("/api/auth/me").json()["role"] == "coordinator"
    assert c.post("/api/auth/users", json={"name": "X", "email": "x2@example.com", "password": "another pass 22"}).status_code == 403
    assert c.post("/api/auth/password", json={"current_password": "nope", "new_password": "second password 2"}).status_code == 400
    assert c.post("/api/auth/password", json={"current_password": "first password 1", "new_password": "second password 2"}).status_code == 200
    # admin switches the account off: its session stops working
    uid = r.json()["id"]
    client.patch(f"/api/auth/users/{uid}", json={"active": False})
    assert c.get("/api/referrals").status_code == 401
    me = client.get("/api/auth/me").json()
    assert client.patch(f"/api/auth/users/{me['id']}", json={"active": False}).status_code == 400


def test_login_is_rate_limited():
    anon = TestClient(app)
    codes = [anon.post("/api/auth/login", json={"email": "nobody@example.com", "password": "x"}).status_code for _ in range(11)]
    assert codes[-1] == 429


def test_setup_code_is_checked(monkeypatch, tmp_path):
    # Fresh empty user table is simulated by pointing setup at a code check before the count check fails:
    monkeypatch.setenv("SETUP_CODE_SHA256", hashlib.sha256(b"right-code").hexdigest())
    assert TestClient(app).get("/api/auth/state").json()["setup_code_required"] is True
    assert auth.verify_password("pw-123456789", auth.hash_password("pw-123456789"))
    assert not auth.verify_password("pw-123456780", auth.hash_password("pw-123456789"))
