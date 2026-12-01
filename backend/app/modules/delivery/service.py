"""Delivery engine: queue claiming, CRM calls, state machine and safe retry.

External calls are made between database transactions. A timeout or crash never
causes a blind re-create: the lead becomes UNKNOWN and reconciliation decides.
"""

from __future__ import annotations

import contextlib
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.adapters.crm.base import (
    AUTH,
    CONNECTION_ERROR,
    CREATED,
    FORBIDDEN,
    FOUND,
    MALFORMED,
    MISMATCH,
    MISSING,
    NOT_CONFIGURED,
    RATE_LIMITED,
    REJECTED,
    SERVER_ERROR,
    TIMEOUT,
    UNAVAILABLE,
    VERIFIED,
    CRMAdapter,
    CRMResult,
    mapped_fields,
)
from app.adapters.crm.factory import build_adapter
from app.core.clock import get_clock
from app.core.config import get_settings
from app.core.errors import PreconditionFailed
from app.core.logging import get_logger
from app.core.metrics import DELIVERY_LATENCY, DELIVERY_OUTCOMES
from app.db.db import session_scope
from app.db.models import DeliveryAttempt, Integration, Lead, Outbox
from app.modules.diagnostics.rules import diagnose
from app.modules.events.service import record_event
from app.modules.incidents.service import maybe_mitigate, open_incident
from app.modules.outbox.service import claim_job, publish_due, recover_stale

log = get_logger(__name__)

AdapterFactory = Callable[[Integration], CRMAdapter]

TRANSITIONS: dict[str, set[str]] = {
    "RECEIVED": {"QUEUED", "MANUAL_REVIEW", "FAILED"},
    "QUEUED": {"PROCESSING", "RETRY_SCHEDULED", "FAILED"},
    "PROCESSING": {"ACCEPTED_BY_CRM", "RETRY_SCHEDULED", "FAILED", "UNKNOWN", "MANUAL_REVIEW"},
    "ACCEPTED_BY_CRM": {"VERIFYING", "DELIVERED", "UNKNOWN", "MANUAL_REVIEW", "RETRY_SCHEDULED"},
    "VERIFYING": {"DELIVERED", "RETRY_SCHEDULED", "UNKNOWN", "MANUAL_REVIEW", "FAILED"},
    "UNKNOWN": {"DELIVERED", "RETRY_SCHEDULED", "MANUAL_REVIEW", "FAILED"},
    "RETRY_SCHEDULED": {"QUEUED", "PROCESSING", "FAILED", "MANUAL_REVIEW", "UNKNOWN"},
    "FAILED": {"RETRY_SCHEDULED", "MANUAL_REVIEW"},
    "MANUAL_REVIEW": {"RETRY_SCHEDULED", "FAILED", "DELIVERED"},
    "DELIVERED": set(),
}
TERMINAL_FAILURES = {AUTH, FORBIDDEN, REJECTED, NOT_CONFIGURED}
UNKNOWN_OUTCOMES = {TIMEOUT, MALFORMED, CONNECTION_ERROR, SERVER_ERROR, UNAVAILABLE}


@dataclass
class DeliveryReport:
    published: int = 0
    recovered: int = 0
    processed: int = 0
    delivered: int = 0
    retried: int = 0
    failed: int = 0
    unknown: int = 0


def transition(
    db: Session,
    lead: Lead,
    target: str,
    *,
    details: dict[str, Any] | None = None,
    result: str = "info",
    component: str = "delivery",
) -> None:
    if lead.status == target:
        return
    if target not in TRANSITIONS.get(lead.status, set()):
        raise RuntimeError(f"invalid lead transition {lead.status} -> {target}")
    previous = lead.status
    lead.status = target
    lead.version += 1
    record_event(
        db,
        company_id=lead.company_id,
        event_type=f"lead.{target.lower()}",
        trace_id=lead.trace_id,
        lead_id=lead.id,
        component=component,
        result=result,
        details={"from": previous, "to": target, **(details or {})},
    )


