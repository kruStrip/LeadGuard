"""Incident grouping, diagnostics and lifecycle."""

from __future__ import annotations

import uuid
from typing import Any

import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.core.clock import get_clock
from app.core.errors import NotFound, PreconditionFailed
from app.db.models import Diagnostic, Incident, IncidentLead, Lead
from app.modules.diagnostics.rules import CATEGORY_LABELS, Diagnosis
from app.modules.events.service import record_event

SEVERITY_BY_CATEGORY = {
    "auth_error": "SEV2",
    "access_denied": "SEV2",
    "data_mismatch": "SEV3",
    "rate_limited": "SEV3",
    "infrastructure_error": "SEV2",
    "timeout_unknown": "SEV2",
    "delivery_unconfirmed": "SEV2",
    "duplicate": "SEV3",
    "missing_observed": "SEV3",
    "source_inactivity": "SEV3",
    "unknown_root_cause": "SEV3",
}

OPEN_STATUSES = {"OPEN", "INVESTIGATING", "MITIGATED"}
PROBLEM_LEAD_STATUSES = {
    "RECEIVED",
    "QUEUED",
    "PROCESSING",
    "ACCEPTED_BY_CRM",
    "VERIFYING",
    "RETRY_SCHEDULED",
    "UNKNOWN",
    "MANUAL_REVIEW",
}


def fingerprint(integration_id: uuid.UUID | None, category: str, error_code: str | None) -> str:
    return f"{integration_id or 'platform'}:{category}:{(error_code or 'none')[:40]}"


def open_incident(
    db: Session,
    *,
    company_id: uuid.UUID | None,
    integration_id: uuid.UUID | None,
    category: str,
    error_code: str | None,
    title: str | None = None,
    lead_id: uuid.UUID | None = None,
    severity: str | None = None,
    details: dict[str, Any] | None = None,
    diagnosis: Diagnosis | None = None,
) -> Incident:
    fp = fingerprint(integration_id, category, error_code)
    now = get_clock().now()
    incident = db.scalar(
        sa.select(Incident)
        .where(Incident.company_id == company_id, Incident.fingerprint == fp)
        .with_for_update()
    )
    created = False
    if incident is None:
        incident = Incident(
            company_id=company_id,
            integration_id=integration_id,
            fingerprint=fp,
            title=(title or CATEGORY_LABELS.get(category, category))[:300],
            category=category,
            severity=severity or SEVERITY_BY_CATEGORY.get(category, "SEV3"),
            status="OPEN",
            opened_at=now,
            last_seen_at=now,
            occurrence_count=1,
            details=details or {},
        )
        db.add(incident)
        db.flush()
        created = True
    else:
        incident.last_seen_at = now
        incident.occurrence_count += 1
        if incident.status in {"RESOLVED", "CLOSED"}:
            incident.status = "OPEN"
            incident.closed_at = None
            record_event(
                db,
                company_id=company_id,
                event_type="incident.reopened",
                incident_id=incident.id,
                details={"previous_category": incident.category},
            )
        incident.details = {**(incident.details or {}), **(details or {})}
    if lead_id is not None:
        link = db.get(IncidentLead, (incident.id, lead_id))
        if link is None:
            db.add(IncidentLead(company_id=company_id, incident_id=incident.id, lead_id=lead_id))
    if diagnosis is not None:
        has_diag = db.scalar(
            sa.select(sa.func.count(Diagnostic.id)).where(
                Diagnostic.incident_id == incident.id,
                Diagnostic.lead_id == lead_id,
            )
        )
        if not has_diag:
            db.add(
                Diagnostic(
                    company_id=company_id,
                    incident_id=incident.id,
                    lead_id=lead_id,
                    category=diagnosis.category,
                    confidence=diagnosis.confidence,
                    facts=diagnosis.facts,
                    hypotheses=diagnosis.hypotheses,
                    unknowns=diagnosis.unknowns,
                    recommendation=diagnosis.recommendation,
                    event_refs=diagnosis.event_refs,
                )
            )
    if created:
        record_event(
            db,
            company_id=company_id,
            event_type="incident.opened",
            incident_id=incident.id,
            result="warning",
            details={"category": category, "severity": incident.severity},
        )
        from app.modules.notifications.service import notify_incident

        notify_incident(db, incident, kind="opened")
    return incident


