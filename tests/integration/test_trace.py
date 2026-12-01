"""End-to-end trace: correlation id, attempts, HTTP evidence and reconciliation."""

from __future__ import annotations

import uuid
from datetime import timedelta

import sqlalchemy as sa
from tests.helpers import auth_headers, lead_document, post_lead

from app.core.clock import get_clock
from app.db.models import Check, DeliveryAttempt, Event, Lead
from app.modules.delivery.service import process_due
from app.modules.reconciliation.service import reconcile


def _deliver(client, seeded, emulator) -> tuple[uuid.UUID, str]:
    emulator.reset()
    response = post_lead(client, seeded.source.id, lead_document())
    assert response.status_code == 201, response.text
    return uuid.UUID(response.json()["lead_id"]), response.json()["trace_id"]


def test_trace_links_events_attempts_and_http_evidence(client, seeded, db, login, emulator) -> None:
    lead_id, trace_id = _deliver(client, seeded, emulator)
    process_due(10)

    user = login("owner")
    response = client.get(f"/api/v1/leads/{lead_id}", headers=auth_headers(user))
    assert response.status_code == 200, response.text
    payload = response.json()

    assert payload["lead"]["trace_id"] == trace_id
    attempt = payload["attempts"][0]
    assert attempt["http_code"] == 201
    assert attempt["started_at"]
    assert attempt["ended_at"]
    assert attempt["duration_ms"] >= 0
    assert attempt["safe_response"]["create"]

    timeline = payload["timeline"]
    assert all(item["at"] for item in timeline)
    assert [item["at"] for item in timeline] == sorted(item["at"] for item in timeline)
    assert all(
        item.get("component") in {"api", "publisher", "delivery", "worker", None}
        for item in timeline
    )

    events = client.get(f"/api/v1/leads/{lead_id}/events", headers=auth_headers(user))
    assert events.status_code == 200
    assert any(item["title"] == "ingest.accepted" for item in events.json()["events"])


def test_reconciliation_check_is_visible_and_keeps_trace(client, seeded, db, login, emulator) -> None:
    lead_id, trace_id = _deliver(client, seeded, emulator)
    process_due(10)

    db.expire_all()
    lead = db.get(Lead, lead_id)
    lead.last_verified_at = get_clock().now() - timedelta(hours=25)
    db.commit()

    report = reconcile(db)
    assert report.checked == 1
    assert report.confirmed == 1

    db.expire_all()
    checks = list(db.scalars(sa.select(Check).where(Check.check_type == "reconciliation")))
    assert checks
    assert checks[-1].details["lead_id"] == str(lead_id)

    user = login("owner")
    response = client.get(f"/api/v1/leads/{lead_id}/events", headers=auth_headers(user))
    titles = [item["title"] for item in response.json()["events"]]
    assert "reconciliation.checked" in titles
    assert "verification.confirmed" in titles

    attempts = list(db.scalars(sa.select(DeliveryAttempt).where(DeliveryAttempt.lead_id == lead_id)))
    assert len(attempts) == 1, "reconciliation must not create a second delivery attempt"
    event_traces = {
        event.trace_id
        for event in db.scalars(sa.select(Event).where(Event.lead_id == lead_id))
    }
    assert event_traces == {trace_id}
