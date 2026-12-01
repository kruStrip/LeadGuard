"""Lead queries with tenant scope, stable pagination and filters."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.core.errors import NotFound
from app.db.models import DeliveryAttempt, Event, Incident, IncidentLead, Integration, Lead

PAGE_SIZE_MAX = 100


@dataclass
class LeadFilters:
    status: str | None = None
    statuses: tuple[str, ...] | None = None
    source_id: uuid.UUID | None = None
    integration_id: uuid.UUID | None = None
    search: str | None = None
    date_from: datetime | None = None
    date_to: datetime | None = None
    limit: int = 25
    offset: int = 0


def _base_query(company_id: uuid.UUID):
    return sa.select(Lead).where(Lead.company_id == company_id)


def list_leads(db: Session, company_id: uuid.UUID, filters: LeadFilters) -> tuple[list[Lead], int]:
    limit = max(1, min(filters.limit, PAGE_SIZE_MAX))
    stmt = _base_query(company_id)
    if filters.status:
        stmt = stmt.where(Lead.status == filters.status)
    if filters.statuses:
        stmt = stmt.where(Lead.status.in_(filters.statuses))
    if filters.integration_id:
        stmt = stmt.where(Lead.integration_id == filters.integration_id)
    if filters.source_id:
        stmt = stmt.join(Integration, Integration.id == Lead.integration_id).where(
            Integration.source_id == filters.source_id
        )
    if filters.date_from:
        stmt = stmt.where(Lead.received_at >= filters.date_from)
    if filters.date_to:
        stmt = stmt.where(Lead.received_at <= filters.date_to)
    if filters.search:
        term = f"%{filters.search.strip()[:80]}%"
        stmt = stmt.where(
            sa.or_(
                sa.cast(Lead.id, sa.String).ilike(term),
                Lead.trace_id.ilike(term),
                Lead.source_event_id.ilike(term),
                Lead.crm_id.ilike(term),
            )
        )
    total = int(db.scalar(sa.select(sa.func.count()).select_from(stmt.subquery())) or 0)
    stmt = stmt.order_by(Lead.received_at.desc(), Lead.id.desc()).limit(limit).offset(filters.offset)
    return list(db.scalars(stmt)), total


def get_lead(db: Session, company_id: uuid.UUID, lead_id: uuid.UUID) -> Lead:
    lead = db.scalar(sa.select(Lead).where(Lead.company_id == company_id, Lead.id == lead_id))
    if not lead:
        raise NotFound("lead not found")
    return lead


def get_lead_by_trace(db: Session, company_id: uuid.UUID, trace_id: str) -> Lead | None:
    return db.scalar(sa.select(Lead).where(Lead.company_id == company_id, Lead.trace_id == trace_id))


def lead_events(db: Session, company_id: uuid.UUID, lead_id: uuid.UUID, limit: int = 200) -> list[Event]:
    return list(
        db.scalars(
            sa.select(Event)
            .where(Event.company_id == company_id, Event.lead_id == lead_id)
            .order_by(Event.observed_at, Event.id)
            .limit(limit)
        )
    )


def lead_attempts(db: Session, company_id: uuid.UUID, lead_id: uuid.UUID) -> list[DeliveryAttempt]:
    return list(
        db.scalars(
            sa.select(DeliveryAttempt)
            .where(DeliveryAttempt.company_id == company_id, DeliveryAttempt.lead_id == lead_id)
            .order_by(DeliveryAttempt.attempt_no)
        )
    )


def lead_incidents(db: Session, company_id: uuid.UUID, lead_id: uuid.UUID) -> list[Incident]:
    return list(
        db.scalars(
            sa.select(Incident)
            .join(IncidentLead, IncidentLead.incident_id == Incident.id)
            .where(IncidentLead.company_id == company_id, IncidentLead.lead_id == lead_id)
            .order_by(Incident.opened_at.desc())
        )
    )


def lead_timeline(db: Session, company_id: uuid.UUID, lead_id: uuid.UUID) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for event in lead_events(db, company_id, lead_id):
        items.append(
            {
                "kind": "event",
                "at": event.observed_at,
                "title": event.event_type,
                "result": event.result,
                "component": event.component,
                "details": event.safe_details,
            }
        )
    for attempt in lead_attempts(db, company_id, lead_id):
        items.append(
            {
                "kind": "attempt",
                "at": attempt.started_at,
                "title": f"Попытка №{attempt.attempt_no}: {attempt.outcome}",
                "result": attempt.outcome,
                "component": "delivery",
                "details": {
                    "http_code": attempt.http_code,
                    "error_code": attempt.error_code,
                    "duration_ms": attempt.duration_ms,
                    "response": attempt.safe_response,
                },
            }
        )
    items.sort(key=lambda i: i["at"])
    return items
