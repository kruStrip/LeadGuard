"""End-to-end delivery slice against the live CRM emulator.

Signed ingest -> durable outbox -> publisher -> worker -> CRM create ->
verification -> DELIVERED.  This is the acceptance scenario #1.
"""

from __future__ import annotations

import uuid

import sqlalchemy as sa
from tests.helpers import lead_document, post_lead

from app.db.models import DeliveryAttempt, Event, Lead, Outbox
from app.modules.delivery.service import process_due


def _ingest(client, seeded) -> uuid.UUID:
    response = post_lead(client, seeded.source.id, lead_document())
    assert response.status_code == 201, response.text
    return uuid.UUID(response.json()["lead_id"])


def test_normal_request_is_delivered_after_verification(client, seeded, db, emulator) -> None:
    emulator.reset()
    lead_id = _ingest(client, seeded)

    report = process_due(10)
    assert report.published == 1
    assert report.processed == 1
    assert report.delivered == 1

    db.rollback()
    lead = db.get(Lead, lead_id)
    assert lead.status == "DELIVERED"
    assert lead.crm_id
    assert lead.delivered_at is not None
    assert lead.last_verified_at is not None
    assert lead.verification_status == "confirmed"
    assert lead.failure_code is None
    assert lead.attempt_count == 1

    outbox = db.scalar(sa.select(Outbox).where(Outbox.lead_id == lead_id))
    assert outbox.status == "DONE"
    assert outbox.attempts == 1

    attempts = list(
        db.scalars(sa.select(DeliveryAttempt).where(DeliveryAttempt.lead_id == lead_id))
    )
    assert len(attempts) == 1
    assert attempts[0].outcome == "accepted:verified"
    assert attempts[0].crm_id == lead.crm_id
    assert attempts[0].safe_response["verify_detail"] == "record and required fields verified"

    assert emulator.lead_count() == 1
    stored = next(iter(emulator.module.state.leads.values()))
    assert stored.external_id == lead.trace_id
    assert stored.fields["name"] == "Иван Тестов"

    event_types = set(
        db.scalars(sa.select(Event.event_type).where(Event.lead_id == lead_id))
    )
    assert {
        "ingest.accepted",
        "outbox.published",
        "lead.delivered",
    } <= event_types


def test_replayed_event_does_not_create_a_second_crm_lead(client, seeded, db, emulator) -> None:
    emulator.reset()
    body = lead_document()
    first = post_lead(client, seeded.source.id, body)
    second = post_lead(client, seeded.source.id, body)
    assert first.status_code == 201
    assert second.status_code == 200
    assert first.json()["lead_id"] == second.json()["lead_id"]

    process_due(10)
    assert emulator.lead_count() == 1
    db.rollback()
    assert db.scalar(sa.select(sa.func.count(Lead.id))) == 1


def test_idempotent_create_by_external_id(client, seeded, db, emulator) -> None:
    """Even if a worker calls create twice, the emulator keeps one record."""
    emulator.reset()
    lead_id = _ingest(client, seeded)
    db.rollback()
    trace_id = db.get(Lead, lead_id).trace_id

    from app.adapters.crm.emulator import EmulatorCRMAdapter

    adapter = EmulatorCRMAdapter(
        base_url=seeded.integration.config["base_url"], mapping=seeded.integration.mapping
    )
    try:
        first = adapter.create_lead({"name": "Иван Тестов", "phone": "+7 900 000-00-00"}, trace_id)
        second = adapter.create_lead({"name": "Иван Тестов", "phone": "+7 900 000-00-00"}, trace_id)
    finally:
        adapter.close()
    assert first.kind == "created"
    assert second.kind == "created"
    assert first.crm_id == second.crm_id
    assert emulator.lead_count() == 1
