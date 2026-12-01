"""Worker loops: publish, delivery, crash recovery and heartbeats."""

from __future__ import annotations

import uuid
from datetime import timedelta

import sqlalchemy as sa
from tests.helpers import lead_document, post_lead

from app.core.clock import get_clock
from app.db.db import session_scope
from app.db.models import DeliveryAttempt, Event, Lead, Outbox
from app.modules.monitoring import service as monitoring
from app.modules.outbox.service import claim_job, recover_stale
from app.workers import runner


def _ingest(client, seeded) -> uuid.UUID:
    response = post_lead(client, seeded.source.id, lead_document())
    assert response.status_code == 201, response.text
    return uuid.UUID(response.json()["lead_id"])


def test_publisher_resumes_after_commit_before_publish(client, seeded, db) -> None:
    lead_id = _ingest(client, seeded)
    db.expire_all()

    outbox = db.scalar(sa.select(Outbox).where(Outbox.lead_id == lead_id))
    lead = db.get(Lead, lead_id)
    assert outbox.status == "PENDING"
    assert lead.status == "RECEIVED"

    assert runner.publisher_step() == 1
    db.expire_all()
    outbox = db.scalar(sa.select(Outbox).where(Outbox.lead_id == lead_id))
    assert outbox.status == "QUEUED"
    assert outbox.published_at is not None
    assert db.get(Lead, lead_id).status == "QUEUED"
    assert db.scalar(
        sa.select(sa.func.count(Event.id)).where(Event.event_type == "outbox.published")
    ) == 1


def test_publishing_twice_is_safe(client, seeded, db) -> None:
    lead_id = _ingest(client, seeded)
    assert runner.publisher_step() == 1
    assert runner.publisher_step() == 0

    db.expire_all()
    outbox = db.scalar(sa.select(Outbox).where(Outbox.lead_id == lead_id))
    assert outbox.status == "QUEUED"
    assert db.scalar(
        sa.select(sa.func.count(Event.id)).where(Event.event_type == "outbox.published")
    ) == 1


def test_worker_delivers_queued_job(client, seeded, db, emulator) -> None:
    emulator.reset()
    lead_id = _ingest(client, seeded)
    assert runner.publisher_step() == 1

    assert runner.delivery_step() == 1
    db.expire_all()
    lead = db.get(Lead, lead_id)
    outbox = db.scalar(sa.select(Outbox).where(Outbox.lead_id == lead_id))
    attempt = db.scalar(sa.select(DeliveryAttempt).where(DeliveryAttempt.lead_id == lead_id))
    assert lead.status == "DELIVERED"
    assert lead.crm_id
    assert lead.verification_status == "confirmed"
    assert outbox.status == "DONE"
    assert attempt.http_code == 201
    assert attempt.outcome == "accepted:verified"
    assert attempt.duration_ms is not None
    assert emulator.lead_count() == 1

    assert runner.delivery_step() == 0


def test_expired_lease_becomes_unknown_not_retried(client, seeded, db) -> None:
    lead_id = _ingest(client, seeded)
    assert runner.publisher_step() == 1

    now = get_clock().now()
    with session_scope() as session:
        job = claim_job(session, now)
        assert job is not None
        assert job.lead_id == lead_id

    db.expire_all()
    assert db.get(Lead, lead_id).status == "PROCESSING"
    assert db.scalar(sa.select(Outbox.status).where(Outbox.lead_id == lead_id)) == "PROCESSING"

    with session_scope() as session:
        recovered = recover_stale(session, now + timedelta(minutes=5))
        assert recovered == 1

    db.expire_all()
    lead = db.get(Lead, lead_id)
    outbox = db.scalar(sa.select(Outbox).where(Outbox.lead_id == lead_id))
    assert lead.status == "UNKNOWN"
    assert lead.failure_code == "worker_lease_expired"
    assert lead.verification_status == "pending"
    assert outbox.status == "DONE"
    assert outbox.lease_until is None
    assert db.scalar(
        sa.select(sa.func.count(Event.id)).where(Event.event_type == "delivery.lease_expired")
    ) == 1


def test_worker_heartbeat_is_recorded(client, seeded, db) -> None:
    runner._beat("delivery", {"iteration_ok": True})
    db.expire_all()
    status, details, evidence = monitoring.check_worker(db)
    assert status == monitoring.OK
    assert details["details"]["iteration_ok"] is True
    assert evidence.startswith("worker:delivery@")
