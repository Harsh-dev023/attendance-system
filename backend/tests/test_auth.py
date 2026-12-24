from app.config import Settings

from .conftest import login


def test_login_required_and_wrong_password(client):
    assert client.get("/api/persons").status_code == 401
    assert client.post("/api/auth/login", json={"username": "admin", "password": "x"}).status_code == 401


def test_login_rate_limited_after_five_failures(client):
    for _ in range(5):
        assert client.post("/api/auth/login", json={"username": "admin", "password": "x"}).status_code == 401
    r = client.post("/api/auth/login", json={"username": "admin", "password": "secret-password"})
    assert r.status_code == 429


def test_refresh_cookie_flow_and_logout(client):
    r = client.post("/api/auth/login", json={"username": "admin", "password": "secret-password"})
    assert "att_refresh" in r.cookies and "httponly" in r.headers["set-cookie"].lower()
    r2 = client.post("/api/auth/refresh")
    assert r2.status_code == 200 and r2.json()["user"]["role"] == "admin"
    client.post("/api/auth/logout")
    client.cookies.clear()
    assert client.post("/api/auth/refresh").status_code == 401


def test_password_change_invalidates_old_tokens(admin):
    old = admin.headers["Authorization"]
    assert admin.post("/api/auth/password", json={"current_password": "secret-password",
                                                  "new_password": "new-password-1"}).status_code == 204
    admin.headers["Authorization"] = old
    assert admin.get("/api/auth/me").status_code == 401
    login(admin, password="new-password-1")
    assert admin.get("/api/auth/me").status_code == 200


def test_tampered_token_rejected(admin):
    tok = admin.headers["Authorization"]
    admin.headers["Authorization"] = tok[:-3] + ("aaa" if not tok.endswith("aaa") else "bbb")
    assert admin.get("/api/auth/me").status_code == 401


def test_roles(admin):
    for role in ("viewer", "kiosk", "teacher"):
        assert admin.post("/api/users", json={"username": role, "password": "password-123", "role": role}
                          ).status_code == 201
    login(admin, "viewer", "password-123")
    assert admin.get("/api/attendance/day").status_code == 200
    assert admin.post("/api/persons", json={"name": "X", "employee_code": "X"}).status_code == 403
    assert admin.get("/api/audit").status_code == 403
    login(admin, "kiosk", "password-123")
    assert admin.get("/api/attendance/day").status_code == 403
    assert admin.get("/api/persons").status_code == 403


def test_user_management_rules(admin):
    assert admin.post("/api/users", json={"username": "a", "password": "short", "role": "viewer"}).status_code == 422
    assert admin.post("/api/users", json={"username": "admin", "password": "password-123", "role": "viewer"}
                      ).status_code == 409
    me = admin.get("/api/auth/me").json()
    assert admin.patch(f"/api/users/{me['id']}", json={"role": "viewer"}).status_code == 409  # last admin
    assert admin.delete(f"/api/users/{me['id']}").status_code == 409


def test_production_refuses_default_secrets():
    s = Settings(environment="production")
    assert s.insecure_defaults()
    good = Settings(environment="production", secret_key="x" * 40, admin_password="long-password",
                    worker_api_key="")
    assert good.insecure_defaults() == []


def test_security_headers(client):
    r = client.get("/api/health")
    assert r.headers["x-content-type-options"] == "nosniff" and r.headers["cache-control"] == "no-store"
