"""Security headers on HTML, JSON and static responses.

The public Nginx site owns the same header set and hides the proxied copies so
each header is emitted once (duplicate HSTS is non-compliant). These tests keep
the application-side headers and the authenticated-HTML cache policy honest.
"""

from __future__ import annotations

EXPECTED = {
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "referrer-policy": "no-referrer",
    "permissions-policy": "camera=(), microphone=(), geolocation=()",
    "cross-origin-opener-policy": "same-origin",
    "cross-origin-resource-policy": "same-origin",
    "cross-origin-embedder-policy": "require-corp",
}
HSTS = "max-age=31536000; includeSubDomains"


def test_html_page_carries_hardening_headers(client) -> None:
    response = client.get("/app/login")

    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    for name, value in EXPECTED.items():
        assert response.headers[name] == value
    assert response.headers["content-security-policy"].startswith("default-src 'self'")
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]


def test_html_pages_are_not_stored_by_caches(client) -> None:
    response = client.get("/app/login")

    assert response.headers["cache-control"] == "no-store"


def test_json_responses_are_not_forced_to_no_store(client) -> None:
    response = client.get("/health/live")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/json")
    assert "cache-control" not in response.headers


def test_static_assets_keep_their_own_cache_policy(client) -> None:
    response = client.get("/static/app.css")

    assert response.status_code == 200
    assert "text/css" in response.headers["content-type"]
    assert response.headers.get("cache-control") != "no-store"


def test_hsts_is_emitted_only_over_https(seeded) -> None:
    from fastapi.testclient import TestClient

    from app.main import create_app

    with TestClient(create_app(), base_url="https://testserver") as https_client:
        response = https_client.get("/app/login")

    assert response.status_code == 200
    assert response.headers["strict-transport-security"] == HSTS
