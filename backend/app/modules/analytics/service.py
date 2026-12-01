"""Tenant-scoped analytics with explicit denominators and no vanity metrics."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from statistics import quantiles
from typing import cast

import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.db.models import (
    AuditLog,
    DeliveryAttempt,
    Event,
    Incident,
    Integration,
    Lead,
    Source,
    SourceEvent,
)

PENDING_STATUSES = ("RECEIVED", "QUEUED", "PROCESSING", "ACCEPTED_BY_CRM", "VERIFYING", "RETRY_SCHEDULED")
PROBLEM_STATUSES = ("FAILED", "UNKNOWN", "MANUAL_REVIEW")


@dataclass
class DeliverySummary:
    period_from: datetime
    period_to: datetime
    total: int
    delivered: int
    pending: int
    failed: int
    unknown: int
    manual_review: int
    retry_scheduled: int
    delivery_rate: float | None
    p95_latency_seconds: float | None
    delivered_sample: int
    open_incidents: int
    estimated_at_risk_rub: float | None
    cpl_rub: float | None
    by_status: dict[str, int] = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            "period_from": self.period_from.isoformat(),
            "period_to": self.period_to.isoformat(),
            "total": self.total,
            "delivered": self.delivered,
            "pending": self.pending,
            "failed": self.failed,
            "unknown": self.unknown,
            "manual_review": self.manual_review,
            "retry_scheduled": self.retry_scheduled,
            "delivery_rate": self.delivery_rate,
            "p95_latency_seconds": self.p95_latency_seconds,
            "delivered_sample": self.delivered_sample,
            "open_incidents": self.open_incidents,
            "estimated_at_risk_rub": self.estimated_at_risk_rub,
            "cpl_rub": self.cpl_rub,
            "by_status": self.by_status,
        }


def _cohort(company_id: uuid.UUID, since: datetime, until: datetime):
    return sa.select(Lead).where(
        Lead.company_id == company_id,
        Lead.received_at >= since,
        Lead.received_at <= until,
    )


def summary(db: Session, company_id: uuid.UUID, since: datetime, until: datetime) -> DeliverySummary:
    rows = db.execute(
        sa.select(Lead.status, sa.func.count(Lead.id))
        .where(
            Lead.company_id == company_id,
            Lead.received_at >= since,
            Lead.received_at <= until,
        )
        .group_by(Lead.status)
    ).all()
    by_status = {str(status): int(count) for status, count in rows}
    total = sum(by_status.values())
    delivered = by_status.get("DELIVERED", 0)
    pending = sum(by_status.get(s, 0) for s in PENDING_STATUSES)
    failed = by_status.get("FAILED", 0)
    unknown = by_status.get("UNKNOWN", 0)
    manual = by_status.get("MANUAL_REVIEW", 0)
    retry = by_status.get("RETRY_SCHEDULED", 0)
    latencies = list(
        db.scalars(
            sa.select(sa.extract("epoch", Lead.delivered_at - Lead.received_at)).where(
                Lead.company_id == company_id,
                Lead.received_at >= since,
                Lead.received_at <= until,
                Lead.status == "DELIVERED",
                Lead.delivered_at.is_not(None),
            )
        )
    )
    p95 = None
    if latencies:
        if len(latencies) == 1:
            p95 = float(latencies[0])
        else:
            p95 = float(quantiles([float(x) for x in latencies], n=20)[18])
    company_cpl = db.execute(
        sa.text("SELECT cpl_rub FROM companies WHERE id = :id"), {"id": str(company_id)}
    ).scalar()
    cpl = float(company_cpl) if company_cpl is not None else None
    problem = failed + unknown + manual
    open_incidents = int(
        db.scalar(
            sa.select(sa.func.count(Incident.id)).where(
                Incident.company_id == company_id,
                Incident.status.in_(("OPEN", "INVESTIGATING", "MITIGATED")),
            )
        )
        or 0
    )
    return DeliverySummary(
        period_from=since,
        period_to=until,
        total=total,
        delivered=delivered,
        pending=pending,
        failed=failed,
        unknown=unknown,
        manual_review=manual,
        retry_scheduled=retry,
        delivery_rate=(delivered / total) if total else None,
        p95_latency_seconds=p95,
        delivered_sample=len(latencies),
        open_incidents=open_incidents,
        estimated_at_risk_rub=(problem * cpl) if cpl is not None else None,
        cpl_rub=cpl,
        by_status=by_status,
    )


def default_period(days: int = 7) -> tuple[datetime, datetime]:
    from app.core.clock import get_clock

    until = get_clock().now()
    return until - timedelta(days=days), until


def daily_series(db: Session, company_id: uuid.UUID, since: datetime, until: datetime) -> list[dict]:
    day = sa.func.date_trunc("day", Lead.received_at).label("day")
    # The result is a sequence of row tuples; state the shape explicitly so
    # mypy on every supported Python version can type the unpacking below.
    rows = cast(
        list[tuple[datetime, str, int]],
        db.execute(
            sa.select(day, Lead.status, sa.func.count(Lead.id))
            .where(
                Lead.company_id == company_id,
                Lead.received_at >= since,
                Lead.received_at <= until,
            )
            .group_by(day, Lead.status)
            .order_by(day)
        ).all(),
    )
    buckets: dict[str, dict[str, int]] = {}
    for value, status, count in rows:
        key = value.date().isoformat()
        bucket = buckets.setdefault(key, {"total": 0, "delivered": 0, "problem": 0})
        bucket["total"] += int(count)
        if status == "DELIVERED":
            bucket["delivered"] += int(count)
        if status in PROBLEM_STATUSES:
            bucket["problem"] += int(count)
    return [{"date": key, **value} for key, value in sorted(buckets.items())]


def error_breakdown(db: Session, company_id: uuid.UUID, since: datetime, limit: int = 12) -> list[dict]:
    rows = db.execute(
        sa.select(
            DeliveryAttempt.error_code,
            DeliveryAttempt.outcome,
            sa.func.count(DeliveryAttempt.id),
        )
        .where(
            DeliveryAttempt.company_id == company_id,
            DeliveryAttempt.started_at >= since,
            DeliveryAttempt.error_code.is_not(None),
        )
        .group_by(DeliveryAttempt.error_code, DeliveryAttempt.outcome)
        .order_by(sa.desc(sa.func.count(DeliveryAttempt.id)))
        .limit(limit)
    ).all()
    return [
        {"code": code or "n/a", "outcome": outcome, "count": int(count)} for code, outcome, count in rows
    ]


def source_breakdown(db: Session, company_id: uuid.UUID, since: datetime, until: datetime) -> list[dict]:
    rows = db.execute(
        sa.select(
            Source.id,
            Source.name,
            sa.func.count(Lead.id),
            sa.func.count(Lead.id).filter(Lead.status == "DELIVERED"),
            sa.func.count(Lead.id).filter(Lead.status.in_(PROBLEM_STATUSES)),
        )
        .join(Integration, Integration.source_id == Source.id)
        .join(Lead, Lead.integration_id == Integration.id)
        .where(
            Source.company_id == company_id,
            Lead.received_at >= since,
            Lead.received_at <= until,
        )
        .group_by(Source.id, Source.name)
        .order_by(Source.name)
    ).all()
    return [
        {
            "source_id": str(sid),
            "name": name,
            "total": int(total),
            "delivered": int(delivered),
            "problem": int(problem),
        }
        for sid, name, total, delivered, problem in rows
    ]


def quality_report(db: Session, company_id: uuid.UUID, since: datetime) -> dict:
    source_events = int(
        db.scalar(
            sa.select(sa.func.count(SourceEvent.id)).where(
                SourceEvent.company_id == company_id, SourceEvent.received_at >= since
            )
        )
        or 0
    )
    leads = int(
        db.scalar(
            sa.select(sa.func.count(Lead.id)).where(
                Lead.company_id == company_id, Lead.received_at >= since
            )
        )
        or 0
    )
    duplicates = int(
        db.scalar(
            sa.select(sa.func.count(Event.id)).where(
                Event.company_id == company_id,
                Event.observed_at >= since,
                Event.event_type == "ingest.duplicate",
            )
        )
        or 0
    )
    conflicts = int(
        db.scalar(
            sa.select(sa.func.count(Event.id)).where(
                Event.company_id == company_id,
                Event.observed_at >= since,
                Event.event_type == "ingest.conflict",
            )
        )
        or 0
    )
    delivered_without_crm_id = int(
        db.scalar(
            sa.select(sa.func.count(Lead.id)).where(
                Lead.company_id == company_id,
                Lead.received_at >= since,
                Lead.status == "DELIVERED",
                Lead.crm_id.is_(None),
            )
        )
        or 0
    )
    mismatch = int(
        db.scalar(
            sa.select(sa.func.count(Lead.id)).where(
                Lead.company_id == company_id,
                Lead.received_at >= since,
                Lead.verification_status == "mismatch",
            )
        )
        or 0
    )
    return {
        "leads": leads,
        "source_events": source_events,
        "duplicate_retries": duplicates,
        "conflicts": conflicts,
        "journal_gap": max(0, source_events - leads),
        "delivered_without_crm_id": delivered_without_crm_id,
        "field_mismatch": mismatch,
        "note": "Метрики построены по локальному реестру и журналу источника.",
    }


def security_summary(db: Session, company_id: uuid.UUID, since: datetime) -> dict:
    rows = db.execute(
        sa.select(AuditLog.action, AuditLog.result, sa.func.count(AuditLog.id))
        .where(AuditLog.company_id == company_id, AuditLog.occurred_at >= since)
        .group_by(AuditLog.action, AuditLog.result)
        .order_by(sa.desc(sa.func.count(AuditLog.id)))
        .limit(20)
    ).all()
    denied = int(
        db.scalar(
            sa.select(sa.func.count(AuditLog.id)).where(
                AuditLog.company_id == company_id,
                AuditLog.occurred_at >= since,
                AuditLog.result.in_(("denied", "error")),
            )
        )
        or 0
    )
    return {
        "actions": [{"action": a, "result": r, "count": int(c)} for a, r, c in rows],
        "denied_or_error": denied,
        "note": "Показаны только безопасные метаданные аудита без payload и секретов.",
    }
