"""Atomic ingest: one lead + one outbox row, replay-safe and conflict-safe."""

from __future__ import annotations

import threading

import sqlalchemy as sa
from tests.helpers import lead_document, post_lead, signed_headers

from app.db.models import Event, Lead, Outbox, SourceEvent


def test_accepted_event_is_atomic(client, seeded, db) -> None:
    body = lead_document("event-atomic")
    response = post_lead(client, seeded.source.id, body)
    assert response.status_code == 201, response.text
    payload = response.json()
    assert payload["outcome"] == "accepted"

    lead = db.get(Lead, payload["lead_id"])
    assert lead is not None
    assert lead.company_id == seeded.company_a.id
    assert lead.status == "RECEIVED"
    outbox = db.scalar(sa.select(Outbox).where(Outbox.lead_id == lead.id))
    assert outbox is not None and outbox.status == "PENDING"
    journal = db.scalar(sa.select(SourceEvent).where(SourceEvent.lead_id == lead.id))
    assert journal is not None


def test_replay_returns_the_same_lead(client, seeded, db) -> None:
    body = lead_document("event-replay")
    first = post_lead(client, seeded.source.id, body)
    second = post_lead(client, seeded.source.id, body)
    assert first.status_code == 201
    assert second.status_code == 200
    assert second.json()["outcome"] == "duplicate"
    assert second.json()["lead_id"] == first.json()["lead_id"]
    assert db.scalar(sa.select(sa.func.count(Lead.id))) == 1
    assert db.scalar(sa.select(sa.func.count(Outbox.id))) == 1
    assert db.scalar(sa.select(sa.func.count(SourceEvent.id))) == 1


def test_conflicting_payload_does_not_replace_data(client, seeded, db) -> None:
    first = lead_document("event-conflict", name="Первая версия")
    second = lead_document("event-conflict", name="Подменённая версия")
    accepted = post_lead(client, seeded.source.id, first)
    conflict = post_lead(client, seeded.source.id, second)
    assert accepted.status_code == 201
    assert conflict.status_code == 409
    assert conflict.json()["outcome"] == "conflict"
    lead = db.get(Lead, conflict.json()["lead_id"])
    assert lead.payload["name"] == "Первая версия"
    assert db.scalar(sa.select(sa.func.count(Lead.id))) == 1
    assert db.scalar(
        sa.select(sa.func.count(Event.id)).where(Event.event_type == "ingest.conflict")
    ) == 1


def test_bad_signature_is_rejected_and_audited(client, seeded, db) -> None:
    body = lead_document("event-bad-signature")
    response = post_lead(client, seeded.source.id, body, signature="0" * 64)
    assert response.status_code == 401
    assert db.scalar(sa.select(sa.func.count(Lead.id))) == 0
    rejected = db.scalar(sa.select(Event).where(Event.event_type == "ingest.rejected"))
    assert rejected is not None
    assert rejected.safe_details["reason"] == "signature_mismatch"


def test_stale_timestamp_is_rejected(client, seeded, db) -> None:
    import time

    body = lead_document("event-stale")
    response = post_lead(client, seeded.source.id, body, timestamp=int(time.time()) - 3600)
    assert response.status_code == 401
    assert db.scalar(sa.select(sa.func.count(Lead.id))) == 0


def test_invalid_payload_is_rejected(client, seeded) -> None:
    import json

    body = json.dumps(
        {
            "source_event_id": "event-invalid",
            "occurred_at": "2026-01-01T00:00:00+00:00",
            "payload": {"unrelated": "value"},
        }
    ).encode()
    response = post_lead(client, seeded.source.id, body)
    assert response.status_code == 422


def test_payload_is_bounded(client, seeded) -> None:
    import json

    body = json.dumps(
        {
            "source_event_id": "event-too-large",
            "occurred_at": "2026-01-01T00:00:00+00:00",
            "payload": {"name": "x" * 6000},
        }
    ).encode()
    response = post_lead(client, seeded.source.id, body)
    assert response.status_code == 422


def test_concurrent_duplicates_create_one_lead(client, seeded, db) -> None:
    from fastapi.testclient import TestClient

    body = lead_document("event-concurrent")
    results: list[int] = []
    lock = threading.Lock()

    def send() -> None:
        with TestClient(client.app) as thread_client:
            response = thread_client.post(
                f"/api/v1/ingest/{seeded.source.id}",
                content=body,
                headers=signed_headers(body),
            )
            with lock:
                results.append(response.status_code)

    threads = [threading.Thread(target=send) for _ in range(3)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20)

    assert len(results) == 3
    assert all(status in (200, 201) for status in results), results
    assert results.count(201) == 1
    db.rollback()
    assert db.scalar(sa.select(sa.func.count(Lead.id))) == 1
    assert db.scalar(sa.select(sa.func.count(Outbox.id))) == 1
