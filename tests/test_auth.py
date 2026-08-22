from app import models
from tests.conftest import DEFAULT_PASSWORD, make_user, login_headers


def test_register_creates_account_and_returns_tokens(client):
    resp = client.post("/auth/register", json={
        "name": "Jane Doe", "email": "jane@example.com",
        "password": "SecurePass123", "role": "customer",
    })
    assert resp.status_code == 201
    body = resp.json()
    assert "access_token" in body and "refresh_token" in body
    assert body["user"]["email"] == "jane@example.com"


def test_register_rejects_short_password(client):
    resp = client.post("/auth/register", json={
        "name": "Jane Doe", "email": "jane2@example.com", "password": "short", "role": "customer",
    })
    assert resp.status_code == 422


def test_register_rejects_admin_role_self_service(client):
    resp = client.post("/auth/register", json={
        "name": "Sneaky", "email": "sneaky@example.com", "password": "SecurePass123", "role": "admin",
    })
    assert resp.status_code == 422


def test_duplicate_email_registration_fails_generically(client):
    client.post("/auth/register", json={
        "name": "First", "email": "dupe@example.com", "password": "SecurePass123", "role": "customer",
    })
    resp = client.post("/auth/register", json={
        "name": "Second", "email": "dupe@example.com", "password": "SecurePass123", "role": "customer",
    })
    assert resp.status_code == 400
    assert "already" not in resp.json()["detail"].lower()


def test_login_success(client, db_session):
    make_user(db_session, models.UserRole.customer, "login@example.com")
    resp = client.post("/auth/login", json={"email": "login@example.com", "password": DEFAULT_PASSWORD})
    assert resp.status_code == 200
    assert "access_token" in resp.json()


def test_login_wrong_password(client, db_session):
    make_user(db_session, models.UserRole.customer, "wrongpw@example.com")
    resp = client.post("/auth/login", json={"email": "wrongpw@example.com", "password": "WrongPassword1"})
    assert resp.status_code == 401


def test_login_nonexistent_account_same_error_as_wrong_password(client):
    resp = client.post("/auth/login", json={"email": "doesnotexist@example.com", "password": "whatever123"})
    assert resp.status_code == 401
    assert resp.json()["detail"] == "Incorrect email or password"


def test_account_locks_after_repeated_failed_logins(client, db_session):
    make_user(db_session, models.UserRole.customer, "lockout@example.com")
    for _ in range(5):
        client.post("/auth/login", json={"email": "lockout@example.com", "password": "WrongPassword1"})
    resp = client.post("/auth/login", json={"email": "lockout@example.com", "password": DEFAULT_PASSWORD})
    assert resp.status_code == 423


def test_inactive_account_cannot_login(client, db_session):
    user = make_user(db_session, models.UserRole.customer, "inactive@example.com")
    user.is_active = False
    db_session.commit()
    resp = client.post("/auth/login", json={"email": "inactive@example.com", "password": DEFAULT_PASSWORD})
    assert resp.status_code == 403


def test_get_me_requires_valid_token(client):
    resp = client.get("/auth/me")
    assert resp.status_code == 401


def test_get_me_rejects_tampered_token(client, db_session):
    make_user(db_session, models.UserRole.customer, "tamper@example.com")
    headers = login_headers(client, "tamper@example.com")
    tampered = headers["Authorization"][:-3] + "xyz"
    resp = client.get("/auth/me", headers={"Authorization": tampered})
    assert resp.status_code == 401


def test_get_me_returns_current_user(client, db_session):
    make_user(db_session, models.UserRole.customer, "me@example.com")
    headers = login_headers(client, "me@example.com")
    resp = client.get("/auth/me", headers=headers)
    assert resp.status_code == 200
    assert resp.json()["email"] == "me@example.com"


def test_refresh_token_rotates_and_old_one_becomes_invalid(client):
    reg = client.post("/auth/register", json={
        "name": "Refresh User", "email": "refresh@example.com", "password": "SecurePass123", "role": "customer",
    })
    old_refresh = reg.json()["refresh_token"]

    resp1 = client.post("/auth/refresh", json={"refresh_token": old_refresh})
    assert resp1.status_code == 200
    new_refresh = resp1.json()["refresh_token"]
    assert new_refresh != old_refresh

    resp2 = client.post("/auth/refresh", json={"refresh_token": old_refresh})
    assert resp2.status_code == 401


def test_logout_revokes_refresh_token(client):
    reg = client.post("/auth/register", json={
        "name": "Logout User", "email": "logout@example.com", "password": "SecurePass123", "role": "customer",
    })
    refresh = reg.json()["refresh_token"]
    logout_resp = client.post("/auth/logout", json={"refresh_token": refresh})
    assert logout_resp.status_code == 204
    reuse_resp = client.post("/auth/refresh", json={"refresh_token": refresh})
    assert reuse_resp.status_code == 401


def test_password_hash_is_never_returned(client, db_session):
    make_user(db_session, models.UserRole.customer, "hashcheck@example.com")
    headers = login_headers(client, "hashcheck@example.com")
    resp = client.get("/auth/me", headers=headers)
    assert "hashed_password" not in resp.text
    assert "password" not in resp.json()
