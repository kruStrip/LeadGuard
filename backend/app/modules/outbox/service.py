"""PostgreSQL-backed queue and transactional outbox.

The outbox is the durable log. ``publish_due`` simulates the queue publisher by
claiming ready rows and marking them visible; the worker claims visible rows
with ``FOR UPDATE SKIP LOCKED``. A crashed worker never causes a blind retry:
its lease is recovered as UNKNOWN and must pass reconciliation first.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.metrics import QUEUE_AGE, QUEUE_PENDING
from app.db.models import Lead, Outbox
from app.modules.events.service import record_event


@dataclass
class DeliveryJob:
    outbox_id: uuid.UUID
    lead_id: uuid.UUID
    company_id: uuid.UUID
    attempt_no: int


def publish_due(db: Session, now: datetime, limit: int = 50) -> int:
    rows = list(
        db.scalars(
            sa.select(Outbox)
            .where(Outbox.status == "PENDING", Outbox.next_attempt_at <= now)
            .order_by(Outbox.next_attempt_at, Outbox.id)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
    )
    for row in rows:
        row.status = "QUEUED"
        row.published_at = now
        # A published job is immediately available: the visibility timeout
        # belongs to the consumer lease taken in ``claim_job``, not to publish.
        row.lease_until = None
        lead = db.get(Lead, row.lead_id)
        if lead and lead.status in {"RECEIVED", "RETRY_SCHEDULED"}:
            lead.status = "QUEUED"
            record_event(
                db,
                company_id=row.company_id,
                event_type="outbox.published",
                trace_id=lead.trace_id,
                lead_id=lead.id,
                component="publisher",
                details={"outbox_id": str(row.id)},
            )
    _update_queue_metrics(db, now)
    return len(rows)


def claim_job(db: Session, now: datetime) -> DeliveryJob | None:
    settings = get_settings()
    row = db.scalar(
        sa.select(Outbox)
        .where(
            Outbox.status == "QUEUED",
            sa.or_(Outbox.lease_until.is_(None), Outbox.lease_until < now),
        )
        .order_by(Outbox.next_attempt_at, Outbox.id)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if row is None:
        return None
    row.status = "PROCESSING"
    row.attempts += 1
    row.lease_until = now + timedelta(seconds=settings.worker_lease_seconds)
    lead = db.get(Lead, row.lead_id)
    if lead is None:
        row.status = "DEAD"
        row.last_error = "lead_missing"
        return None
    lead.status = "PROCESSING"
    lead.attempt_count = row.attempts
    return DeliveryJob(
        outbox_id=row.id,
        lead_id=row.lead_id,
        company_id=row.company_id,
        attempt_no=row.attempts,
    )


def recover_stale(db: Session, now: datetime) -> int:
    """A lease expired mid-processing: outcome is unknown until reconciliation."""
    rows = list(
        db.scalars(
            sa.select(Outbox)
            .where(Outbox.status == "PROCESSING", Outbox.lease_until < now)
            .limit(50)
            .with_for_update(skip_locked=True)
        )
    )
    for row in rows:
        lead = db.get(Lead, row.lead_id)
        row.status = "DONE"
        row.lease_until = None
        if lead and lead.status == "PROCESSING":
            lead.status = "UNKNOWN"
            lead.failure_code = "worker_lease_expired"
            lead.verification_status = "pending"
            record_event(
                db,
                company_id=row.company_id,
                event_type="delivery.lease_expired",
                trace_id=lead.trace_id,
                lead_id=lead.id,
                component="worker",
                result="warning",
                details={"attempts": row.attempts},
            )
    return len(rows)


def _update_queue_metrics(db: Session, now: datetime) -> None:
    pending = int(
        db.scalar(
            sa.select(sa.func.count(Outbox.id)).where(
                Outbox.status.in_(("PENDING", "QUEUED", "PROCESSING"))
            )
        )
        or 0
    )
    QUEUE_PENDING.set(pending)
    oldest = db.scalar(
        sa.select(sa.func.min(Outbox.next_attempt_at)).where(Outbox.status == "PENDING")
    )
    if oldest is not None:
        QUEUE_AGE.set(max(0.0, (now - oldest).total_seconds()))