def retry_delay_seconds(lead: Lead, attempt: int, retry_after: int | None = None) -> int:
    settings = get_settings()
    schedule = settings.retry_schedule
    base = schedule[min(max(attempt - 1, 0), len(schedule) - 1)]
    if retry_after is not None:
        base = max(base, retry_after)
    # Deterministic 0..10% jitter prevents synchronized retry storms.
    jitter = (int(lead.trace_id[:8], 16) % 1000) / 1000 * base * 0.10
    return int(base + jitter)


def _attempt(
    db: Session,
    *,
    lead: Lead,
    attempt_no: int,
    started_at,
    ended_at,
    outcome: str,
    http_code: int | None = None,
    error_code: str | None = None,
    safe_response: dict[str, Any] | None = None,
    crm_id: str | None = None,
) -> DeliveryAttempt:
    attempt = DeliveryAttempt(
        company_id=lead.company_id,
        lead_id=lead.id,
        attempt_no=attempt_no,
        started_at=started_at,
        ended_at=ended_at,
        http_code=http_code,
        outcome=outcome,
        error_code=error_code,
        safe_response=safe_response or {},
        crm_id=crm_id,
        duration_ms=int((ended_at - started_at).total_seconds() * 1000),
    )
    db.add(attempt)
    lead.attempt_count = max(lead.attempt_count, attempt_no)
    return attempt


def _finish_outbox(
    db: Session,
    outbox: Outbox,
    *,
    status: str,
    next_attempt_at=None,
    error: str | None = None,
) -> None:
    outbox.status = status
    outbox.lease_until = None
    outbox.last_error = (error or "")[:200] or None
    if next_attempt_at is not None:
        outbox.next_attempt_at = next_attempt_at


def _open_failure_incident(
    db: Session, lead: Lead | None, *, category: str, error_code: str | None, diagnosis
) -> None:
    if lead is None:
        return
    open_incident(
        db,
        company_id=lead.company_id,
        integration_id=lead.integration_id,
        category=category,
        error_code=error_code,
        lead_id=lead.id,
        diagnosis=diagnosis,
        details={"trace_id": lead.trace_id},
    )


def _mitigate_linked(db: Session, lead: Lead) -> None:
    from app.db.models import Incident, IncidentLead

    incidents = list(
        db.scalars(
            sa.select(Incident)
            .join(IncidentLead, IncidentLead.incident_id == Incident.id)
            .where(IncidentLead.lead_id == lead.id)
            .order_by(Incident.opened_at.desc())
            .limit(20)
        )
    )
    for incident in incidents:
        maybe_mitigate(db, incident)


def _record_delivered(
    db: Session,
    *,
    lead: Lead,
    outbox: Outbox | None,
    crm_id: str | None,
    now,
    details: dict[str, Any] | None = None,
) -> None:
    lead.crm_id = crm_id or lead.crm_id
    lead.delivered_at = lead.delivered_at or now
    lead.last_verified_at = now
    lead.verification_status = "confirmed"
    lead.failure_code = None
    lead.failure_reason = None
    transition(db, lead, "DELIVERED", details=details)
    if outbox is not None:
        _finish_outbox(db, outbox, status="DONE")
    if lead.delivered_at:
        DELIVERY_LATENCY.observe(max(0.0, (lead.delivered_at - lead.received_at).total_seconds()))
    DELIVERY_OUTCOMES.labels(outcome="delivered").inc()
    _mitigate_linked(db, lead)


