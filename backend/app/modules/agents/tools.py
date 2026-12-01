"""Read-only, tenant-scoped tools exposed to AI agents.

Every tool is a typed use case, not free SQL.  Tenant identity comes from the
server session; the model can only pass validated scalar arguments.  Each call
is checked against the *current user's* permissions and audited.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.core.clock import ensure_utc, get_clock
from app.core.errors import Forbidden, ValidationFailed
from app.db.models import (
    AuditLog,
    DeliveryAttempt,
    Diagnostic,
    Event,
    Incident,
    Lead,
)
from app.modules.analytics import service as analytics
from app.modules.audit.service import audit
from app.modules.identity.permissions import Principal
from app.modules.incidents.service import incident_leads
from app.modules.monitoring import service as monitoring


@dataclass(frozen=True)
class ToolSpec:
    name: str
    label: str
    permission: str
    description: str
    handler: Callable[..., dict[str, Any]]


def _days(value: Any, *, default: int = 7, maximum: int = 90) -> int:
    if value is None:
        return default
    try:
        days = int(value)
    except (TypeError, ValueError) as exc:
        raise ValidationFailed("days must be an integer") from exc
    if days < 1 or days > maximum:
        raise ValidationFailed(f"days must be between 1 and {maximum}")
    return days


def _limit(value: Any, *, default: int = 20, maximum: int = 100) -> int:
    if value is None:
        return default
    try:
        limit = int(value)
    except (TypeError, ValueError) as exc:
        raise ValidationFailed("limit must be an integer") from exc
    if limit < 1 or limit > maximum:
        raise ValidationFailed(f"limit must be between 1 and {maximum}")
    return limit


def _uuid(value: Any, label: str) -> uuid.UUID:
    try:
        return uuid.UUID(str(value))
    except (TypeError, ValueError, AttributeError) as exc:
        raise ValidationFailed(f"{label} must be a UUID") from exc


def _period(days: int):
    until = get_clock().now()
    return until - timedelta(days=days), until


def get_delivery_summary(db: Session, company_id: uuid.UUID, args: dict[str, Any]) -> dict[str, Any]:
    days = _days(args.get("days"))
    since, until = _period(days)
    summary = analytics.summary(db, company_id, since, until)
    return {
        "period_days": days,
        "summary": summary.as_dict(),
        "by_source": analytics.source_breakdown(db, company_id, since, until),
        "errors": analytics.error_breakdown(db, company_id, since, limit=8),
        "as_of": until.isoformat(),
        "sources": ["leads", "delivery_attempts", "integrations"],
        "note": (
            "«Подтверждённо доставлено» — уникальные заявки, прошедшие сверку; "
            "неизвестные исходы показаны отдельно."
        ),
    }


def get_incident_evidence(db: Session, company_id: uuid.UUID, args: dict[str, Any]) -> dict[str, Any]:
    incident_id = _uuid(args.get("incident_id"), "incident_id")
    incident = db.scalar(
        sa.select(Incident).where(Incident.company_id == company_id, Incident.id == incident_id)
    )
    if incident is None:
        return {
            "found": False,
            "incident_id": str(incident_id),
            "note": "Инцидент с таким ID не найден в текущей организации.",
        }
    diagnostics = list(
        db.scalars(
            sa.select(Diagnostic)
            .where(Diagnostic.company_id == company_id, Diagnostic.incident_id == incident_id)
            .order_by(Diagnostic.created_at.desc())
            .limit(5)
        )
    )
    lead_rows = incident_leads(db, company_id, incident_id, limit=10)
    attempts = list(
        db.scalars(
            sa.select(DeliveryAttempt)
            .where(
                DeliveryAttempt.company_id == company_id,
                DeliveryAttempt.lead_id.in_([lead.id for lead in lead_rows])
                if lead_rows
                else sa.false(),
            )
            .order_by(DeliveryAttempt.started_at.desc())
            .limit(20)
        )
    )
    return {
        "found": True,
        "incident": {
            "id": str(incident.id),
            "title": incident.title,
            "category": incident.category,
            "severity": incident.severity,
            "status": incident.status,
            "occurrence_count": incident.occurrence_count,
            "opened_at": ensure_utc(incident.opened_at).isoformat(),
            "last_seen_at": ensure_utc(incident.last_seen_at).isoformat(),
            "details": incident.details or {},
        },
        "diagnostics": [
            {
                "category": d.category,
                "confidence": d.confidence,
                "facts": d.facts,
                "hypotheses": d.hypotheses,
                "unknowns": d.unknowns,
                "recommendation": d.recommendation,
                "created_at": ensure_utc(d.created_at).isoformat(),
            }
            for d in diagnostics
        ],
        "affected_leads": [
            {
                "id": str(lead.id),
                "trace_id": lead.trace_id,
                "status": lead.status,
                "failure_code": lead.failure_code,
                "attempt_count": lead.attempt_count,
            }
            for lead in lead_rows
        ],
        "attempts": [
            {
                "lead_id": str(a.lead_id),
                "attempt_no": a.attempt_no,
                "outcome": a.outcome,
                "http_code": a.http_code,
                "error_code": a.error_code,
                "safe_response": a.safe_response,
                "started_at": ensure_utc(a.started_at).isoformat(),
            }
            for a in attempts
        ],
        "as_of": get_clock().now().isoformat(),
        "sources": ["incidents", "diagnostics", "incident_leads", "delivery_attempts"],
    }


def get_trace_events(db: Session, company_id: uuid.UUID, args: dict[str, Any]) -> dict[str, Any]:
    trace_id = args.get("trace_id")
    lead_id = args.get("lead_id")
    if not trace_id and not lead_id:
        raise ValidationFailed("trace_id or lead_id is required")
    lead: Lead | None = None
    if lead_id:
        lead = db.scalar(
            sa.select(Lead).where(
                Lead.company_id == company_id, Lead.id == _uuid(lead_id, "lead_id")
            )
        )
        if lead is None:
            return {
                "found": False,
                "note": "Заявка с таким ID не найдена в текущей организации.",
            }
        trace_id = lead.trace_id
    if not isinstance(trace_id, str) or len(trace_id) > 64:
        raise ValidationFailed("trace_id is invalid")
    events = list(
        db.scalars(
            sa.select(Event)
            .where(Event.company_id == company_id, Event.trace_id == trace_id)
            .order_by(Event.observed_at.desc())
            .limit(_limit(args.get("limit"), default=30))
        )
    )
    attempts = list(
        db.scalars(
            sa.select(DeliveryAttempt)
            .where(DeliveryAttempt.company_id == company_id, DeliveryAttempt.lead_id == lead.id)
            .order_by(DeliveryAttempt.started_at.desc())
            .limit(20)
        )
        if lead
        else []
    )
    return {
        "found": bool(events or lead),
        "trace_id": trace_id,
        "lead": (
            {
                "id": str(lead.id),
                "status": lead.status,
                "failure_code": lead.failure_code,
                "verification_status": lead.verification_status,
                "received_at": ensure_utc(lead.received_at).isoformat(),
                "attempt_count": lead.attempt_count,
            }
            if lead
            else None
        ),
        "events": [
            {
                "event_type": e.event_type,
                "component": e.component,
                "result": e.result,
                "observed_at": ensure_utc(e.observed_at).isoformat(),
                "details": e.safe_details,
            }
            for e in events
        ],
        "attempts": [
            {
                "attempt_no": a.attempt_no,
                "outcome": a.outcome,
                "http_code": a.http_code,
                "error_code": a.error_code,
                "safe_response": a.safe_response,
            }
            for a in attempts
        ],
        "as_of": get_clock().now().isoformat(),
        "sources": ["events", "delivery_attempts"],
    }


def get_monitoring_status(db: Session, company_id: uuid.UUID, args: dict[str, Any]) -> dict[str, Any]:
    overview = monitoring.overview(db, company_id)
    return {
        **overview,
        "sources": ["checks", "worker_heartbeats", "incidents"],
        "note": "Состояние UNKNOWN означает отсутствие свежего сигнала, а не норму.",
    }


def get_quality_report(db: Session, company_id: uuid.UUID, args: dict[str, Any]) -> dict[str, Any]:
    days = _days(args.get("days"))
    since, until = _period(days)
    report = analytics.quality_report(db, company_id, since)
    return {
        "period_days": days,
        "report": report,
        "as_of": until.isoformat(),
        "sources": ["leads", "source_events", "events", "delivery_attempts"],
    }


def get_security_summary(db: Session, company_id: uuid.UUID, args: dict[str, Any]) -> dict[str, Any]:
    days = _days(args.get("days"))
    since, until = _period(days)
    summary = analytics.security_summary(db, company_id, since)
    denied = list(
        db.scalars(
            sa.select(AuditLog)
            .where(
                AuditLog.company_id == company_id,
                AuditLog.occurred_at >= since,
                AuditLog.result.in_(("denied", "error")),
            )
            .order_by(AuditLog.occurred_at.desc())
            .limit(10)
        )
    )
    return {
        "period_days": days,
        "summary": summary,
        "recent_denied": [
            {
                "action": row.action,
                "result": row.result,
                "actor_type": row.actor_type,
                "occurred_at": ensure_utc(row.occurred_at).isoformat(),
                "details": row.safe_details,
            }
            for row in denied
        ],
        "as_of": until.isoformat(),
        "sources": ["audit_logs"],
        "note": "Payload и секреты в события ИБ не включаются.",
    }


def get_executive_report(db: Session, company_id: uuid.UUID, args: dict[str, Any]) -> dict[str, Any]:
    days = _days(args.get("days"))
    since, until = _period(days)
    summary = analytics.summary(db, company_id, since, until)
    open_incidents = int(
        db.scalar(
            sa.select(sa.func.count(Incident.id)).where(
                Incident.company_id == company_id,
                Incident.status.in_(("OPEN", "INVESTIGATING", "MITIGATED")),
            )
        )
        or 0
    )
    monitoring_counts = monitoring.overview(db, company_id)["counts"]
    return {
        "period_days": days,
        "delivery": summary.as_dict(),
        "open_incidents": open_incidents,
        "monitoring": monitoring_counts,
        "quality": analytics.quality_report(db, company_id, since),
        "as_of": until.isoformat(),
        "sources": ["leads", "incidents", "checks", "source_events"],
        "note": (
            "Денежная оценка показывается только как рекламные расходы под риском "
            "при заданном CPL и не является фактическим убытком."
        ),
    }


TOOLS: dict[str, ToolSpec] = {
    spec.name: spec
    for spec in (
        ToolSpec(
            "get_delivery_summary",
            "Сводка доставки",
            "leads.aggregate",
            "Агрегаты доставки за период по статусам и источникам.",
            get_delivery_summary,
        ),
        ToolSpec(
            "get_incident_evidence",
            "Доказательства инцидента",
            "incidents.read",
            "Инцидент, диагностика, затронутые заявки и безопасные ответы CRM.",
            get_incident_evidence,
        ),
        ToolSpec(
            "get_trace_events",
            "Трассировка заявки",
            "leads.read",
            "События трассировки и попытки доставки по trace_id или lead_id.",
            get_trace_events,
        ),
        ToolSpec(
            "get_monitoring_status",
            "Статус мониторинга",
            "monitoring.read",
            "Свежие проверки API, БД, очереди, worker и хранилища.",
            get_monitoring_status,
        ),
        ToolSpec(
            "get_quality_report",
            "Отчёт качества",
            "reports.read",
            "Дубли, конфликты, пропуски и несовпадения сверки.",
            get_quality_report,
        ),
        ToolSpec(
            "get_security_summary",
            "Сводка ИБ",
            "audit.read",
            "Отказы доступа и безопасные события аудита.",
            get_security_summary,
        ),
        ToolSpec(
            "get_executive_report",
            "Управленческий отчёт",
            "reports.read",
            "Сводный отчёт по доставке, инцидентам и качеству.",
            get_executive_report,
        ),
    )
}


def call_tool(
    db: Session,
    *,
    company_id: uuid.UUID,
    principal: Principal,
    actor_id: uuid.UUID | None,
    name: str,
    args: dict[str, Any] | None = None,
    run_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    spec = TOOLS.get(name)
    if spec is None:
        raise Forbidden("tool is not exposed", code="tool_not_allowed")
    if not principal.has(spec.permission):
        raise Forbidden(f"missing permission: {spec.permission}", code="forbidden")
    safe_args = dict(args or {})
    # The model may never choose a tenant or raw query; unknown keys are rejected.
    forbidden_keys = {"company_id", "tenant_id", "sql", "query", "path", "command", "url", "token"}
    if forbidden_keys & safe_args.keys():
        raise Forbidden("argument is not allowed", code="tool_argument_forbidden")
    result = spec.handler(db, company_id, safe_args)
    audit(
        db,
        action="agent.tool_called",
        company_id=company_id,
        actor_id=actor_id,
        actor_type="agent",
        target_type="agent_tool",
        target_id=name,
        details={"run_id": str(run_id) if run_id else None, "args": safe_args},
    )
    return {"tool": name, "args": safe_args, "result": result}
