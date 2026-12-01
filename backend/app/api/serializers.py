"""Safe API serializers: tenant data only, payload masked for metadata roles."""

from __future__ import annotations

from typing import Any

from app.api.schemas import iso
from app.db.models import (
    AuditLog,
    Check,
    DeliveryAttempt,
    Diagnostic,
    Document,
    Incident,
    Lead,
    Notification,
    Source,
)
from app.modules.identity.permissions import Principal


def lead_json(lead: Lead, principal: Principal, *, detail: bool = False) -> dict[str, Any]:
    view: dict[str, Any] = {
        "id": str(lead.id),
        "trace_id": lead.trace_id,
        "status": lead.status,
        "source_event_id": lead.source_event_id,
        "integration_id": str(lead.integration_id),
        "occurred_at": iso(lead.occurred_at),
        "received_at": iso(lead.received_at),
        "delivered_at": iso(lead.delivered_at),
        "last_verified_at": iso(lead.last_verified_at),
        "verification_status": lead.verification_status,
        "crm_id": lead.crm_id,
        "failure_code": lead.failure_code,
        "failure_reason": lead.failure_reason,
        "attempt_count": lead.attempt_count,
        "version": lead.version,
    }
    if principal.can_view_payload:
        view["payload"] = lead.payload
    else:
        view["payload"] = None
        view["payload_fields"] = sorted((lead.payload or {}).keys())
    if detail:
        view["crm_link"] = lead.crm_link
    return view


def attempt_json(attempt: DeliveryAttempt) -> dict[str, Any]:
    return {
        "attempt_no": attempt.attempt_no,
        "started_at": iso(attempt.started_at),
        "ended_at": iso(attempt.ended_at),
        "http_code": attempt.http_code,
        "outcome": attempt.outcome,
        "error_code": attempt.error_code,
        "safe_response": attempt.safe_response,
        "crm_id": attempt.crm_id,
        "duration_ms": attempt.duration_ms,
    }


def diagnostic_json(diag: Diagnostic) -> dict[str, Any]:
    return {
        "id": str(diag.id),
        "category": diag.category,
        "confidence": diag.confidence,
        "facts": diag.facts,
        "hypotheses": diag.hypotheses,
        "unknowns": diag.unknowns,
        "recommendation": diag.recommendation,
        "ruleset_version": diag.ruleset_version,
        "created_at": iso(diag.created_at),
    }


def incident_json(
    incident: Incident, *, include_diagnostics: list[Diagnostic] | None = None
) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": str(incident.id),
        "title": incident.title,
        "category": incident.category,
        "severity": incident.severity,
        "status": incident.status,
        "opened_at": iso(incident.opened_at),
        "last_seen_at": iso(incident.last_seen_at),
        "closed_at": iso(incident.closed_at),
        "occurrence_count": incident.occurrence_count,
        "assignee_id": str(incident.assignee_id) if incident.assignee_id else None,
        "details": incident.details or {},
    }
    if include_diagnostics is not None:
        data["diagnostics"] = [diagnostic_json(d) for d in include_diagnostics]
    return data


def source_json(source: Source, *, reveal_secret: str | None = None) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": str(source.id),
        "name": source.name,
        "type": source.type,
        "status": source.status,
        "active": source.status == "ACTIVE",
        "last_seen_at": iso(source.last_seen_at),
        "created_at": iso(source.created_at),
    }
    if reveal_secret is not None:
        data["secret"] = reveal_secret
        data["secret_notice"] = "Секрет показывается один раз; сохраните его в защищённом месте."
    return data


def document_json(doc: Document) -> dict[str, Any]:
    return {
        "id": str(doc.id),
        "original_name": doc.original_name,
        "content_type": doc.content_type,
        "size_bytes": doc.size_bytes,
        "sha256": doc.sha256,
        "status": doc.status,
        "rejection_reason": doc.rejection_reason,
        "version_id": doc.version_id,
        "created_at": iso(doc.created_at),
        "antivirus": False,
        "scan_note": "Выполнена структурная проверка; антивирусное сканирование не подключено.",
    }


def check_json(check: Check) -> dict[str, Any]:
    return {
        "check_type": check.check_type,
        "checked_at": iso(check.checked_at),
        "status": check.status,
        "evidence_ref": check.evidence_ref,
        "duration_ms": check.duration_ms,
        "details": check.details,
    }


def audit_json(entry: AuditLog) -> dict[str, Any]:
    return {
        "id": str(entry.id),
        "action": entry.action,
        "actor_type": entry.actor_type,
        "actor_id": str(entry.actor_id) if entry.actor_id else None,
        "target_type": entry.target_type,
        "target_id": entry.target_id,
        "result": entry.result,
        "occurred_at": iso(entry.occurred_at),
        "details": entry.safe_details,
        "ip": entry.ip,
    }


def notification_json(item: Notification) -> dict[str, Any]:
    return {
        "id": str(item.id),
        "title": item.title,
        "body": item.body,
        "status": item.status,
        "channel": item.channel,
        "created_at": iso(item.created_at),
        "read_at": iso(item.read_at),
        "incident_id": str(item.incident_id) if item.incident_id else None,
    }