def record_created_result(
    db: Session,
    *,
    lead: Lead,
    outbox: Outbox,
    attempt_no: int,
    started_at,
    result: CRMResult,
    verification: CRMResult | None,
    now,
) -> None:
    lead.crm_id = result.crm_id or lead.crm_id
    if lead.status == "PROCESSING":
        transition(db, lead, "ACCEPTED_BY_CRM", details={"crm_id": result.crm_id})
    if verification is None:
        verification = CRMResult(kind=UNAVAILABLE, detail="verification skipped", ambiguous=True)

    outcome = f"accepted:{verification.kind}"
    _attempt(
        db,
        lead=lead,
        attempt_no=attempt_no,
        started_at=started_at,
        ended_at=now,
        outcome=outcome,
        http_code=result.http_code,
        safe_response={
            "create": result.safe_response,
            "verify": verification.safe_response,
            "verify_detail": verification.detail[:200],
        },
        crm_id=result.crm_id,
    )

    if verification.kind == VERIFIED:
        _record_delivered(db, lead=lead, outbox=outbox, crm_id=verification.crm_id or result.crm_id, now=now)
        return
    if verification.kind == MISMATCH:
        lead.verification_status = "mismatch"
        lead.last_verified_at = now
        lead.failure_code = "data_mismatch"
        lead.failure_reason = verification.detail[:300]
        lead.crm_id = verification.crm_id or lead.crm_id
        if lead.status not in {"DELIVERED", "MANUAL_REVIEW"}:
            transition(db, lead, "MANUAL_REVIEW", result="warning")
        _finish_outbox(db, outbox, status="DONE", error="data_mismatch")
        diag = diagnose(http_code=result.http_code, error_code="mismatch", verification_status="mismatch")
        _open_failure_incident(db, lead, category=diag.category, error_code="mismatch", diagnosis=diag)
        return
    # Accepted by CRM but not yet verifiable (visibility delay / search failure).
    lead.verification_status = "pending"
    lead.failure_code = verification.kind
    lead.failure_reason = verification.detail[:300]
    if lead.status in {"ACCEPTED_BY_CRM", "PROCESSING"}:
        transition(db, lead, "VERIFYING", result="warning")
    _finish_outbox(db, outbox, status="DONE", error=verification.kind)
    record_event(
        db,
        company_id=lead.company_id,
        event_type="verification.pending",
        trace_id=lead.trace_id,
        lead_id=lead.id,
        result="warning",
        details={"kind": verification.kind},
    )


def record_failure_result(
    db: Session,
    *,
    lead: Lead,
    outbox: Outbox,
    attempt_no: int,
    started_at,
    result: CRMResult,
    now,
) -> str:
    settings = get_settings()
    diag = diagnose(
        http_code=result.http_code,
        error_code=result.kind,
        ambiguous=result.ambiguous,
        attempts=outbox.attempts,
        max_attempts=settings.retry_max_attempts,
    )
    lead.failure_code = result.kind
    lead.failure_reason = result.detail[:300]
    outcome = "retry_scheduled"
    if result.kind in TERMINAL_FAILURES:
        if lead.status != "FAILED":
            transition(db, lead, "FAILED", result="error")
        _finish_outbox(db, outbox, status="DEAD", error=result.kind)
        outcome = "failed"
    elif result.kind == RATE_LIMITED:
        if outbox.attempts >= settings.retry_max_attempts:
            if lead.status != "FAILED":
                transition(db, lead, "FAILED", result="error")
            _finish_outbox(db, outbox, status="DEAD", error="retry_exhausted")
            outcome = "failed"
        else:
            delay = retry_delay_seconds(lead, outbox.attempts, result.retry_after)
            if lead.status != "RETRY_SCHEDULED":
                transition(db, lead, "RETRY_SCHEDULED", result="warning", details={"delay_s": delay})
            _finish_outbox(
                db,
                outbox,
                status="PENDING",
                next_attempt_at=now + timedelta(seconds=delay),
                error=result.kind,
            )
    else:
        # Timeout/server/malformed/connection: external side effect may exist.
        if lead.status not in {"UNKNOWN", "MANUAL_REVIEW"}:
            transition(db, lead, "UNKNOWN", result="warning")
        lead.verification_status = "pending"
        _finish_outbox(db, outbox, status="DONE", error=result.kind)
        outcome = "unknown"
    _attempt(
        db,
        lead=lead,
        attempt_no=attempt_no,
        started_at=started_at,
        ended_at=now,
        outcome=outcome,
        http_code=result.http_code,
        error_code=result.kind,
        safe_response=result.safe_response,
    )
    if outcome == "failed":
        DELIVERY_OUTCOMES.labels(outcome="failed").inc()
    elif outcome == "retry_scheduled":
        DELIVERY_OUTCOMES.labels(outcome="retry").inc()
    else:
        DELIVERY_OUTCOMES.labels(outcome="unknown").inc()
    if outcome != "retry_scheduled":
        _open_failure_incident(db, lead, category=diag.category, error_code=result.kind, diagnosis=diag)
    return outcome


