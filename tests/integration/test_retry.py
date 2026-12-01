"""Rate limits, backoff and manual retry safety."""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
import sqlalchemy as sa
from tests.helpers import lead_document, post_lead

from app.core.clock import get_clock
from app.core.errors import PreconditionFailed
from app.db.models import DeliveryAttempt, Lead, Outbox
from app.modules.delivery.service import manual_retry, process_due


def _ingest(client, seeded) -> uuid.UUID:
    response = post_lead(client, seeded.source.id, lead_document())
    assert response.status_code == 201, response.text
    return uuid.UUID(response.json()["lead_id"])


def _trace(db, lead_id: uuid.UUID) -> str:
    db.rollback()
    db.expire_all()
    return db.get(Lead, lead_id).trace_id


def test_rate_limit_schedules_retry_after_backoff(client, seeded, db, emulator) -> None:
    emulator.reset()
    lead_id = _ingest(client, seeded)
    trace = _trace(db, lead_id)
    emulator.fault("rate_429", external_id=trace)

    report = process_due(10)
    assert report.retried == 1
    db.rollback()
    lead = db.get(Lead, lead_id)
    outbox = db.scalar(sa.select(Outbox).where(Outbox.lead_id == lead_id))
    assert lead.status == "RETRY_SCHEDULED"
    assert lead.failure_code == "rate_limited"
    assert outbox.status == "PENDING"
    assert outbox.last_error == "rate_limited"
    delay = (outbox.next_attempt_at - get_clock().now()).total_seconds()
    assert delay >= 59, "Retry-After must be respected and bounded by the schedule"
    attempt = db.scalar(sa.select(DeliveryAttempt).where(DeliveryAttempt.lead_id == lead_id))
    assert attempt.http_code == 429
    assert attempt.outcome == "retry_scheduled"
    assert emulator.lead_count() == 0


def test_retry_after_due_is_delivered_once(client, seeded, db, emulator) -> None:
    emulator.reset()
    lead_id = _ingest(client, seeded)
    trace = _trace(db, lead_id)
    emulator.fault("rate_429", external_id=trace)
    process_due(10)
    emulator.fault("ok", external_id=trace)

    db.rollback()
    outbox = db.scalar(sa.select(Outbox).where(Outbox.lead_id == lead_id))
    outbox.next_attempt_at = get_clock().now() - timedelta(seconds=1)
    db.commit()

    report = process_due(10)
    assert report.delivered == 1
    db.rollback()
    lead = db.get(Lead, lead_id)
    assert lead.status == "DELIVERED"
    assert lead.attempt_count == 2
    attempts = list(
        db.scalars(
            sa.select(DeliveryAttempt)
            .where(DeliveryAttempt.lead_id == lead_id)
            .order_by(DeliveryAttempt.attempt_no)
        )
    )
    assert [a.outcome for a in attempts] == ["retry_scheduled", "accepted:verified"]
    assert emulator.lead_count() == 1


def test_retry_exhaustion_fails_without_more_attempts(client, seeded, db, emulator) -> None:
    emulator.reset()
    lead_id = _ingest(client, seeded)
    trace = _trace(db, lead_id)
    emulator.fault("rate_429", external_id=trace)
    db.rollback()
    outbox = db.scalar(sa.select(Outbox).where(Outbox.lead_id == lead_id))
    outbox.attempts = 4  # the next claim is attempt 5 = max_attempts
    db.commit()

    report = process_due(10)
    assert report.failed == 1
    db.rollback()
    db.expire_all()
    lead = db.get(Lead, lead_id)
    outbox = db.scalar(sa.select(Outbox).where(Outbox.lead_id == lead_id))
    assert lead.status == "FAILED"
    assert outbox.status == "DEAD"
    assert outbox.attempts == 5
    assert outbox.last_error == "retry_exhausted"


def test_manual_retry_verifies_before_repeating(client, seeded, db, emulator) -> None:
    emulator.reset()
    lead_id = _ingest(client, seeded)
    trace = _trace(db, lead_id)
    emulator.fault("server_error", external_id=trace)
    process_due(10)
    db.rollback()
    assert db.get(Lead, lead_id).status == "UNKNOWN"

    # The record was never created, so a single negative search is not proof
    # that a repeat is safe: the service refuses to schedule it.
    emulator.fault("ok", external_id=trace)
    db.rollback()
    lead = db.get(Lead, lead_id)
    with pytest.raises(PreconditionFailed) as exc:
        manual_retry(db, lead, verify_first=True)
    assert exc.value.code == "retry_needs_second_check"
    db.rollback()
    assert db.get(Lead, lead_id).status == "UNKNOWN"


def test_manual_retry_confirms_existing_record_without_recreate(client, seeded, db, emulator) -> None:
    emulator.reset()
    lead_id = _ingest(client, seeded)
    trace = _trace(db, lead_id)
    emulator.fault("timeout_after_create", external_id=trace)

    from app.adapters.crm.emulator import EmulatorCRMAdapter

    factory = lambda integration: EmulatorCRMAdapter(  # noqa: E731
        base_url=integration.config["base_url"],
        mapping=integration.mapping,
        timeout=0.05,
    )
    process_due(10, adapter_factory=factory)
    db.rollback()
    assert db.get(Lead, lead_id).status == "UNKNOWN"
    assert emulator.lead_count() == 1

    emulator.fault("ok", external_id=trace)
    db.rollback()
    lead = db.get(Lead, lead_id)
    outcome = manual_retry(db, lead, verify_first=True)
    db.commit()
    assert outcome == "DELIVERED"
    db.rollback()
    assert db.get(Lead, lead_id).status == "DELIVERED"
    assert emulator.lead_count() == 1


def test_manual_retry_rejects_delivered_lead(client, seeded, db, emulator) -> None:
    emulator.reset()
    lead_id = _ingest(client, seeded)
    process_due(10)
    db.rollback()
    lead = db.get(Lead, lead_id)
    assert lead.status == "DELIVERED"
    with pytest.raises(PreconditionFailed):
        manual_retry(db, lead)
