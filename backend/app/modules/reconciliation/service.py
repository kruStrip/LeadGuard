"""Reconciliation of problematic and sampled delivered leads."""

from __future__ import annotations

import contextlib
import uuid
from dataclasses import dataclass
from datetime import timedelta

import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.core.clock import get_clock
from app.core.config import get_settings
from app.core.errors import ConfigurationError, ValidationFailed
from app.core.logging import get_logger
from app.core.metrics import RECONCILIATION_LAST
from app.db.models import Check, Integration, Lead
from app.modules.delivery.service import AdapterFactory, build_adapter, verify_lead
from app.modules.events.service import record_event

log = get_logger("leadguard.reconciliation")


@dataclass
class ReconciliationReport:
    checked: int = 0
    confirmed: int = 0
    mismatch: int = 0
    missing: int = 0
    unavailable: int = 0
    retry_scheduled: int = 0


def usable_integration_ids(db: Session, adapter_factory: AdapterFactory) -> list[uuid.UUID]:
    """Integration IDs whose CRM adapter can actually be constructed.

    An emulator integration cannot be used when the emulator is disabled and a
    real CRM integration is useless without credentials. Reporting those leads
    as "unavailable" on every run would rewrite the same rows forever, so the
    reconciler ignores them instead of crashing the worker.
    """
    usable: list[uuid.UUID] = []
    for integration in db.scalars(sa.select(Integration)):
        try:
            adapter = adapter_factory(integration)
        except (ConfigurationError, ValidationFailed):
            continue
        capabilities = getattr(adapter, "capabilities", {})
        with contextlib.suppress(Exception):
            adapter.close()
        if capabilities.get("verified") is False:
            continue
        usable.append(integration.id)
    return usable


def candidates(
    db: Session,
    company_id: uuid.UUID | None,
    now,
    limit: int = 50,
    *,
    integration_ids: list[uuid.UUID] | None = None,
) -> list[Lead]:
    settings = get_settings()
    interval = timedelta(seconds=settings.reconciliation_interval_seconds)
    stale_before = now - interval
    stmt = sa.select(Lead).where(
        sa.or_(
            sa.and_(
                Lead.status.in_(("ACCEPTED_BY_CRM", "VERIFYING", "UNKNOWN")),
                sa.or_(Lead.last_verified_at.is_(None), Lead.last_verified_at < stale_before),
            ),
            sa.and_(
                Lead.status == "DELIVERED",
                sa.or_(
                    Lead.last_verified_at.is_(None),
                    Lead.last_verified_at < now - timedelta(hours=24),
                ),
            ),
        )
    )
    if company_id is not None:
        stmt = stmt.where(Lead.company_id == company_id)
    if integration_ids is not None:
        if not integration_ids:
            return []
        stmt = stmt.where(Lead.integration_id.in_(integration_ids))
    stmt = stmt.order_by(Lead.last_verified_at.asc().nullsfirst(), Lead.received_at).limit(limit)
    return list(db.scalars(stmt))


def reconcile(
    db: Session,
    *,
    company_id: uuid.UUID | None = None,
    limit: int = 50,
    adapter_factory: AdapterFactory = build_adapter,
    now=None,
) -> ReconciliationReport:
    current = now or get_clock().now()
    report = ReconciliationReport()
    integration_ids = usable_integration_ids(db, adapter_factory)
    if not integration_ids:
        # No CRM is configured in this environment. This is a normal state for
        # the education contour: the worker still heartbeats, and the condition
        # is documented instead of being reported as a failed verification.
        log.warning("reconciliation skipped: no usable CRM integration is configured")
        RECONCILIATION_LAST.set(current.timestamp())
        return report
    leads = candidates(db, company_id, current, limit, integration_ids=integration_ids)
    for lead in leads:
        status_before = lead.status
        result = verify_lead(db, lead, adapter_factory=adapter_factory, now=current)
        report.checked += 1
        if result.kind == "verified":
            report.confirmed += 1
        elif result.kind == "mismatch":
            report.mismatch += 1
        elif result.kind == "missing":
            report.missing += 1
        else:
            report.unavailable += 1
        # ``verify_lead`` may have transitioned the lead in this transaction.
        # Flush before reading the state: ``refresh`` would reload the old row
        # and silently discard the uncommitted DELIVERED transition.
        db.flush()
        status_after = lead.status
        if status_before != status_after and status_after == "RETRY_SCHEDULED":
            report.retry_scheduled += 1
        integration = db.get(Integration, lead.integration_id)
        if integration is not None:
            db.add(
                Check(
                    company_id=lead.company_id,
                    integration_id=integration.id,
                    check_type="reconciliation",
                    checked_at=current,
                    status=result.kind.upper(),
                    evidence_ref=f"lead:{lead.id}",
                    details={
                        "lead_id": str(lead.id),
                        "kind": result.kind,
                        "http_code": result.http_code,
                    },
                )
            )
        record_event(
            db,
            company_id=lead.company_id,
            event_type="reconciliation.checked",
            trace_id=lead.trace_id,
            lead_id=lead.id,
            component="reconciliation",
            result="ok" if result.kind == "verified" else "warning",
            details={"kind": result.kind, "status_after": lead.status},
        )
        db.commit()
    RECONCILIATION_LAST.set(current.timestamp())
    if report.checked:
        record_event(
            db,
            company_id=company_id,
            event_type="reconciliation.run",
            component="reconciliation",
            result="ok",
            details={
                "checked": report.checked,
                "confirmed": report.confirmed,
                "missing": report.missing,
                "unavailable": report.unavailable,
            },
        )
    return report
