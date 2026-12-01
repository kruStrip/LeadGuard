"""Cookie sessions, CSRF synchronizer tokens and login throttling."""

from __future__ import annotations

import hashlib
import re

import sqlalchemy as sa
from tests.helpers import auth_headers

from app.core.config import get_settings
from app.db.models import LoginAttempt, SessionToken

CSRF_RE = re.compile(r'name="csrf_token" value="([^"]+)"')


def test_login_sets_hardened_session_cookie(client, seeded) -> None:
    response = client.post(
        "/api/v1/auth/login", json={"login": "owner", "password": seeded.password}
    )
    assert response.status_code == 200
    cookies = response.headers.get_list("set-cookie")
    session_cookie = next(c for c in cookies if c.startswith("lg_session="))
    assert "httponly" in session_cookie.lower()
    assert "samesite=lax" in session_cookie.lower()
    assert "Path=/" in session_cookie

    me = client.get("/api/v1/auth/me")
    assert me.status_code == 200
    body = me.json()
    assert body["authenticated"] is True
    assert body["user"]["role"] == "owner"
    assert "leads.read" in body["user"]["permissions"]


def test_session_tokens_are_hashed_and_raw_is_not_stored(client, seeded, db) -> None:
    client.post("/api/v1/auth/login", json={"login": "owner", "password": seeded.password})
    raw = client.cookies.get("lg_session")
    assert raw
    stored = list(db.scalars(sa.select(SessionToken.token_hash)))
    assert raw not in stored
    expected = hashlib.sha256(raw.encode()).hexdigest()
    assert raw != expected
    assert all(len(value) == 64 for value in stored)


def test_json_mutation_requires_csrf(client, login) -> None:
    user = login("owner")
    no_csrf = client.post("/api/v1/auth/logout")
    assert no_csrf.status_code == 403
    wrong = client.post("/api/v1/auth/logout", headers={"x-csrf-token": "wrong"})
    assert wrong.status_code == 403
    ok = client.post("/api/v1/auth/logout", headers=auth_headers(user))
    assert ok.status_code == 200
    assert client.get("/api/v1/auth/me").json()["authenticated"] is False


def test_wrong_password_is_rejected_and_recorded(client, seeded, db) -> None:
    response = client.post(
        "/api/v1/auth/login", json={"login": "owner", "password": "definitely-wrong"}
    )
    assert response.status_code == 401
    attempts = list(db.scalars(sa.select(LoginAttempt)))
    assert len(attempts) == 1
    assert attempts[0].succeeded is False


def test_login_is_throttled_after_repeated_failures(client, seeded) -> None:
    for _ in range(get_settings().login_max_attempts):
        response = client.post(
            "/api/v1/auth/login", json={"login": "owner", "password": "wrong-password"}
        )
        assert response.status_code == 401
    blocked = client.post(
        "/api/v1/auth/login", json={"login": "owner", "password": seeded.password}
    )
    assert blocked.status_code == 429


def test_web_login_form_requires_double_submit_csrf(client, seeded) -> None:
    page = client.get("/app/login")
    assert page.status_code == 200
    token = CSRF_RE.search(page.text)
    assert token

    missing = client.post(
        "/app/login", data={"login": "owner", "password": seeded.password}, follow_redirects=False
    )
    assert missing.status_code == 400

    refreshed = CSRF_RE.search(client.get("/app/login").text)
    assert refreshed
    ok = client.post(
        "/app/login",
        data={"login": "owner", "password": seeded.password, "csrf_token": refreshed.group(1)},
        follow_redirects=False,
    )
    assert ok.status_code == 303
    assert ok.headers["location"] == "/app"


def test_web_csrf_cookie_is_httponly_and_scoped(client) -> None:
    response = client.get("/app/login")
    cookie = next(c for c in response.headers.get_list("set-cookie") if c.startswith("lg_login_csrf="))
    assert "HttpOnly" in cookie
    assert "Path=/app" in cookie