@dataclass
class DeliverySnapshot:
    lead_id: uuid.UUID
    company_id: uuid.UUID
    trace_id: str
    payload: dict[str, Any]
    mapping: dict[str, Any]
    integration: Integration


def _load_snapshot(lead_id: uuid.UUID) -> DeliverySnapshot | None:
    with session_scope() as db:
        lead = db.get(Lead, lead_id)
        if lead is None:
            return None
        integration = db.get(Integration, lead.integration_id)
        if integration is None:
            return None
        return DeliverySnapshot(
            lead_id=lead.id,
            company_id=lead.company_id,
            trace_id=lead.trace_id,
            payload=dict(lead.payload),
            mapping=dict(integration.mapping or {}),
            integration=integration,
        )


def process_due(
    limit: int = 10,
    *,
    adapter_factory: AdapterFactory = build_adapter,
    now=None,
) -> DeliveryReport:
    report = DeliveryReport()
    current = now or get_clock().now()
    with session_scope() as db:
        report.published = publish_due(db, current)
        report.recovered = recover_stale(db, current)
    for _ in range(limit):
        with session_scope() as db:
            job = claim_job(db, current)
        if job is None:
            break
        started_at = get_clock().now()
        snapshot = _load_snapshot(job.lead_id)
        if snapshot is None:
            continue
        adapter = adapter_factory(snapshot.integration)
        try:
            result = adapter.create_lead(snapshot.payload, snapshot.trace_id)
            verification = None
            if result.kind in {CREATED, FOUND}:
                expected = mapped_fields(snapshot.payload, snapshot.mapping)
                verification = adapter.verify_delivery(snapshot.trace_id, expected)
        finally:
            with contextlib.suppress(Exception):  # pragma: no cover - adapters may not implement close
                adapter.close()
        finished_at = get_clock().now()
        with session_scope() as db:
            lead = db.get(Lead, job.lead_id)
            outbox = db.get(Outbox, job.outbox_id)
            if lead is None or outbox is None:
                continue
            if outbox.status != "PROCESSING":
                log.warning("stale delivery result ignored", extra={"lead_id": str(lead.id)})
                continue
            if result.kind in {CREATED, FOUND}:
                record_created_result(
                    db,
                    lead=lead,
                    outbox=outbox,
                    attempt_no=job.attempt_no,
                    started_at=started_at,
                    result=result,
                    verification=verification,
                    now=finished_at,
                )
            else:
                record_failure_result(
                    db,
                    lead=lead,
                    outbox=outbox,
                    attempt_no=job.attempt_no,
                    started_at=started_at,
                    result=result,
                    now=finished_at,
                )
        report.processed += 1
        with session_scope() as db:
            status = db.scalar(sa.select(Lead.status).where(Lead.id == job.lead_id))
        if status == "DELIVERED":
            report.delivered += 1
        elif status == "RETRY_SCHEDULED":
            report.retried += 1
        elif status == "FAILED":
            report.failed += 1
        else:
            report.unknown += 1
    return report


