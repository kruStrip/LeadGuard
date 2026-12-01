"""Outbox publishing, leasing and recovery after a worker disappears."""

from __future__ import annotations

from datetime import timedelta

import sqlalchemy as sa
from tests.helpers import lead_document, post_lead

from app.core.clock import get_clock
from app.core.config import get_settings
from app.db.models import Event, Lead, Outbox
from app.modules.outbox.service import claim_job, publish_due, recover_stale


def _ingest(client, seeded, db) -> Lead:
    response = post_lead(client, seeded.source.id, lead_document())
    assert response.status_code == 201
    db.rollback()
    return db.get(Lead, response.json()["lead_id"])


def test_publisher_moves_pending_to_queued(client, seeded, db) -> None:
    lead = _ingest(client, seeded, db)
    now = get_clock().now()
    assert publish_due(db, now) == 1
    db.flush()
    outbox = db.scalar(sa.select(Outbox).where(Outbox.lead_id == lead.id))
    assert outbox.status == "QUEUED"
    assert outbox.published_at == now
    assert db.get(Lead, lead.id).status == "QUEUED"


def test_future_outbox_is_not_published(client, seeded, db) -> None:
    lead = _ingest(client, seeded, db)
    outbox = db.scalar(sa.select(Outbox).where(Outbox.lead_id == lead.id))
    outbox.next_attempt_at = get_clock().now() + timedelta(hours=1)
    db.flush()
    assert publish_due(db, get_clock().now()) == 0


def test_claim_increments_attempt_and_leases(client, seeded, db) -> None:
    lead = _ingest(client, seeded, db)
    now = get_clock().now()
    publish_due(db, now)
    db.flush()
    job = claim_job(db, now + timedelta(seconds=get_settings().queue_visibility_seconds + 1))
    assert job is not None
    assert job.lead_id == lead.id
    assert job.attempt_no == 1
    assert db.get(Lead, lead.id).status == "PROCESSING"
    outbox = db.get(Outbox, job.outbox_id)
    assert outbox.status == "PROCESSING"
    assert outbox.lease_until is not None


def test_expired_lease_becomes_unknown_not_retried_blindly(client, seeded, db) -> None:
    lead = _ingest(client, seeded, db)
    now = get_clock().now()
    publish_due(db, now)
    db.flush()
    claim_at = now + timedelta(seconds=get_settings().queue_visibility_seconds + 1)
    job = claim_job(db, claim_at)
    assert job is not None
    db.flush()

    recovered_at = claim_at + timedelta(seconds=get_settings().worker_lease_seconds + 1)
    assert recover_stale(db, recovered_at) == 1
    db.flush()
    assert db.get(Lead, lead.id).status == "UNKNOWN"
    assert db.get(Lead, lead.id).failure_code == "worker_lease_expired"
    assert db.get(Outbox, job.outbox_id).status == "DONE"
    event = db.scalar(
        sa.select(Event).where(Event.event_type == "delivery.lease_expired")
    )
    assert event is not None
    assert event.safe_details is not None


def test_worker_restart_after_publish_is_safe(client, seeded, db) -> None:
    lead = _ingest(client, seeded, db)
    now = get_clock().now()
    publish_due(db, now)
    db.commit()
    # A new worker process starts and claims the same durable job.
    job = claim_job(db, now + timedelta(seconds=get_settings().queue_visibility_seconds + 1))
    assert job is not None
    assert job.lead_id == lead.id
    assert job.attempt_no == 1
