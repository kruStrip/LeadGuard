"""Liveness, readiness and metrics exposure."""

from __future__ import annotations


def test_health_live_is_public(client) -> None:
    response = client.get("/health/live")
    assert response.status_code == 200
    assert response.json() == {"ok": True, "status": "live"}


def test_health_ready_reports_database(client) -> None:
    response = client.get("/health/ready")
    assert response.status_code == 200
    payload = response.json()
    assert payload["ok"] is True
    assert payload["status"] == "ready"
    assert payload["database"]["ok"] is True
    assert payload["database"]["server_version"]


def test_health_ready_is_503_when_database_ping_fails(client, monkeypatch) -> None:
    monkeypatch.setattr(
        "app.main.ping",
        lambda: {"ok": False, "error": "OperationalError"},
    )
    response = client.get("/health/ready")
    assert response.status_code == 503
    payload = response.json()
    assert payload["ok"] is False
    assert payload["status"] == "not_ready"
    assert payload["database"]["error"] == "OperationalError"


def test_metrics_requires_token_outside_loopback(client) -> None:
    denied = client.get("/metrics")
    assert denied.status_code == 403

    supplied = client.get("/metrics", headers={"x-metrics-token": "test-metrics-token"})
    assert supplied.status_code == 200
    assert "leadguard_" in supplied.text or "python_" in supplied.text

    query = client.get("/metrics", params={"token": "test-metrics-token"})
    assert query.status_code == 200

    bearer = client.get("/metrics", headers={"authorization": "Bearer test-metrics-token"})
    assert bearer.status_code == 200

    wrong = client.get("/metrics", headers={"x-metrics-token": "wrong"})
    assert wrong.status_code == 403


def test_metrics_collect_shared_database_state(client, db) -> None:
    from datetime import timedelta

    from app.core.clock import get_clock
    from app.db.models import Check
    from app.modules.monitoring.service import record_worker_heartbeat

    record_worker_heartbeat(db, "reconcile")
    now = get_clock().now()
    db.add_all(
        [
            Check(
                check_type="integration_connection",
                checked_at=now - timedelta(hours=1),
                status="OK",
                details={},
            ),
            Check(check_type="api", checked_at=now - timedelta(seconds=30), status="OK", details={}),
        ]
    )
    db.commit()

    response = client.get("/metrics", headers={"x-metrics-token": "test-metrics-token"})
    assert response.status_code == 200
    assert "leadguard_db_up 1.0" in response.text
    assert 'leadguard_worker_heartbeat_age_seconds{component="reconcile"}' in response.text
    assert "leadguard_queue_pending" in response.text
    assert "leadguard_open_incidents" in response.text
    assert 'check_type="api"' in response.text
    assert 'check_type="integration_connection"' not in response.text


def test_security_headers_present(client) -> None:
    response = client.get("/health/live")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert response.headers["x-request-id"]
