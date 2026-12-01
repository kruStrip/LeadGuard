"""Append-only domain event journal."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.core.clock import get_clock
from app.core.security import scrub
from app.db.models import Event


def record_event(
    db: Session,
    *,
    company_id: uuid.UUID | None,
    event_type: str,
    trace_id: str | None = None,
    lead_id: uuid.UUID | None = None,
    incident_id: uuid.UUID | None = None,
    component: str = "api",
    result: str = "info",
    duration_ms: int | None = None,
    details: dict[str, Any] | None = None,
) -> Event:
    event = Event(
        company_id=company_id,
        lead_id=lead_id,
        incident_id=incident_id,
        trace_id=trace_id,
        event_type=event_type,
        component=component,
        observed_at=get_clock().now(),
        duration_ms=duration_ms,
        result=result,
        safe_details=scrub(details or {}),
    )
    db.add(event)
    return event
