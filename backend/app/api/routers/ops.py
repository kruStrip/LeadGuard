"""Operational API: sources, integrations, incidents, monitoring, analytics, documents, AI, demo."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta
from urllib.parse import quote

import sqlalchemy as sa
from fastapi import APIRouter, Depends, File, Query, Request, UploadFile
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.adapters.secrets import get_secret_store
from app.api.deps import client_ip, csrf_checked_auth
from app.api.schemas import (
    AgentAsk,
    DemoFault,
    DemoGenerate,
    DocumentReject,
    IncidentAction,
    IntegrationCreate,
    SourceCreate,
)
from app.api.serializers import (
    audit_json,
    check_json,
    diagnostic_json,
    document_json,
    incident_json,
    notification_json,
    source_json,
)
from app.core.clock import get_clock
from app.core.config import get_settings
from app.core.errors import PreconditionFailed, ValidationFailed
from app.core.security import sign_ingest
from app.db.db import get_db
from app.db.models import (
    AuditLog,
    Company,
    Document,
    Incident,
    Lead,
    User,
)
from app.modules.agents import service as agents_service
from app.modules.analytics import service as analytics_service
from app.modules.audit.service import audit
from app.modules.delivery.service import check_integration, manual_retry
from app.modules.demo import service as demo_service
from app.modules.documents import service as documents
from app.modules.identity.auth import AuthContext
from app.modules.incidents import service as incidents
from app.modules.ingestion.service import ingest_event
from app.modules.monitoring import service as monitoring
from app.modules.notifications.service import mark_read, unread_notifications
from app.modules.sources.service import (
    create_integration,
    create_source,
    get_integration,
    get_source,
    list_integrations,
    list_sources,
    rotate_source_secret,
)

api = APIRouter(prefix="/api/v1")


# Sources -------------------------------------------------------------------
@api.get("/sources", tags=["sources"])
def sources(
    auth: AuthContext = Depends(csrf_checked_auth), db: Session = Depends(get_db)
) -> dict:
    auth.principal.require("sources.read")
    items = list_sources(db, auth.require_company())
    return {"items": [source_json(source) for source in items]}


@api.post("/sources", tags=["sources"])
def source_create(
    payload: SourceCreate,
    request: Request,
    auth: AuthContext = Depends(csrf_checked_auth),
    db: Session = Depends(get_db),
) -> dict:
    auth.principal.require("sources.write")
    source, secret = create_source(
        db,
        company_id=auth.require_company(),
        name=payload.name,
        type_=payload.type,
        config=payload.config,
    )
    audit(
        db,
        action="source.created",
        company_id=auth.require_company(),
        actor_id=auth.user.id,
        target_type="source",
        target_id=source.id,
        details={"name": source.name, "type": source.type},
        ip=client_ip(request),
    )
    db.commit()
    return {"source": source_json(source, reveal_secret=secret)}


@api.post("/sources/{source_id}/rotate-secret", tags=["sources"])
def source_rotate(
    source_id: uuid.UUID,
    auth: AuthContext = Depends(csrf_checked_auth),
    db: Session = Depends(get_db),
) -> dict:
    auth.principal.require("sources.write")
    source = get_source(db, auth.require_company(), source_id)
    secret = rotate_source_secret(db, source)
    audit(
        db,
        action="source.secret_rotated",
        company_id=auth.require_company(),
        actor_id=auth.user.id,
        target_type="source",
        target_id=source.id,
    )
    db.commit()
    return {"ok": True, "secret": secret, "source": source_json(source)}


@api.post("/sources/{source_id}/test", tags=["sources"])
def source_test(
    source_id: uuid.UUID,
    auth: AuthContext = Depends(csrf_checked_auth),
    db: Session = Depends(get_db),
) -> dict:
    auth.principal.require("sources.write")
    source = get_source(db, auth.require_company(), source_id)
    secret = get_secret_store().resolve(source.secret_ref)
    now = get_clock().now()
    body = json.dumps(
        {
            "source_event_id": f"test-{uuid.uuid4().hex}",
            "occurred_at": now.isoformat(),
            "payload": {
                "name": "Тестовая заявка LeadGuard",
                "email": "test@example.invalid",
                "comment": "Проверка подключения источника; синтетические данные.",
                "synthetic": True,
            },
        },
        separators=(",", ":"),
    ).encode()
    timestamp = str(int(now.timestamp()))
    result = ingest_event(
        db,
        source=source,
        body=body,
        timestamp=timestamp,
        signature=sign_ingest(secret, timestamp, body),
    )
    audit(
        db,
        action="source.tested",
        company_id=auth.require_company(),
        actor_id=auth.user.id,
        target_type="source",
        target_id=source.id,
        details={"outcome": result.outcome},
    )
    db.commit()
    return {"ok": True, "outcome": result.outcome, "lead_id": str(result.lead_id)}


# Integrations --------------------------------------------------------------
@api.get("/integrations", tags=["integrations"])
def integrations(
    auth: AuthContext = Depends(csrf_checked_auth), db: Session = Depends(get_db)
) -> dict:
    auth.principal.require("integrations.read")
    items = list_integrations(db, auth.require_company())
    return {
        "items": [
            {
                "id": str(item.id),
                "name": item.name,
                "crm_type": item.crm_type,
                "source_id": str(item.source_id),
                "status": item.status,
                "last_check_at": item.last_check_at.isoformat() if item.last_check_at else None,
                "last_check_status": item.last_check_status,
                "last_check_details": item.last_check_details,
                "mapping": item.mapping,
            }
            for item in items
        ]
    }


@api.post("/integrations", tags=["integrations"])
def integration_create(
    payload: IntegrationCreate,
    request: Request,
    auth: AuthContext = Depends(csrf_checked_auth),
    db: Session = Depends(get_db),
) -> dict:
    auth.principal.require("integrations.write")
    integration = create_integration(
        db,
        company_id=auth.require_company(),
        source_id=payload.source_id,
        name=payload.name,
        crm_type=payload.crm_type,
        mapping=payload.mapping,
        config=payload.config,
    )
    audit(
        db,
        action="integration.created",
        company_id=auth.require_company(),
        actor_id=auth.user.id,
        target_type="integration",
        target_id=integration.id,
        details={"crm_type": integration.crm_type},
        ip=client_ip(request),
    )
    db.commit()
    return {"ok": True, "id": str(integration.id)}


@api.post("/integrations/{integration_id}/test", tags=["integrations"])
def integration_test(
    integration_id: uuid.UUID,
    auth: AuthContext = Depends(csrf_checked_auth),
    db: Session = Depends(get_db),
) -> dict:
    auth.principal.require("integrations.write")
    integration = get_integration(db, auth.require_company(), integration_id)
    result = check_integration(db, integration)
    audit(
        db,
        action="integration.tested",
        company_id=auth.require_company(),
        actor_id=auth.user.id,
        target_type="integration",
        target_id=integration.id,
        result="success" if result.ok else "error",
        details={"kind": result.kind},
    )
    db.commit()
    return {
        "ok": result.ok,
        "kind": result.kind,
        "detail": result.detail,
        "safe_response": result.safe_response,
    }


# Incidents -----------------------------------------------------------------
@api.get("/incidents", tags=["incidents"])
def incident_list(
    status: str | None = None,
    severity: str | None = None,
    limit: int = Query(100, ge=1, le=200),
    auth: AuthContext = Depends(csrf_checked_auth),
    db: Session = Depends(get_db),
) -> dict:
    auth.principal.require("incidents.read")
    items = incidents.list_incidents(
        db, auth.require_company(), status=status, severity=severity, limit=limit
    )
    return {"items": [incident_json(item) for item in items]}


@api.get("/incidents/{incident_id}", tags=["incidents"])
def incident_detail(
    incident_id: uuid.UUID,
    auth: AuthContext = Depends(csrf_checked_auth),
    db: Session = Depends(get_db),
) -> dict:
    auth.principal.require("incidents.read")
    company_id = auth.require_company()
    incident = incidents.get_incident(db, company_id, incident_id)
    diagnostics = incidents.latest_diagnostics(db, company_id, incident_id)
    leads = incidents.incident_leads(db, company_id, incident_id)
    return {
        "incident": incident_json(incident, include_diagnostics=diagnostics),
        "affected_leads": [
            {
                "id": str(lead.id),
                "trace_id": lead.trace_id,
                "status": lead.status,
                "failure_code": lead.failure_code,
                "received_at": lead.received_at.isoformat(),
            }
            for lead in leads
        ],
    }


@api.get("/incidents/{incident_id}/diagnostics", tags=["incidents"])
def incident_diagnostics(
    incident_id: uuid.UUID,
    auth: AuthContext = Depends(csrf_checked_auth),
    db: Session = Depends(get_db),
) -> dict:
    auth.principal.require("incidents.read")
    company_id = auth.require_company()
    incidents.get_incident(db, company_id, incident_id)
    return {
        "items": [
            diagnostic_json(diag)
            for diag in incidents.latest_diagnostics(db, company_id, incident_id)
        ]
    }


@api.post("/incidents/{incident_id}/actions", tags=["incidents"])
def incident_action(
    incident_id: uuid.UUID,
    payload: IncidentAction,
    request: Request,
    auth: AuthContext = Depends(csrf_checked_auth),
    db: Session = Depends(get_db),
) -> dict:
    company_id = auth.require_company()
    incident = incidents.get_incident(db, company_id, incident_id)
    if payload.action == "status":
        auth.principal.require("incidents.write")
        if payload.status is None:
            raise ValidationFailed("status is required for the status action")
        incidents.change_status(
            db, incident, status=payload.status, actor_id=auth.user.id, note=payload.note
        )
        audit(
            db,
            action="incident.status_changed",
            company_id=company_id,
            actor_id=auth.user.id,
            target_type="incident",
            target_id=incident.id,
            details={"status": payload.status, "note": payload.note[:200]},
            ip=client_ip(request),
        )
        db.commit()
        return {"ok": True, "status": incident.status}
    auth.principal.require("incidents.retry")
    leads = incidents.incident_leads(db, company_id, incident_id, limit=payload.max_leads)
    scheduled, blocked = 0, 0
    for lead in leads:
        if lead.status not in {"FAILED", "RETRY_SCHEDULED", "UNKNOWN", "MANUAL_REVIEW"}:
            continue
        try:
            manual_retry(db, lead, verify_first=True)
            scheduled += 1
        except Exception:
            blocked += 1
    audit(
        db,
        action="incident.retry_affected",
        company_id=company_id,
        actor_id=auth.user.id,
        target_type="incident",
        target_id=incident.id,
        details={"scheduled": scheduled, "blocked": blocked},
        ip=client_ip(request),
    )
    db.commit()
    return {"ok": True, "scheduled": scheduled, "blocked": blocked}


# Monitoring ----------------------------------------------------------------
@api.get("/monitoring/status", tags=["monitoring"])
def monitoring_status(
    auth: AuthContext = Depends(csrf_checked_auth), db: Session = Depends(get_db)
) -> dict:
    auth.principal.require("monitoring.read")
    return monitoring.overview(db, auth.require_company())


@api.post("/monitoring/run", tags=["monitoring"])
def monitoring_run(
    auth: AuthContext = Depends(csrf_checked_auth), db: Session = Depends(get_db)
) -> dict:
    auth.principal.require("monitoring.read")
    checks = monitoring.run_platform_checks(db)
    db.commit()
    return {"ok": True, "checks": [check_json(check) for check in checks]}


@api.get("/monitoring/history", tags=["monitoring"])
def monitoring_history(
    check_type: str | None = None,
    limit: int = Query(100, ge=1, le=500),
    auth: AuthContext = Depends(csrf_checked_auth),
    db: Session = Depends(get_db),
) -> dict:
    auth.principal.require("monitoring.read")
    return {"items": [check_json(c) for c in monitoring.history(db, check_type, limit)]}


# Analytics -----------------------------------------------------------------
def _period(days: int) -> tuple[datetime, datetime]:
    until = get_clock().now()
    return until - timedelta(days=days), until


@api.get("/analytics/summary", tags=["analytics"])
def analytics_summary(
    days: int = Query(7, ge=1, le=90),
    auth: AuthContext = Depends(csrf_checked_auth),
    db: Session = Depends(get_db),
) -> dict:
    auth.principal.require("analytics.read")
    since, until = _period(days)
    return analytics_service.summary(db, auth.require_company(), since, until).as_dict()


@api.get("/analytics/series", tags=["analytics"])
def analytics_series(
    days: int = Query(14, ge=1, le=90),
    auth: AuthContext = Depends(csrf_checked_auth),
    db: Session = Depends(get_db),
) -> dict:
    auth.principal.require("analytics.read")
    since, until = _period(days)
    company_id = auth.require_company()
    return {
        "series": analytics_service.daily_series(db, company_id, since, until),
        "errors": analytics_service.error_breakdown(db, company_id, since),
        "sources": analytics_service.source_breakdown(db, company_id, since, until),
    }


@api.get("/analytics/quality", tags=["analytics"])
def analytics_quality(
    days: int = Query(7, ge=1, le=90),
    auth: AuthContext = Depends(csrf_checked_auth),
    db: Session = Depends(get_db),
) -> dict:
    auth.principal.require("analytics.read")
    since, _ = _period(days)
    return analytics_service.quality_report(db, auth.require_company(), since)


@api.get("/analytics/security", tags=["analytics"])
def analytics_security(
    days: int = Query(30, ge=1, le=90),
    auth: AuthContext = Depends(csrf_checked_auth),
    db: Session = Depends(get_db),
) -> dict:
    auth.principal.require("audit.read")
    since, _ = _period(days)
    return analytics_service.security_summary(db, auth.require_company(), since)


# Documents -----------------------------------------------------------------
@api.get("/documents", tags=["documents"])
def documents_list(
    status: str | None = None,
    auth: AuthContext = Depends(csrf_checked_auth),
    db: Session = Depends(get_db),
) -> dict:
    auth.principal.require("documents.read")
    company_id = auth.require_company()
    return {
        "items": [document_json(d) for d in documents.list_documents(db, company_id, status=status)],
        "stats": documents.stats(db, company_id),
    }


@api.post("/documents", tags=["documents"])
async def document_upload(
    file: UploadFile = File(...),
    auth: AuthContext = Depends(csrf_checked_auth),
    db: Session = Depends(get_db),
) -> dict:
    auth.principal.require("documents.write")
    limits = get_settings().storage_max_bytes
    data = await file.read(limits + 1)
    if len(data) > limits:
        raise ValidationFailed(f"Файл больше {limits // 1024 // 1024} МБ")
    doc, created = documents.upload_and_scan(
        db,
        company_id=auth.require_company(),
        user_id=auth.user.id,
        filename=file.filename or "document",
        content_type=file.content_type or "application/octet-stream",
        data=data,
    )
    audit(
        db,
        action="document.uploaded",
        company_id=auth.require_company(),
        actor_id=auth.user.id,
        target_type="document",
        target_id=doc.id,
        details={"status": doc.status, "created": created},
    )
    db.commit()
    return {"document": document_json(doc), "created": created}


@api.post("/documents/{document_id}/scan", tags=["documents"])
def document_scan(
    document_id: uuid.UUID,
    auth: AuthContext = Depends(csrf_checked_auth),
    db: Session = Depends(get_db),
) -> dict:
    auth.principal.require("documents.write")
    doc = documents.get_document(db, auth.require_company(), document_id)
    documents.scan_document(db, doc)
    db.commit()
    return {"document": document_json(doc)}


@api.post("/documents/{document_id}/reject", tags=["documents"])
def document_reject(
    document_id: uuid.UUID,
    payload: DocumentReject,
    auth: AuthContext = Depends(csrf_checked_auth),
    db: Session = Depends(get_db),
) -> dict:
    auth.principal.require("documents.write")
    doc = documents.reject_document(
        db,
        company_id=auth.require_company(),
        document_id=document_id,
        actor_id=auth.user.id,
        reason=payload.reason,
    )
    db.commit()
    return {"document": document_json(doc)}


@api.delete("/documents/{document_id}", tags=["documents"])
def document_delete(
    document_id: uuid.UUID,
    request: Request,
    auth: AuthContext = Depends(csrf_checked_auth),
    db: Session = Depends(get_db),
) -> dict:
    auth.principal.require("documents.delete")
    doc = documents.delete_document(
        db,
        company_id=auth.require_company(),
        document_id=document_id,
        actor_id=auth.user.id,
        ip=client_ip(request),
    )
    payload = document_json(doc)
    db.commit()
    return {"deleted": True, "document": payload}


@api.get("/documents/{document_id}/download", tags=["documents"])
def document_download(
    document_id: uuid.UUID,
    request: Request,
    auth: AuthContext = Depends(csrf_checked_auth),
    db: Session = Depends(get_db),
) -> Response:
    auth.principal.require("documents.read")
    doc, data = documents.download_document(
        db,
        company_id=auth.require_company(),
        document_id=document_id,
        actor_id=auth.user.id,
        ip=client_ip(request),
    )
    db.commit()
    filename = quote(doc.original_name)
    return Response(
        content=data,
        media_type=doc.content_type,
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{filename}",
            "X-Content-SHA256": doc.sha256,
        },
    )


# Agents --------------------------------------------------------------------
@api.get("/agents", tags=["agents"])
def agent_catalog(auth: AuthContext = Depends(csrf_checked_auth)) -> dict:
    auth.principal.require("ai.use")
    return {"agents": agents_service.catalog()}


@api.post("/agents/ask", tags=["agents"])
def agent_ask(
    payload: AgentAsk,
    auth: AuthContext = Depends(csrf_checked_auth),
    db: Session = Depends(get_db),
) -> dict:
    result = agents_service.ask(
        db,
        company_id=auth.require_company(),
        user_id=auth.user.id,
        principal=auth.principal,
        agent_code=payload.agent,
        question=payload.question,
        incident_id=payload.incident_id,
        lead_id=payload.lead_id,
        trace_id=payload.trace_id,
    )
    db.commit()
    return result


@api.get("/agents/history", tags=["agents"])
def agent_history(
    agent: str | None = None,
    limit: int = Query(20, ge=1, le=50),
    auth: AuthContext = Depends(csrf_checked_auth),
    db: Session = Depends(get_db),
) -> dict:
    auth.principal.require("ai.use")
    return {"items": agents_service.history(db, auth.require_company(), agent_code=agent, limit=limit)}


# Demo lab ------------------------------------------------------------------
@api.get("/demo/scenarios", tags=["demo"])
def demo_scenarios(auth: AuthContext = Depends(csrf_checked_auth)) -> dict:
    auth.principal.require("demo.write")
    return {"scenarios": demo_service.scenarios()}


@api.post("/demo/generate", tags=["demo"])
def demo_generate(
    payload: DemoGenerate,
    request: Request,
    auth: AuthContext = Depends(csrf_checked_auth),
    db: Session = Depends(get_db),
) -> dict:
    auth.principal.require("demo.write")
    result = demo_service.generate(
        db,
        company_id=auth.require_company(),
        source_id=payload.source_id,
        count=payload.count,
        actor_id=auth.user.id,
        ip=client_ip(request),
    )
    db.commit()
    return result


@api.post("/demo/fault", tags=["demo"])
def demo_fault(
    payload: DemoFault,
    auth: AuthContext = Depends(csrf_checked_auth),
    db: Session = Depends(get_db),
) -> dict:
    auth.principal.require("demo.write")
    if not get_settings().demo_enabled:
        raise PreconditionFailed("Демо-лаборатория отключена")
    result = demo_service.set_fault(auth.require_company(), auth.user.id, payload.scenario)
    audit(
        db,
        action="demo.fault_set",
        company_id=auth.require_company(),
        actor_id=auth.user.id,
        details={"scenario": payload.scenario},
    )
    db.commit()
    return {"ok": True, "state": result}


@api.post("/demo/reset", tags=["demo"])
def demo_reset(
    auth: AuthContext = Depends(csrf_checked_auth), db: Session = Depends(get_db)
) -> dict:
    auth.principal.require("demo.write")
    result = demo_service.reset_faults(auth.require_company())
    db.commit()
    return {"ok": True, "state": result}


@api.get("/demo/state", tags=["demo"])
def demo_state(auth: AuthContext = Depends(csrf_checked_auth)) -> dict:
    auth.principal.require("demo.write")
    return demo_service.emulator_state()


# Audit / notifications / admin --------------------------------------------
@api.get("/audit", tags=["audit"])
def audit_list(
    limit: int = Query(100, ge=1, le=500),
    action: str | None = None,
    auth: AuthContext = Depends(csrf_checked_auth),
    db: Session = Depends(get_db),
) -> dict:
    auth.principal.require("audit.read")
    stmt = sa.select(AuditLog).where(AuditLog.company_id == auth.require_company())
    if action:
        stmt = stmt.where(AuditLog.action == action)
    rows = list(db.scalars(stmt.order_by(AuditLog.occurred_at.desc()).limit(limit)))
    return {"items": [audit_json(row) for row in rows]}


@api.get("/notifications", tags=["notifications"])
def notifications(
    auth: AuthContext = Depends(csrf_checked_auth), db: Session = Depends(get_db)
) -> dict:
    items = unread_notifications(db, auth.require_company())
    return {"items": [notification_json(item) for item in items]}


@api.post("/notifications/{notification_id}/read", tags=["notifications"])
def notification_read(
    notification_id: uuid.UUID,
    auth: AuthContext = Depends(csrf_checked_auth),
    db: Session = Depends(get_db),
) -> dict:
    ok = mark_read(db, auth.require_company(), notification_id)
    db.commit()
    return {"ok": ok}


@api.get("/admin/overview", tags=["admin"])
def admin_overview(
    auth: AuthContext = Depends(csrf_checked_auth), db: Session = Depends(get_db)
) -> dict:
    auth.principal.require("platform.admin")
    counts = {
        "companies": int(db.scalar(sa.select(sa.func.count(Company.id))) or 0),
        "users": int(db.scalar(sa.select(sa.func.count(User.id))) or 0),
        "leads": int(db.scalar(sa.select(sa.func.count(Lead.id))) or 0),
        "incidents_open": int(
            db.scalar(
                sa.select(sa.func.count(Incident.id)).where(
                    Incident.status.in_(("OPEN", "INVESTIGATING", "MITIGATED"))
                )
            )
            or 0
        ),
        "documents": int(db.scalar(sa.select(sa.func.count(Document.id))) or 0),
    }
    checks = monitoring.history(db, limit=10)
    return {
        "metadata": {
            "app_env": get_settings().app_env,
            "version": get_settings().app_version,
            "queue_backend": get_settings().queue_backend,
            "storage_backend": get_settings().storage_backend,
            "ai_backend": get_settings().ai_backend,
            "demo_enabled": get_settings().demo_enabled,
        },
        "counts": counts,
        "latest_checks": [check_json(c) for c in checks],
        "privacy_note": "Админка не показывает payload заявок и секреты.",
    }