def maybe_mitigate(db: Session, incident: Incident) -> bool:
    """Mark incident mitigated only when no linked lead remains problematic."""
    if incident.status not in OPEN_STATUSES:
        return False
    problematic = db.scalar(
        sa.select(sa.func.count())
        .select_from(IncidentLead)
        .join(Lead, Lead.id == IncidentLead.lead_id)
        .where(IncidentLead.incident_id == incident.id, Lead.status.in_(PROBLEM_LEAD_STATUSES))
    )
    if problematic:
        return False
    incident.status = "MITIGATED"
    record_event(
        db,
        company_id=incident.company_id,
        event_type="incident.mitigated",
        incident_id=incident.id,
        result="ok",
        details={"linked_problem_leads": 0},
    )
    from app.modules.notifications.service import notify_incident

    notify_incident(db, incident, kind="mitigated")
    return True


def list_incidents(
    db: Session,
    company_id: uuid.UUID,
    *,
    status: str | None = None,
    severity: str | None = None,
    limit: int = 100,
) -> list[Incident]:
    stmt = sa.select(Incident).where(Incident.company_id == company_id)
    if status:
        stmt = stmt.where(Incident.status == status)
    if severity:
        stmt = stmt.where(Incident.severity == severity)
    stmt = stmt.order_by(
        sa.case((Incident.status.in_(OPEN_STATUSES), 0), else_=1), Incident.last_seen_at.desc()
    ).limit(min(limit, 200))
    return list(db.scalars(stmt))


def get_incident(db: Session, company_id: uuid.UUID, incident_id: uuid.UUID) -> Incident:
    incident = db.scalar(
        sa.select(Incident).where(Incident.company_id == company_id, Incident.id == incident_id)
    )
    if not incident:
        raise NotFound("incident not found")
    return incident


def incident_leads(
    db: Session, company_id: uuid.UUID, incident_id: uuid.UUID, limit: int = 100
) -> list[Lead]:
    return list(
        db.scalars(
            sa.select(Lead)
            .join(IncidentLead, IncidentLead.lead_id == Lead.id)
            .where(IncidentLead.company_id == company_id, IncidentLead.incident_id == incident_id)
            .order_by(Lead.received_at.desc())
            .limit(limit)
        )
    )


def latest_diagnostics(
    db: Session, company_id: uuid.UUID, incident_id: uuid.UUID
) -> list[Diagnostic]:
    return list(
        db.scalars(
            sa.select(Diagnostic)
            .where(Diagnostic.company_id == company_id, Diagnostic.incident_id == incident_id)
            .order_by(Diagnostic.created_at.desc())
            .limit(20)
        )
    )


def change_status(
    db: Session,
    incident: Incident,
    *,
    status: str,
    actor_id: uuid.UUID | None,
    note: str = "",
) -> Incident:
    allowed = {
        "OPEN": {"INVESTIGATING", "MITIGATED", "RESOLVED"},
        "INVESTIGATING": {"MITIGATED", "RESOLVED", "OPEN"},
        "MITIGATED": {"RESOLVED", "OPEN", "INVESTIGATING"},
        "RESOLVED": {"CLOSED", "OPEN"},
        "CLOSED": {"OPEN"},
    }
    if status not in allowed.get(incident.status, set()):
        raise PreconditionFailed(f"transition {incident.status} -> {status} is not allowed")
    previous = incident.status
    incident.status = status
    now = get_clock().now()
    if status in {"RESOLVED", "CLOSED"}:
        incident.closed_at = now
    elif status == "OPEN":
        incident.closed_at = None
    incident.assignee_id = incident.assignee_id or actor_id
    record_event(
        db,
        company_id=incident.company_id,
        event_type="incident.status_changed",
        incident_id=incident.id,
        details={"from": previous, "to": status, "note": note[:300]},
    )
    return incident