def process_lead_now(lead_id: uuid.UUID, *, adapter_factory: AdapterFactory = build_adapter) -> str | None:
    """Synchronous processing used by manual retry; returns the new status."""
    with session_scope() as db:
        outbox = db.scalar(sa.select(Outbox).where(Outbox.lead_id == lead_id))
        if outbox is None:
            return None
        now = get_clock().now()
        outbox.status = "QUEUED"
        outbox.next_attempt_at = now
        outbox.lease_until = None
        outbox.attempts = 0
    process_due(1, adapter_factory=adapter_factory)
    with session_scope() as db:
        return db.scalar(sa.select(Lead.status).where(Lead.id == lead_id))


def verify_lead(
    db: Session,
    lead: Lead,
    *,
    adapter_factory: AdapterFactory = build_adapter,
    now=None,
) -> CRMResult:
    integration = db.get(Integration, lead.integration_id)
    if integration is None:
        raise PreconditionFailed("integration is missing")
    adapter = adapter_factory(integration)
    expected = mapped_fields(lead.payload, integration.mapping or {})
    lead_id = lead.id
    # Release the transaction before the external call.
    db.commit()
    try:
        result = adapter.verify_delivery(lead.trace_id, expected)
    finally:
        with contextlib.suppress(Exception):  # pragma: no cover
            adapter.close()
    current = now or get_clock().now()
    loaded = db.get(Lead, lead_id)
    if loaded is None:
        return result
    lead = loaded
    previous_verified = lead.last_verified_at
    lead.last_verified_at = current
    settings = get_settings()
    if result.kind == VERIFIED:
        if lead.status != "DELIVERED":
            _record_delivered(db, lead=lead, outbox=None, crm_id=result.crm_id, now=current)
            outbox = db.scalar(sa.select(Outbox).where(Outbox.lead_id == lead.id))
            if outbox is not None and outbox.status != "DONE":
                _finish_outbox(db, outbox, status="DONE")
        else:
            lead.verification_status = "confirmed"
        record_event(
            db,
            company_id=lead.company_id,
            event_type="verification.confirmed",
            trace_id=lead.trace_id,
            lead_id=lead.id,
            result="ok",
            details={"crm_id": result.crm_id},
        )
    elif result.kind == MISMATCH:
        lead.verification_status = "mismatch"
        lead.failure_code = "data_mismatch"
        diag = diagnose(http_code=result.http_code, error_code="mismatch", verification_status="mismatch")
        _open_failure_incident(db, lead, category=diag.category, error_code="mismatch", diagnosis=diag)
        if lead.status not in {"DELIVERED", "MANUAL_REVIEW"}:
            transition(db, lead, "MANUAL_REVIEW", result="warning")
    elif result.kind == MISSING:
        if lead.status == "DELIVERED":
            lead.verification_status = "missing_observed"
            diag = diagnose(verification_status="missing_observed")
            _open_failure_incident(
                db, lead, category=diag.category, error_code="missing_observed", diagnosis=diag
            )
        elif previous_verified is not None and previous_verified < current:
            lead.verification_status = "missing_observed"
            outbox = db.scalar(sa.select(Outbox).where(Outbox.lead_id == lead.id))
            if lead.status in {"UNKNOWN", "VERIFYING", "ACCEPTED_BY_CRM", "PROCESSING"}:
                if lead.attempt_count >= settings.retry_max_attempts:
                    transition(db, lead, "MANUAL_REVIEW", result="warning")
                else:
                    transition(db, lead, "RETRY_SCHEDULED", result="warning")
                    delay = retry_delay_seconds(lead, max(1, lead.attempt_count))
                    next_at = current + timedelta(seconds=delay)
                    if outbox is None:
                        outbox = Outbox(
                            company_id=lead.company_id,
                            lead_id=lead.id,
                            event_key=f"lead:{lead.id}:reconcile:{uuid.uuid4().hex[:8]}",
                            status="PENDING",
                            attempts=0,
                            next_attempt_at=next_at,
                        )
                        db.add(outbox)
                    else:
                        outbox.status = "PENDING"
                        outbox.attempts = 0
                        outbox.lease_until = None
                        outbox.published_at = None
                        outbox.next_attempt_at = next_at
                        outbox.last_error = "missing_observed"
                    record_event(
                        db,
                        company_id=lead.company_id,
                        event_type="reconciliation.safe_retry_scheduled",
                        trace_id=lead.trace_id,
                        lead_id=lead.id,
                        result="warning",
                    )
        else:
            lead.verification_status = "pending"
    else:
        lead.verification_status = "unavailable"
        record_event(
            db,
            company_id=lead.company_id,
            event_type="verification.unavailable",
            trace_id=lead.trace_id,
            lead_id=lead.id,
            result="warning",
            details={"kind": result.kind},
        )
    return result


