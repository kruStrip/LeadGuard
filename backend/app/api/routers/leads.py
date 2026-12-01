"""Lead search, detail, verification, retry and controlled export."""

from __future__ import annotations

import csv
import io
import uuid
from datetime import UTC, datetime

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.api.deps import client_ip, csrf_checked_auth
from app.api.schemas import RetryRequest, iso
from app.api.serializers import attempt_json, incident_json, lead_json
from app.core.errors import PreconditionFailed, ValidationFailed
from app.db.db import get_db
from app.db.models import Integration, Lead
from app.modules.audit.service import audit
from app.modules.delivery.service import manual_retry, verify_lead
from app.modules.identity.auth import AuthContext
from app.modules.leads.service import (
    LeadFilters,
    get_lead,
    lead_attempts,
    lead_incidents,
    lead_timeline,
    list_leads,
)

router = APIRouter(prefix="/api/v1/leads", tags=["leads"])


def _parse_dt(value: str | None, label: str) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValidationFailed(f"{label} must be ISO 8601") from exc
    return parsed.astimezone(UTC) if parsed.tzinfo else parsed.replace(tzinfo=UTC)


@router.get("")
def index(
    status: str | None = None,
    source_id: uuid.UUID | None = None,
    integration_id: uuid.UUID | None = None,
    search: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    limit: int = Query(25, ge=1, le=100),
    offset: int = Query(0, ge=0),
    auth: AuthContext = Depends(csrf_checked_auth),
    db: Session = Depends(get_db),
) -> dict:
    if not (auth.principal.has("leads.read") or auth.principal.has("leads.metadata")):
        auth.principal.require("leads.read")
    filters = LeadFilters(
        status=status,
        source_id=source_id,
        integration_id=integration_id,
        search=search,
        date_from=_parse_dt(date_from, "date_from"),
        date_to=_parse_dt(date_to, "date_to"),
        limit=limit,
        offset=offset,
    )
    leads, total = list_leads(db, auth.require_company(), filters)
    return {
        "items": [lead_json(lead, auth.principal) for lead in leads],
        "total": total,
        "limit": limit,
        "offset": offset,
        "has_more": offset + len(leads) < total,
    }


@router.get("/export.csv")
def export_csv(
    status: str | None = None,
    source_id: uuid.UUID | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    auth: AuthContext = Depends(csrf_checked_auth),
    db: Session = Depends(get_db),
) -> Response:
    auth.principal.require("reports.write")
    company_id = auth.require_company()
    stmt = sa.select(Lead).where(Lead.company_id == company_id)
    if status:
        stmt = stmt.where(Lead.status == status)
    if source_id:
        stmt = stmt.join(Integration, Integration.id == Lead.integration_id).where(
            Integration.source_id == source_id
        )
    start = _parse_dt(date_from, "date_from")
    end = _parse_dt(date_to, "date_to")
    if start:
        stmt = stmt.where(Lead.received_at >= start)
    if end:
        stmt = stmt.where(Lead.received_at <= end)
    rows = list(db.scalars(stmt.order_by(Lead.received_at.desc(), Lead.id.desc()).limit(2000)))
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(
        [
            "lead_id",
            "trace_id",
            "status",
            "received_at",
            "delivered_at",
            "crm_id",
            "failure_code",
            "attempt_count",
            "verification_status",
        ]
    )
    for lead in rows:
        writer.writerow(
            [
                lead.id,
                lead.trace_id,
                lead.status,
                iso(lead.received_at),
                iso(lead.delivered_at),
                lead.crm_id or "",
                lead.failure_code or "",
                lead.attempt_count,
                lead.verification_status or "",
            ]
        )
    audit(
        db,
        action="leads.exported",
        company_id=company_id,
        actor_id=auth.user.id,
        target_type="leads",
        details={"rows": len(rows)},
    )
    db.commit()
    return Response(
        content=buffer.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="leadguard-leads.csv"'},
    )


@router.get("/{lead_id}")
def detail(
    lead_id: uuid.UUID,
    auth: AuthContext = Depends(csrf_checked_auth),
    db: Session = Depends(get_db),
) -> dict:
    principal = auth.principal
    if not (principal.has("leads.read") or principal.has("leads.metadata")):
        principal.require("leads.read")
    company_id = auth.require_company()
    lead = get_lead(db, company_id, lead_id)
    timeline = lead_timeline(db, company_id, lead_id)
    return {
        "lead": lead_json(lead, principal, detail=True),
        "timeline": [
            {
                "kind": item["kind"],
                "at": iso(item["at"]),
                "title": item["title"],
                "result": item["result"],
                "component": item["component"],
                "details": item["details"],
            }
            for item in timeline[-200:]
        ],
        "attempts": [attempt_json(a) for a in lead_attempts(db, company_id, lead_id)],
        "incidents": [incident_json(i) for i in lead_incidents(db, company_id, lead_id)],
    }


@router.post("/{lead_id}/verify")
def verify(
    lead_id: uuid.UUID,
    request: Request,
    auth: AuthContext = Depends(csrf_checked_auth),
    db: Session = Depends(get_db),
) -> dict:
    auth.principal.require("leads.verify")
    company_id = auth.require_company()
    lead = get_lead(db, company_id, lead_id)
    result = verify_lead(db, lead)
    audit(
        db,
        action="lead.verify_requested",
        company_id=company_id,
        actor_id=auth.user.id,
        target_type="lead",
        target_id=lead.id,
        details={"result": result.kind},
        ip=client_ip(request),
    )
    db.commit()
    db.refresh(lead)
    return {
        "ok": result.ok,
        "result": result.kind,
        "detail": result.detail,
        "crm_id": result.crm_id,
        "lead_status": lead.status,
        "verification_status": lead.verification_status,
        "message": (
            "Сверка подтвердила доставку"
            if result.ok
            else "Сверка не подтвердила доставку; решение зависит от полученного результата"
        ),
    }


@router.post("/{lead_id}/retry")
def retry(
    lead_id: uuid.UUID,
    payload: RetryRequest,
    request: Request,
    auth: AuthContext = Depends(csrf_checked_auth),
    db: Session = Depends(get_db),
) -> dict:
    auth.principal.require("leads.retry")
    company_id = auth.require_company()
    lead = get_lead(db, company_id, lead_id)
    try:
        outcome = manual_retry(db, lead, verify_first=payload.verify_first)
    except PreconditionFailed as exc:
        audit(
            db,
            action="lead.retry_blocked",
            company_id=company_id,
            actor_id=auth.user.id,
            target_type="lead",
            target_id=lead.id,
            result="denied",
            details={"code": exc.code, "message": exc.message},
            ip=client_ip(request),
        )
        db.commit()
        raise
    audit(
        db,
        action="lead.retry_scheduled",
        company_id=company_id,
        actor_id=auth.user.id,
        target_type="lead",
        target_id=lead.id,
        details={"outcome": outcome, "verify_first": payload.verify_first},
        ip=client_ip(request),
    )
    db.commit()
    db.refresh(lead)
    return {"ok": True, "outcome": outcome, "lead_status": lead.status}


@router.get("/{lead_id}/events")
def events(
    lead_id: uuid.UUID,
    auth: AuthContext = Depends(csrf_checked_auth),
    db: Session = Depends(get_db),
) -> dict:
    auth.principal.require("leads.read")
    company_id = auth.require_company()
    get_lead(db, company_id, lead_id)
    return {
        "events": [
            {
                "kind": item["kind"],
                "at": iso(item["at"]),
                "title": item["title"],
                "result": item["result"],
                "details": item["details"],
            }
            for item in lead_timeline(db, company_id, lead_id)
        ]
    }
