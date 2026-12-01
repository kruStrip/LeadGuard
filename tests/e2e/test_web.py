"""End-to-end checks for the server-rendered web interface.

The browser flows exercised here are the ones a human operator relies on:
CSRF-protected login, session redirects, every navigation page, a lead detail
view, a CSRF-protected mutation and logout.  The suite uses the real PostgreSQL
database and the application factory, not a stubbed router.
"""

from __future__ import annotations

import re

import pytest
from tests.helpers import lead_document, post_lead

CSRF_INPUT = re.compile(r'name="csrf_token" value="([^"]+)"')

PAGES = [
    "/app",
    "/app/leads",
    "/app/sources",
    "/app/integrations",
    "/app/incidents",
    "/app/monitoring",
    "/app/analytics",
    "/app/documents",
    "/app/agents",
    "/app/org",
    "/app/demo",
    "/app/notifications",
]


def _csrf(html: str) -> str:
    match = CSRF_INPUT.search(html)
    assert match, "csrf token not found in page"
    return match.group(1)


def web_login(client, *, login: str = "owner", password: str) -> str:
    page = client.get("/app/login")
    assert page.status_code == 200
    token = _csrf(page.text)
    response = client.post(
        "/app/login",
        data={"login": login, "password": password, "csrf_token": token},
        follow_redirects=False,
    )
    assert response.status_code == 303, response.text
    assert response.headers["location"] == "/app"
    return _csrf(client.get("/app").text)


def test_unauthenticated_page_redirects_to_login(client):
    response = client.get("/app", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/app/login"


def test_login_page_sets_form_cookie_and_csp(client):
    response = client.get("/app/login")
    assert response.status_code == 200
    assert "lg_login_csrf" in response.cookies
    assert response.headers["content-security-policy"].startswith("default-src 'self'")
    assert response.headers["x-frame-options"] == "DENY"


def test_login_rejects_wrong_csrf(client, seeded):
    page = client.get("/app/login")
    assert page.status_code == 200
    response = client.post(
        "/app/login",
        data={"login": "owner", "password": seeded.password, "csrf_token": "wrong-token"},
    )
    assert response.status_code == 400
    assert "lg_session" not in response.cookies


@pytest.mark.parametrize("path", PAGES)
def test_authenticated_pages_render(client, seeded, path):
    web_login(client, password=seeded.password)
    response = client.get(path)
    assert response.status_code == 200, f"{path}: {response.text[:300]}"
    assert "text/html" in response.headers["content-type"]
    assert "LeadGuard" in response.text


def test_audit_page_is_available_to_security_role(client, seeded):
    web_login(client, login="security", password=seeded.password)
    response = client.get("/app/audit")
    assert response.status_code == 200
    assert "Аудит" in response.text


def test_admin_page_is_denied_for_regular_owner(client, seeded):
    web_login(client, password=seeded.password)
    response = client.get("/app/admin")
    assert response.status_code == 403


def test_lead_detail_renders_ingested_lead(client, seeded, db):
    web_login(client, password=seeded.password)
    ingested = post_lead(client, seeded.source.id, lead_document(name="Веб Тестов"))
    assert ingested.status_code == 201, ingested.text
    lead_id = ingested.json()["lead_id"]

    detail = client.get(f"/app/leads/{lead_id}")
    assert detail.status_code == 200
    assert "Веб Тестов" in detail.text


def test_web_mutation_requires_csrf_token(client, seeded):
    web_login(client, password=seeded.password)
    response = client.post("/app/monitoring/run", data={})
    assert response.status_code == 422


def test_web_mutation_with_csrf_redirects(client, seeded):
    token = web_login(client, password=seeded.password)
    response = client.post(
        "/app/monitoring/run", data={"csrf_token": token}, follow_redirects=False
    )
    assert response.status_code == 303
    assert response.headers["location"].startswith("/app/monitoring")


def test_logout_revokes_session(client, seeded):
    token = web_login(client, password=seeded.password)
    response = client.post(
        "/app/logout", data={"csrf_token": token}, follow_redirects=False
    )
    assert response.status_code == 303
    assert response.headers["location"] == "/app/login"

    after = client.get("/app", follow_redirects=False)
    assert after.status_code == 303
    assert after.headers["location"] == "/app/login"


def test_static_stylesheet_is_served(client):
    response = client.get("/static/app.css")
    assert response.status_code == 200
    assert "text/css" in response.headers["content-type"]
    assert "--" in response.text