def manual_retry(
    db: Session,
    lead: Lead,
    *,
    verify_first: bool = True,
    adapter_factory: AdapterFactory = build_adapter,
) -> str:
    eligible = {"FAILED", "RETRY_SCHEDULED", "UNKNOWN", "MANUAL_REVIEW", "VERIFYING", "ACCEPTED_BY_CRM"}
    if lead.status not in eligible:
        raise PreconditionFailed(f"lead in status {lead.status} is not eligible for retry")
    if verify_first and lead.status in {"UNKNOWN", "VERIFYING", "ACCEPTED_BY_CRM", "MANUAL_REVIEW"}:
        result = verify_lead(db, lead, adapter_factory=adapter_factory)
        # ``verify_lead`` may have transitioned the lead in this transaction;
        # flush instead of refreshing, which would discard the new state.
        db.flush()
        if result.kind == VERIFIED:
            return "DELIVERED"
        if result.kind == MISSING and lead.status == "UNKNOWN":
            raise PreconditionFailed(
                "first reconciliation found no record, but visibility delay cannot be excluded; "
                "repeat verification later or make an explicit manual decision",
                code="retry_needs_second_check",
            )
        if result.kind not in {MISSING, CREATED, FOUND}:
            raise PreconditionFailed(
                "reconciliation did not prove that a repeat is safe; manual review required",
                code="retry_not_safe",
            )
    outbox = db.scalar(sa.select(Outbox).where(Outbox.lead_id == lead.id))
    if outbox is None:
        outbox = Outbox(
            company_id=lead.company_id,
            lead_id=lead.id,
            event_key=f"lead:{lead.id}:manual:{uuid.uuid4().hex[:8]}",
            status="PENDING",
            attempts=0,
            next_attempt_at=get_clock().now(),
        )
        db.add(outbox)
    else:
        outbox.status = "PENDING"
        outbox.attempts = 0
        outbox.lease_until = None
        outbox.published_at = None
        outbox.next_attempt_at = get_clock().now()
        outbox.last_error = None
    if lead.status != "RETRY_SCHEDULED":
        transition(db, lead, "RETRY_SCHEDULED", details={"manual": True})
    record_event(
        db,
        company_id=lead.company_id,
        event_type="delivery.manual_retry",
        trace_id=lead.trace_id,
        lead_id=lead.id,
        result="ok",
        details={"previous_status": lead.status},
    )
    return "RETRY_SCHEDULED"


def check_integration(
    db: Session, integration: Integration, *, adapter_factory: AdapterFactory = build_adapter
) -> CRMResult:
    adapter = adapter_factory(integration)
    try:
        result = adapter.check_connection()
    finally:
        with contextlib.suppress(Exception):  # pragma: no cover
            adapter.close()
    now = get_clock().now()
    integration.last_check_at = now
    integration.last_check_status = result.kind
    integration.last_check_details = result.safe_response
    from app.db.models import Check

    db.add(
        Check(
            company_id=integration.company_id,
            integration_id=integration.id,
            check_type="integration_connection",
            checked_at=now,
            status="OK" if result.ok else "FAIL",
            duration_ms=None,
            details={"kind": result.kind, "detail": result.detail[:200]},
        )
    )
    return result
