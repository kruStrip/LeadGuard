"""Server-rendered LeadGuard interface.

The UI deliberately uses plain HTML forms, HttpOnly session cookies and a
synchronizer CSRF token. No secrets or lead payloads are placed in URLs.
"""

from __future__ import annotations

import json
import uuid
from datetime import timedelta
from typing import Any
from urllib.parse import urlencode

import sqlalchemy as sa
from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile
from fastapi.responses import RedirectResponse, Response
from sqlalchemy.orm import Session

from app.adapters.secrets import get_secret_store
from app.api.serializers import (
    attempt_json,
    diagnostic_json,
    incident_json,
    lead_json,
    notification_json,
)
from app.core.clock import get_clock
from app.core.config import get_settings
from app.core.errors import AppError, Forbidden, NotFound, PreconditionFailed, ValidationFailed
from app.core.security import sign_ingest
from app.db.db import get_db
from app.db.models import (
    AuditLog,
    Company,
    Document,
    Incident,
    Lead,
    Membership,
    Role,
    User,
)
from app.modules.agents import service as agents_service
from app.modules.analytics import service as analytics_service
from app.modules.audit.service import audit
from app.modules.delivery.service import check_integration, manual_retry, verify_lead
from app.modules.demo import service as demo_service
from app.modules.documents import service as documents
from app.modules.identity.auth import (
    SESSION_COOKIE,
    AuthContext,
    authenticate,
    build_auth_context,
    create_session,
    issue_login_csrf,
    revoke_session,
    switch_company,
    verify_login_csrf,
)
from app.modules.identity.permissions import ROLE_LABELS
from app.modules.incidents import service as incidents
from app.modules.ingestion.service import ingest_event
from app.modules.leads.service import (
    LeadFilters,
    get_lead,
    lead_attempts,
    lead_incidents,
    lead_timeline,
    list_leads,
)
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
from app.web.deps import check_web_csrf, require_web_auth
from app.web.rendering import templates

router = APIRouter(prefix="/app", include_in_schema=False)

LOGIN_CSRF_COOKIE = "lg_login_csrf"
INCIDENT_STATUSES = ("OPEN", "INVESTIGATING", "MITIGATED", "RESOLVED", "CLOSED")


def _client_ip(request: Request) -> str | None:
    settings = get_settings()
    peer = request.client.host if request.client else None
    if peer in settings.trusted_proxies:
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded:
            return forwarded.split(",")[0].strip()[:64]
    return peer


def _unread_count(db: Session, company_id: uuid.UUID) -> int:
    return len(unread_notifications(db, company_id, limit=99))


def _base_context(
    request: Request, auth: AuthContext, *, db: Session | None = None
) -> dict[str, Any]:
    settings = get_settings()
    return {
        "request": request,
        "auth": auth,
        "user": auth.user,
        "company": auth.company,
        "role": auth.role_code,
        "role_label": ROLE_LABELS.get(auth.role_code or "", auth.role_code or ""),
        "permissions": auth.principal.permissions,
        "can_view_payload": auth.principal.can_view_payload,
        "csrf_token": auth.session.csrf_token,
        "app_env": settings.app_env,
        "app_version": settings.app_version,
        "demo_enabled": settings.demo_enabled,
        "unread_count": _unread_count(db, auth.company_id) if db and auth.company_id else 0,
    }


def _render(
    request: Request,
    auth: AuthContext,
    template: str,
    *,
    page: str,
    title: str,
    db: Session | None = None,
    status_code: int = 200,
    **context: Any,
):
    payload = _base_context(request, auth, db=db)
    payload.update({"page": page, "title": title})
    payload.update(context)
    return templates.TemplateResponse(
        request=request,
        name=template,
        context=payload,
        status_code=status_code,
    )


def _flash_redirect(path: str, *, msg: str | None = None, err: str | None = None) -> RedirectResponse:
    params: dict[str, str] = {}
    if msg:
        params["msg"] = msg[:300]
    if err:
        params["err"] = err[:300]
    separator = "&" if "?" in path else "?"
    url = f"{path}{separator}{urlencode(params)}" if params else path
    return RedirectResponse(url, status_code=303)


def _require_lead_view(auth: AuthContext) -> None:
    if not (auth.principal.has("leads.read") or auth.principal.has("leads.metadata")):
        raise Forbidden("Недостаточно прав для просмотра заявок", code="forbidden")


def _lead_filters(
    *,
    status: str | None,
    search: str | None,
    source_id: uuid.UUID | None,
    page: int,
    limit: int = 25,
) -> LeadFilters:
    return LeadFilters(
        status=status.strip().upper() if status and status.strip() else None,
        search=search.strip()[:80] if search and search.strip() else None,
        source_id=source_id,
        limit=limit,
        offset=max(0, page - 1) * limit,
    )


def _lead_maps(db: Session, company_id: uuid.UUID) -> tuple[dict[str, str], dict[str, str]]:
    sources = {str(source.id): source.name for source in list_sources(db, company_id)}
    integrations = list_integrations(db, company_id)
    integration_names = {str(item.id): item.name for item in integrations}
    integration_source_names = {
        str(item.id): sources.get(str(item.source_id), "—") for item in integrations
    }
    return integration_names, integration_source_names


# Authentication ------------------------------------------------------------
def _login_response(
    request: Request,
    *,
    error: str | None = None,
    status_code: int = 200,
    login_value: str = "",
):
    token = issue_login_csrf()
    response = templates.TemplateResponse(
        request=request,
        name="login.html",
        context={
            "request": request,
            "error": error,
            "login_value": login_value,
            "csrf_token": token,
            "app_env": get_settings().app_env,
            "app_version": get_settings().app_version,
        },
        status_code=status_code,
    )
    response.set_cookie(
        LOGIN_CSRF_COOKIE,
        token,
        max_age=3600,
        httponly=True,
        secure=get_settings().app_cookie_secure,
        samesite="lax",
        path="/app",
    )
    return response


@router.get("/login")
def login_page(request: Request):
    return _login_response(request)


@router.post("/login")
def login_submit(
    request: Request,
    login: str = Form(...),
    password: str = Form(...),
    csrf_token: str = Form(""),
    db: Session = Depends(get_db),
):
    if not verify_login_csrf(request.cookies.get(LOGIN_CSRF_COOKIE), csrf_token):
        return _login_response(
            request, error="Сессия формы истекла. Обновите страницу и повторите вход.", status_code=400
        )
    try:
        user = authenticate(db, login.strip(), password, _client_ip(request))
    except AppError as exc:
        db.commit()
        return _login_response(
            request, error=exc.message, status_code=exc.http_status, login_value=login[:80]
        )
    membership = db.scalar(
        sa.select(Membership)
        .where(Membership.user_id == user.id)
        .order_by(Membership.created_at)
        .limit(1)
    )
    raw, session = create_session(
        db,
        user,
        company_id=membership.company_id if membership else None,
        ip=_client_ip(request),
        user_agent=request.headers.get("user-agent"),
    )
    db.commit()
    auth = build_auth_context(db, session)
    if auth is None:
        raise Forbidden("Учётная запись недоступна", code="inactive_user")
    db.commit()
    response = RedirectResponse("/app", status_code=303)
    response.set_cookie(
        SESSION_COOKIE,
        raw,
        max_age=get_settings().session_ttl_minutes * 60,
        httponly=True,
        secure=get_settings().app_cookie_secure,
        samesite="lax",
        path="/",
    )
    response.delete_cookie(LOGIN_CSRF_COOKIE, path="/app")
    audit(
        db,
        action="auth.login",
        company_id=auth.company_id,
        actor_id=user.id,
        target_type="session",
        target_id=str(session.id),
        ip=_client_ip(request),
    )
    db.commit()
    return response


@router.post("/logout")
def logout_submit(
    csrf_token: str = Form(...),
    auth: AuthContext = Depends(require_web_auth),
    db: Session = Depends(get_db),
):
    check_web_csrf(auth, csrf_token)
    revoke_session(db, auth.session)
    audit(
        db,
        action="auth.logout",
        company_id=auth.company_id,
        actor_id=auth.user.id,
        target_type="session",
        target_id=str(auth.session.id),
    )
    db.commit()
    response = RedirectResponse("/app/login", status_code=303)
    response.delete_cookie(SESSION_COOKIE, path="/")
    return response


@router.post("/switch-company")
def switch_company_submit(
    company_id: uuid.UUID = Form(...),
    csrf_token: str = Form(...),
    auth: AuthContext = Depends(require_web_auth),
    db: Session = Depends(get_db),
):
    check_web_csrf(auth, csrf_token)
    try:
        switch_company(db, auth, company_id)
        db.commit()
    except AppError as exc:
        return _flash_redirect("/app", err=exc.message)
    return _flash_redirect("/app", msg="Активная компания изменена")


# Dashboard -----------------------------------------------------------------
@router.get("")
@router.get("/")
def dashboard(
    request: Request,
    auth: AuthContext = Depends(require_web_auth),
    db: Session = Depends(get_db),
):
    company_id = auth.require_company()
    summary = None
    if auth.principal.has("analytics.read"):
        until = get_clock().now()
        summary = analytics_service.summary(
            db, company_id, until - timedelta(days=7), until
        ).as_dict()
    status_counts: list[dict[str, Any]] = []
    recent_leads: list[dict[str, Any]] = []
    if auth.principal.has("leads.read") or auth.principal.has("leads.metadata"):
        rows = db.execute(
            sa.select(Lead.status, sa.func.count(Lead.id))
            .where(Lead.company_id == company_id)
            .group_by(Lead.status)
            .order_by(sa.desc(sa.func.count(Lead.id)))
        ).all()
        status_counts = [{"status": status, "count": int(count)} for status, count in rows]
        leads, _ = list_leads(
            db, company_id, LeadFilters(limit=8, offset=0)
        )
        recent_leads = [lead_json(lead, auth.principal) for lead in leads]
    open_incidents = []
    if auth.principal.has("incidents.read"):
        open_incidents = [
            incident_json(item)
            for item in incidents.list_incidents(
                db, company_id, status=None, severity=None, limit=6
            )
            if item.status in {"OPEN", "INVESTIGATING", "MITIGATED"}
        ][:6]
    monitoring_view = (
        monitoring.overview(db, company_id)
        if auth.principal.has("monitoring.read")
        else None
    )
    unread = unread_notifications(db, company_id, limit=5)
    return _render(
        request,
        auth,
        "dashboard.html",
        page="dashboard",
        title="Обзор",
        db=db,
        summary=summary,
        status_counts=status_counts,
        recent_leads=recent_leads,
        open_incidents=open_incidents,
        monitoring=monitoring_view,
        notifications=[notification_json(item) for item in unread],
    )


# Leads ---------------------------------------------------------------------
@router.get("/leads")
def leads_page(
    request: Request,
    status: str | None = None,
    search: str | None = None,
    source_id: uuid.UUID | None = None,
    page: int = Query(1, ge=1, le=10000),
    auth: AuthContext = Depends(require_web_auth),
    db: Session = Depends(get_db),
):
    _require_lead_view(auth)
    company_id = auth.require_company()
    filters = _lead_filters(
        status=status, search=search, source_id=source_id, page=page, limit=25
    )
    leads, total = list_leads(db, company_id, filters)
    integration_names, source_names = _lead_maps(db, company_id)
    source_items = list_sources(db, company_id)
    pages = max(1, (total + 24) // 25)
    return _render(
        request,
        auth,
        "leads.html",
        page="leads",
        title="Заявки",
        db=db,
        leads=[lead_json(lead, auth.principal) for lead in leads],
        total=total,
        page_number=page,
        pages=pages,
        status=status or "",
        search=search or "",
        source_id=str(source_id) if source_id else "",
        sources=source_items,
        integration_names=integration_names,
        source_names=source_names,
        has_more=page < pages,
    )


@router.get("/leads/{lead_id}")
def lead_detail_page(
    lead_id: uuid.UUID,
    request: Request,
    auth: AuthContext = Depends(require_web_auth),
    db: Session = Depends(get_db),
):
    _require_lead_view(auth)
    company_id = auth.require_company()
    try:
        lead = get_lead(db, company_id, lead_id)
    except AppError as exc:
        return _render(
            request,
            auth,
            "error.html",
            page="leads",
            title="Заявка не найдена",
            db=db,
            status=exc.http_status,
            code=exc.code,
            message="Заявка не найдена или относится к другой компании.",
        )
    timeline = lead_timeline(db, company_id, lead_id)
    attempts = [attempt_json(item) for item in lead_attempts(db, company_id, lead_id)]
    linked = [incident_json(item) for item in lead_incidents(db, company_id, lead_id)]
    integration_names, source_names = _lead_maps(db, company_id)
    lead_data = lead_json(lead, auth.principal, detail=True)
    return _render(
        request,
        auth,
        "lead_detail.html",
        page="leads",
        title=f"Заявка {lead.trace_id[:10]}",
        db=db,
        lead=lead_data,
        lead_model=lead,
        timeline=[
            {
                **item,
                "at": item["at"],
            }
            for item in reversed(timeline[-200:])
        ],
        attempts=list(reversed(attempts)),
        linked_incidents=linked,
        integration_name=integration_names.get(str(lead.integration_id), "—"),
        source_name=source_names.get(str(lead.integration_id), "—"),
    )


@router.post("/leads/{lead_id}/verify")
def lead_verify_action(
    lead_id: uuid.UUID,
    request: Request,
    csrf_token: str = Form(...),
    auth: AuthContext = Depends(require_web_auth),
    db: Session = Depends(get_db),
):
    check_web_csrf(auth, csrf_token)
    auth.principal.require("leads.verify")
    company_id = auth.require_company()
    lead = get_lead(db, company_id, lead_id)
    try:
        result = verify_lead(db, lead)
        audit(
            db,
            action="lead.verify_requested",
            company_id=company_id,
            actor_id=auth.user.id,
            target_type="lead",
            target_id=lead.id,
            details={"result": result.kind},
            ip=_client_ip(request),
        )
        db.commit()
        return _flash_redirect(
            f"/app/leads/{lead_id}",
            msg="Сверка подтвердила доставку" if result.ok else "Сверка не подтвердила доставку",
        )
    except AppError as exc:
        db.rollback()
        return _flash_redirect(f"/app/leads/{lead_id}", err=exc.message)


@router.post("/leads/{lead_id}/retry")
def lead_retry_action(
    lead_id: uuid.UUID,
    request: Request,
    csrf_token: str = Form(...),
    verify_first: str = Form("1"),
    auth: AuthContext = Depends(require_web_auth),
    db: Session = Depends(get_db),
):
    check_web_csrf(auth, csrf_token)
    auth.principal.require("leads.retry")
    company_id = auth.require_company()
    lead = get_lead(db, company_id, lead_id)
    try:
        outcome = manual_retry(db, lead, verify_first=verify_first == "1")
        audit(
            db,
            action="lead.retry_scheduled",
            company_id=company_id,
            actor_id=auth.user.id,
            target_type="lead",
            target_id=lead.id,
            details={"outcome": outcome, "verify_first": verify_first == "1"},
            ip=_client_ip(request),
        )
        db.commit()
        return _flash_redirect(f"/app/leads/{lead_id}", msg=f"Повторная доставка: {outcome}")
    except AppError as exc:
        db.rollback()
        return _flash_redirect(f"/app/leads/{lead_id}", err=exc.message)


# Sources -------------------------------------------------------------------
def _sources_page(
    request: Request,
    auth: AuthContext,
    db: Session,
    *,
    created_secret: str | None = None,
    created_name: str | None = None,
    rotate_secret: str | None = None,
    rotate_name: str | None = None,
    status_code: int = 200,
):
    sources = list_sources(db, auth.require_company())
    integrations = list_integrations(db, auth.require_company())
    counts: dict[str, int] = {}
    for item in integrations:
        counts[str(item.source_id)] = counts.get(str(item.source_id), 0) + 1
    return _render(
        request,
        auth,
        "sources.html",
        page="sources",
        title="Источники",
        db=db,
        sources=sources,
        integration_counts=counts,
        created_secret=created_secret,
        created_name=created_name,
        rotate_secret=rotate_secret,
        rotate_name=rotate_name,
        status_code=status_code,
    )


@router.get("/sources")
def sources_page(
    request: Request,
    auth: AuthContext = Depends(require_web_auth),
    db: Session = Depends(get_db),
):
    auth.principal.require("sources.read")
    return _sources_page(request, auth, db)


@router.post("/sources")
def source_create_action(
    request: Request,
    name: str = Form(...),
    source_type: str = Form(...),
    csrf_token: str = Form(...),
    auth: AuthContext = Depends(require_web_auth),
    db: Session = Depends(get_db),
):
    auth.principal.require("sources.write")
    check_web_csrf(auth, csrf_token)
    try:
        source, secret = create_source(
            db,
            company_id=auth.require_company(),
            name=name,
            type_=source_type,
            config={"created_from": "web"},
        )
        audit(
            db,
            action="source.created",
            company_id=auth.require_company(),
            actor_id=auth.user.id,
            target_type="source",
            target_id=source.id,
            details={"name": source.name, "type": source.type},
            ip=_client_ip(request),
        )
        db.commit()
        return _sources_page(
            request,
            auth,
            db,
            created_secret=secret,
            created_name=source.name,
            status_code=201,
        )
    except AppError as exc:
        db.rollback()
        return _flash_redirect("/app/sources", err=exc.message)


@router.post("/sources/{source_id}/rotate")
def source_rotate_action(
    source_id: uuid.UUID,
    request: Request,
    csrf_token: str = Form(...),
    auth: AuthContext = Depends(require_web_auth),
    db: Session = Depends(get_db),
):
    auth.principal.require("sources.write")
    check_web_csrf(auth, csrf_token)
    try:
        source = get_source(db, auth.require_company(), source_id)
        secret = rotate_source_secret(db, source)
        audit(
            db,
            action="source.secret_rotated",
            company_id=auth.require_company(),
            actor_id=auth.user.id,
            target_type="source",
            target_id=source.id,
            ip=_client_ip(request),
        )
        db.commit()
        return _sources_page(
            request, auth, db, rotate_secret=secret, rotate_name=source.name
        )
    except AppError as exc:
        db.rollback()
        return _flash_redirect("/app/sources", err=exc.message)


@router.post("/sources/{source_id}/test")
def source_test_action(
    source_id: uuid.UUID,
    request: Request,
    csrf_token: str = Form(...),
    auth: AuthContext = Depends(require_web_auth),
    db: Session = Depends(get_db),
):
    auth.principal.require("sources.write")
    check_web_csrf(auth, csrf_token)
    try:
        source = get_source(db, auth.require_company(), source_id)
        secret = get_secret_store().resolve(source.secret_ref)
        now = get_clock().now()
        body = json.dumps(
            {
                "source_event_id": f"web-test-{uuid.uuid4().hex}",
                "occurred_at": now.isoformat(),
                "payload": {
                    "name": "Тестовая заявка LeadGuard",
                    "email": "test@example.invalid",
                    "comment": "Проверка из веб-интерфейса; синтетические данные.",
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
            ip=_client_ip(request),
        )
        db.commit()
        return _flash_redirect("/app/sources", msg=f"Тестовая заявка принята: {result.outcome}")
    except AppError as exc:
        db.rollback()
        return _flash_redirect("/app/sources", err=exc.message)


# Integrations --------------------------------------------------------------
def _integrations_page(
    request: Request,
    auth: AuthContext,
    db: Session,
    *,
    status_code: int = 200,
):
    company_id = auth.require_company()
    items = list_integrations(db, company_id)
    sources = {str(source.id): source for source in list_sources(db, company_id)}
    return _render(
        request,
        auth,
        "integrations.html",
        page="integrations",
        title="Интеграции",
        db=db,
        integrations=items,
        sources=list(sources.values()),
        source_map=sources,
        status_code=status_code,
    )


@router.get("/integrations")
def integrations_page(
    request: Request,
    auth: AuthContext = Depends(require_web_auth),
    db: Session = Depends(get_db),
):
    auth.principal.require("integrations.read")
    return _integrations_page(request, auth, db)


@router.post("/integrations")
def integration_create_action(
    request: Request,
    name: str = Form(...),
    source_id: uuid.UUID = Form(...),
    crm_type: str = Form(...),
    mapping: str = Form("{}"),
    csrf_token: str = Form(...),
    auth: AuthContext = Depends(require_web_auth),
    db: Session = Depends(get_db),
):
    auth.principal.require("integrations.write")
    check_web_csrf(auth, csrf_token)
    try:
        parsed_mapping = json.loads(mapping or "{}")
        if not isinstance(parsed_mapping, dict):
            raise ValidationFailed("Маппинг должен быть JSON-объектом")
        integration = create_integration(
            db,
            company_id=auth.require_company(),
            source_id=source_id,
            name=name,
            crm_type=crm_type,
            mapping=parsed_mapping,
            config={"created_from": "web"},
        )
        audit(
            db,
            action="integration.created",
            company_id=auth.require_company(),
            actor_id=auth.user.id,
            target_type="integration",
            target_id=integration.id,
            details={"crm_type": integration.crm_type},
            ip=_client_ip(request),
        )
        db.commit()
        return _flash_redirect("/app/integrations", msg="Интеграция создана")
    except (AppError, json.JSONDecodeError) as exc:
        db.rollback()
        message = exc.message if isinstance(exc, AppError) else "Некорректный JSON маппинга"
        return _flash_redirect("/app/integrations", err=message)


@router.post("/integrations/{integration_id}/test")
def integration_test_action(
    integration_id: uuid.UUID,
    request: Request,
    csrf_token: str = Form(...),
    auth: AuthContext = Depends(require_web_auth),
    db: Session = Depends(get_db),
):
    auth.principal.require("integrations.write")
    check_web_csrf(auth, csrf_token)
    try:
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
            ip=_client_ip(request),
        )
        db.commit()
        return _flash_redirect(
            "/app/integrations",
            msg="Проверка связи успешна" if result.ok else f"Проверка связи: {result.detail}",
            err=None if result.ok else "Связь с CRM не подтверждена",
        )
    except AppError as exc:
        db.rollback()
        return _flash_redirect("/app/integrations", err=exc.message)


# Incidents -----------------------------------------------------------------
@router.get("/incidents")
def incidents_page(
    request: Request,
    status: str | None = None,
    severity: str | None = None,
    auth: AuthContext = Depends(require_web_auth),
    db: Session = Depends(get_db),
):
    auth.principal.require("incidents.read")
    company_id = auth.require_company()
    items = incidents.list_incidents(
        db,
        company_id,
        status=status or None,
        severity=severity or None,
        limit=100,
    )
    counts = {
        str(key): int(value)
        for key, value in db.execute(
            sa.select(Incident.status, sa.func.count(Incident.id))
            .where(Incident.company_id == company_id)
            .group_by(Incident.status)
        ).all()
    }
    return _render(
        request,
        auth,
        "incidents.html",
        page="incidents",
        title="Инциденты",
        db=db,
        incidents=[incident_json(item) for item in items],
        status=status or "",
        severity=severity or "",
        counts=counts,
    )


@router.get("/incidents/{incident_id}")
def incident_detail_page(
    incident_id: uuid.UUID,
    request: Request,
    auth: AuthContext = Depends(require_web_auth),
    db: Session = Depends(get_db),
):
    auth.principal.require("incidents.read")
    company_id = auth.require_company()
    try:
        incident = incidents.get_incident(db, company_id, incident_id)
    except AppError:
        return _render(
            request,
            auth,
            "error.html",
            page="incidents",
            title="Инцидент не найден",
            db=db,
            status=404,
            code="not_found",
            message="Инцидент не найден или относится к другой компании.",
        )
    diagnostics = incidents.latest_diagnostics(db, company_id, incident_id)
    affected = incidents.incident_leads(db, company_id, incident_id)
    return _render(
        request,
        auth,
        "incident_detail.html",
        page="incidents",
        title=incident.title,
        db=db,
        incident=incident_json(incident),
        diagnostics=[diagnostic_json(item) for item in diagnostics],
        affected_leads=[
            {
                "id": str(lead.id),
                "trace_id": lead.trace_id,
                "status": lead.status,
                "failure_code": lead.failure_code,
                "received_at": lead.received_at,
            }
            for lead in affected
        ],
        incident_statuses=INCIDENT_STATUSES,
    )


@router.post("/incidents/{incident_id}/status")
def incident_status_action(
    incident_id: uuid.UUID,
    request: Request,
    status: str = Form(...),
    note: str = Form(""),
    csrf_token: str = Form(...),
    auth: AuthContext = Depends(require_web_auth),
    db: Session = Depends(get_db),
):
    auth.principal.require("incidents.write")
    check_web_csrf(auth, csrf_token)
    company_id = auth.require_company()
    try:
        if status not in INCIDENT_STATUSES:
            raise ValidationFailed("Недопустимый статус инцидента")
        incident = incidents.get_incident(db, company_id, incident_id)
        incidents.change_status(
            db, incident, status=status, actor_id=auth.user.id, note=note[:300]
        )
        audit(
            db,
            action="incident.status_changed",
            company_id=company_id,
            actor_id=auth.user.id,
            target_type="incident",
            target_id=incident.id,
            details={"status": status, "note": note[:200]},
            ip=_client_ip(request),
        )
        db.commit()
        return _flash_redirect(f"/app/incidents/{incident_id}", msg="Статус инцидента обновлён")
    except AppError as exc:
        db.rollback()
        return _flash_redirect(f"/app/incidents/{incident_id}", err=exc.message)


@router.post("/incidents/{incident_id}/retry")
def incident_retry_action(
    incident_id: uuid.UUID,
    request: Request,
    max_leads: int = Form(10),
    csrf_token: str = Form(...),
    auth: AuthContext = Depends(require_web_auth),
    db: Session = Depends(get_db),
):
    auth.principal.require("incidents.retry")
    check_web_csrf(auth, csrf_token)
    company_id = auth.require_company()
    incident = incidents.get_incident(db, company_id, incident_id)
    leads = incidents.incident_leads(
        db, company_id, incident_id, limit=max(1, min(max_leads, 50))
    )
    scheduled = 0
    blocked = 0
    for lead in leads:
        if lead.status not in {"FAILED", "RETRY_SCHEDULED", "UNKNOWN", "MANUAL_REVIEW"}:
            continue
        try:
            manual_retry(db, lead, verify_first=True)
            scheduled += 1
        except AppError:
            blocked += 1
    audit(
        db,
        action="incident.retry_affected",
        company_id=company_id,
        actor_id=auth.user.id,
        target_type="incident",
        target_id=incident.id,
        details={"scheduled": scheduled, "blocked": blocked},
        ip=_client_ip(request),
    )
    db.commit()
    return _flash_redirect(
        f"/app/incidents/{incident_id}",
        msg=f"Запланировано повторов: {scheduled}",
        err=f"Не удалось запланировать: {blocked}" if blocked else None,
    )


# Monitoring ----------------------------------------------------------------
@router.get("/monitoring")
def monitoring_page(
    request: Request,
    auth: AuthContext = Depends(require_web_auth),
    db: Session = Depends(get_db),
):
    auth.principal.require("monitoring.read")
    overview = monitoring.overview(db, auth.require_company())
    history = monitoring.history(db, limit=40)
    return _render(
        request,
        auth,
        "monitoring.html",
        page="monitoring",
        title="Мониторинг",
        db=db,
        overview=overview,
        history=history,
    )


@router.post("/monitoring/run")
def monitoring_run_action(
    request: Request,
    csrf_token: str = Form(...),
    auth: AuthContext = Depends(require_web_auth),
    db: Session = Depends(get_db),
):
    auth.principal.require("monitoring.read")
    check_web_csrf(auth, csrf_token)
    checks = monitoring.run_platform_checks(db)
    audit(
        db,
        action="monitoring.run",
        company_id=auth.require_company(),
        actor_id=auth.user.id,
        details={"checks": len(checks)},
        ip=_client_ip(request),
    )
    db.commit()
    return _flash_redirect("/app/monitoring", msg=f"Выполнено проверок: {len(checks)}")


# Analytics -----------------------------------------------------------------
@router.get("/analytics")
def analytics_page(
    request: Request,
    days: int = Query(7, ge=1, le=90),
    auth: AuthContext = Depends(require_web_auth),
    db: Session = Depends(get_db),
):
    auth.principal.require("analytics.read")
    company_id = auth.require_company()
    until = get_clock().now()
    since = until - timedelta(days=days)
    summary = analytics_service.summary(db, company_id, since, until).as_dict()
    series = analytics_service.daily_series(db, company_id, since, until)
    errors = analytics_service.error_breakdown(db, company_id, since)
    sources = analytics_service.source_breakdown(db, company_id, since, until)
    quality = analytics_service.quality_report(db, company_id, since)
    security = (
        analytics_service.security_summary(db, company_id, since)
        if auth.principal.has("audit.read")
        else None
    )
    company = db.get(Company, company_id)
    return _render(
        request,
        auth,
        "analytics.html",
        page="analytics",
        title="Аналитика",
        db=db,
        days=days,
        summary=summary,
        series=series,
        errors=errors,
        sources=sources,
        quality=quality,
        security=security,
        cpl=float(company.cpl_rub) if company and company.cpl_rub is not None else None,
    )


# Documents -----------------------------------------------------------------
@router.get("/documents")
def documents_page(
    request: Request,
    status: str | None = None,
    auth: AuthContext = Depends(require_web_auth),
    db: Session = Depends(get_db),
):
    auth.principal.require("documents.read")
    company_id = auth.require_company()
    return _render(
        request,
        auth,
        "documents.html",
        page="documents",
        title="Документы",
        db=db,
        documents=documents.list_documents(db, company_id, status=status or None),
        stats=documents.stats(db, company_id),
        status=status or "",
    )


@router.post("/documents")
async def document_upload_action(
    request: Request,
    file: UploadFile = File(...),
    csrf_token: str = Form(...),
    auth: AuthContext = Depends(require_web_auth),
    db: Session = Depends(get_db),
):
    auth.principal.require("documents.write")
    check_web_csrf(auth, csrf_token)
    try:
        limit = get_settings().storage_max_bytes
        data = await file.read(limit + 1)
        if len(data) > limit:
            raise ValidationFailed(f"Файл больше {limit // 1024 // 1024} МБ")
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
            ip=_client_ip(request),
        )
        db.commit()
        return _flash_redirect(
            "/app/documents",
            msg=f"Файл загружен; статус: {doc.status}",
        )
    except AppError as exc:
        db.rollback()
        return _flash_redirect("/app/documents", err=exc.message)


@router.post("/documents/{document_id}/scan")
def document_scan_action(
    document_id: uuid.UUID,
    request: Request,
    csrf_token: str = Form(...),
    auth: AuthContext = Depends(require_web_auth),
    db: Session = Depends(get_db),
):
    auth.principal.require("documents.write")
    check_web_csrf(auth, csrf_token)
    try:
        doc = documents.get_document(db, auth.require_company(), document_id)
        documents.scan_document(db, doc)
        audit(
            db,
            action="document.scanned",
            company_id=auth.require_company(),
            actor_id=auth.user.id,
            target_type="document",
            target_id=doc.id,
            details={"status": doc.status},
            ip=_client_ip(request),
        )
        db.commit()
        return _flash_redirect("/app/documents", msg=f"Проверка завершена: {doc.status}")
    except AppError as exc:
        db.rollback()
        return _flash_redirect("/app/documents", err=exc.message)


@router.post("/documents/{document_id}/reject")
def document_reject_action(
    document_id: uuid.UUID,
    request: Request,
    reason: str = Form(...),
    csrf_token: str = Form(...),
    auth: AuthContext = Depends(require_web_auth),
    db: Session = Depends(get_db),
):
    auth.principal.require("documents.write")
    check_web_csrf(auth, csrf_token)
    try:
        doc = documents.reject_document(
            db,
            company_id=auth.require_company(),
            document_id=document_id,
            actor_id=auth.user.id,
            reason=reason,
        )
        db.commit()
        return _flash_redirect("/app/documents", msg=doc.rejection_reason or "Документ отклонён")
    except AppError as exc:
        db.rollback()
        return _flash_redirect("/app/documents", err=exc.message)


@router.post("/documents/{document_id}/delete")
def document_delete_action(
    document_id: uuid.UUID,
    request: Request,
    csrf_token: str = Form(...),
    auth: AuthContext = Depends(require_web_auth),
    db: Session = Depends(get_db),
):
    auth.principal.require("documents.delete")
    check_web_csrf(auth, csrf_token)
    try:
        doc = documents.delete_document(
            db,
            company_id=auth.require_company(),
            document_id=document_id,
            actor_id=auth.user.id,
            ip=_client_ip(request),
        )
        name = doc.original_name
        db.commit()
        return _flash_redirect("/app/documents", msg=f"Документ «{name}» удалён")
    except AppError as exc:
        db.rollback()
        return _flash_redirect("/app/documents", err=exc.message)


@router.get("/documents/{document_id}/download")
def document_download_action(
    document_id: uuid.UUID,
    request: Request,
    auth: AuthContext = Depends(require_web_auth),
    db: Session = Depends(get_db),
):
    auth.principal.require("documents.read")
    doc, data = documents.download_document(
        db,
        company_id=auth.require_company(),
        document_id=document_id,
        actor_id=auth.user.id,
        ip=_client_ip(request),
    )
    db.commit()
    from urllib.parse import quote

    return Response(
        content=data,
        media_type=doc.content_type,
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(doc.original_name)}",
            "X-Content-SHA256": doc.sha256,
        },
    )


# AI agents -----------------------------------------------------------------
@router.get("/agents")
def agents_page(
    request: Request,
    auth: AuthContext = Depends(require_web_auth),
    db: Session = Depends(get_db),
):
    auth.principal.require("ai.use")
    company_id = auth.require_company()
    return _render(
        request,
        auth,
        "agents.html",
        page="agents",
        title="AI-ассистент",
        db=db,
        catalog=agents_service.catalog(),
        history=agents_service.history(db, company_id, limit=12),
        result=None,
    )


@router.post("/agents/ask")
def agents_ask_action(
    request: Request,
    agent: str = Form(...),
    question: str = Form(...),
    incident_id: str = Form(""),
    lead_id: str = Form(""),
    trace_id: str = Form(""),
    csrf_token: str = Form(...),
    auth: AuthContext = Depends(require_web_auth),
    db: Session = Depends(get_db),
):
    auth.principal.require("ai.use")
    check_web_csrf(auth, csrf_token)
    company_id = auth.require_company()
    try:
        result = agents_service.ask(
            db,
            company_id=company_id,
            user_id=auth.user.id,
            principal=auth.principal,
            agent_code=agent,
            question=question,
            incident_id=incident_id.strip() or None,
            lead_id=lead_id.strip() or None,
            trace_id=trace_id.strip() or None,
        )
        db.commit()
    except AppError as exc:
        db.rollback()
        return _render(
            request,
            auth,
            "agents.html",
            page="agents",
            title="AI-ассистент",
            db=db,
            catalog=agents_service.catalog(),
            history=agents_service.history(db, company_id, limit=12),
            result=None,
            error=exc.message,
            form={"agent": agent, "question": question, "incident_id": incident_id, "lead_id": lead_id},
            status_code=exc.http_status,
        )
    return _render(
        request,
        auth,
        "agents.html",
        page="agents",
        title="AI-ассистент",
        db=db,
        catalog=agents_service.catalog(),
        history=agents_service.history(db, company_id, limit=12),
        result=result,
        form={"agent": agent, "question": question, "incident_id": incident_id, "lead_id": lead_id},
    )


# Organization --------------------------------------------------------------
@router.get("/org")
def org_page(
    request: Request,
    auth: AuthContext = Depends(require_web_auth),
    db: Session = Depends(get_db),
):
    auth.principal.require("members.read")
    company_id = auth.require_company()
    company = db.get(Company, company_id)
    rows = db.execute(
        sa.select(Membership, User, Role)
        .join(User, User.id == Membership.user_id)
        .join(Role, Role.id == Membership.role_id)
        .where(Membership.company_id == company_id)
        .order_by(User.full_name, User.login)
    ).all()
    return _render(
        request,
        auth,
        "org.html",
        page="org",
        title="Организация",
        db=db,
        company=company,
        members=[
            {
                "user_id": str(user.id),
                "login": user.login,
                "full_name": user.full_name,
                "email": user.email,
                "role": role.code,
                "role_name": role.name,
                "status": user.status,
            }
            for _membership, user, role in rows
        ],
        roles=[{"code": code, "name": label} for code, label in ROLE_LABELS.items()],
    )


@router.post("/org/{user_id}/role")
def org_role_action(
    user_id: uuid.UUID,
    request: Request,
    role: str = Form(...),
    csrf_token: str = Form(...),
    auth: AuthContext = Depends(require_web_auth),
    db: Session = Depends(get_db),
):
    auth.principal.require("members.write")
    check_web_csrf(auth, csrf_token)
    company_id = auth.require_company()
    try:
        if role not in ROLE_LABELS:
            raise ValidationFailed("Неизвестная роль")
        membership = db.scalar(
            sa.select(Membership).where(
                Membership.company_id == company_id, Membership.user_id == user_id
            )
        )
        if membership is None:
            raise NotFound("Участник не найден")
        role_row = db.scalar(sa.select(Role).where(Role.code == role))
        if role_row is None:
            raise ValidationFailed("Роль не настроена")
        if membership.role.code == "owner" and role != "owner":
            owners = int(
                db.scalar(
                    sa.select(sa.func.count(Membership.user_id))
                    .join(Role, Role.id == Membership.role_id)
                    .where(Membership.company_id == company_id, Role.code == "owner")
                )
                or 0
            )
            if owners <= 1:
                raise PreconditionFailed("Нельзя снять роль с последнего владельца")
        before = membership.role.code
        membership.role_id = role_row.id
        audit(
            db,
            action="membership.role_changed",
            company_id=company_id,
            actor_id=auth.user.id,
            target_type="membership",
            target_id=membership.user_id,
            details={"before": before, "after": role},
            ip=_client_ip(request),
        )
        db.commit()
        return _flash_redirect("/app/org", msg="Роль участника обновлена")
    except AppError as exc:
        db.rollback()
        return _flash_redirect("/app/org", err=exc.message)


# Audit and admin -----------------------------------------------------------
@router.get("/audit")
def audit_page(
    request: Request,
    action: str | None = None,
    limit: int = Query(100, ge=1, le=500),
    auth: AuthContext = Depends(require_web_auth),
    db: Session = Depends(get_db),
):
    auth.principal.require("audit.read")
    company_id = auth.require_company()
    stmt = sa.select(AuditLog).where(AuditLog.company_id == company_id)
    if action:
        stmt = stmt.where(AuditLog.action == action)
    rows = list(db.scalars(stmt.order_by(AuditLog.occurred_at.desc()).limit(limit)))
    actions = [
        row[0]
        for row in db.execute(
            sa.select(AuditLog.action)
            .where(AuditLog.company_id == company_id)
            .distinct()
            .order_by(AuditLog.action)
        ).all()
    ]
    return _render(
        request,
        auth,
        "audit.html",
        page="audit",
        title="Аудит",
        db=db,
        entries=rows,
        action=action or "",
        actions=actions,
    )


@router.get("/admin")
def admin_page(
    request: Request,
    auth: AuthContext = Depends(require_web_auth),
    db: Session = Depends(get_db),
):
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
    return _render(
        request,
        auth,
        "admin.html",
        page="admin",
        title="Платформенная админка",
        db=db,
        counts=counts,
        checks=monitoring.history(db, limit=10),
    )


# Demo lab ------------------------------------------------------------------
@router.get("/demo")
def demo_page(
    request: Request,
    auth: AuthContext = Depends(require_web_auth),
    db: Session = Depends(get_db),
):
    auth.principal.require("demo.write")
    company_id = auth.require_company()
    state = None
    state_error = None
    try:
        state = demo_service.emulator_state()
    except AppError as exc:
        state_error = exc.message
    return _render(
        request,
        auth,
        "demo.html",
        page="demo",
        title="Демо-лаборатория",
        db=db,
        scenarios=demo_service.scenarios(),
        sources=list_sources(db, company_id),
        state=state,
        state_error=state_error,
    )


@router.post("/demo/generate")
def demo_generate_action(
    request: Request,
    source_id: uuid.UUID = Form(...),
    count: int = Form(5),
    csrf_token: str = Form(...),
    auth: AuthContext = Depends(require_web_auth),
    db: Session = Depends(get_db),
):
    auth.principal.require("demo.write")
    check_web_csrf(auth, csrf_token)
    try:
        result = demo_service.generate(
            db,
            company_id=auth.require_company(),
            source_id=source_id,
            count=max(1, min(count, 100)),
            actor_id=auth.user.id,
            ip=_client_ip(request),
        )
        db.commit()
        return _flash_redirect(
            "/app/demo",
            msg=(
                f"Принято заявок: {result.get('accepted', 0)}; "
                f"дублей: {result.get('duplicates', 0)}; конфликтов: {result.get('conflicts', 0)}"
            ),
        )
    except AppError as exc:
        db.rollback()
        return _flash_redirect("/app/demo", err=exc.message)


@router.post("/demo/fault")
def demo_fault_action(
    request: Request,
    scenario: str = Form(...),
    csrf_token: str = Form(...),
    auth: AuthContext = Depends(require_web_auth),
    db: Session = Depends(get_db),
):
    auth.principal.require("demo.write")
    check_web_csrf(auth, csrf_token)
    try:
        demo_service.set_fault(auth.require_company(), auth.user.id, scenario)
        audit(
            db,
            action="demo.fault_set",
            company_id=auth.require_company(),
            actor_id=auth.user.id,
            details={"scenario": scenario},
            ip=_client_ip(request),
        )
        db.commit()
        return _flash_redirect("/app/demo", msg=f"Сценарий отказа включён: {scenario}")
    except AppError as exc:
        db.rollback()
        return _flash_redirect("/app/demo", err=exc.message)


@router.post("/demo/reset")
def demo_reset_action(
    request: Request,
    csrf_token: str = Form(...),
    auth: AuthContext = Depends(require_web_auth),
    db: Session = Depends(get_db),
):
    auth.principal.require("demo.write")
    check_web_csrf(auth, csrf_token)
    try:
        demo_service.reset_faults(auth.require_company())
        audit(
            db,
            action="demo.faults_reset",
            company_id=auth.require_company(),
            actor_id=auth.user.id,
            ip=_client_ip(request),
        )
        db.commit()
        return _flash_redirect("/app/demo", msg="Сценарии отказов сброшены")
    except AppError as exc:
        db.rollback()
        return _flash_redirect("/app/demo", err=exc.message)


# Notifications -------------------------------------------------------------
@router.get("/notifications")
def notifications_page(
    request: Request,
    auth: AuthContext = Depends(require_web_auth),
    db: Session = Depends(get_db),
):
    items = unread_notifications(db, auth.require_company(), limit=100)
    return _render(
        request,
        auth,
        "notifications.html",
        page="notifications",
        title="Уведомления",
        db=db,
        notifications=[notification_json(item) for item in items],
    )


@router.post("/notifications/{notification_id}/read")
def notification_read_action(
    notification_id: uuid.UUID,
    request: Request,
    csrf_token: str = Form(...),
    auth: AuthContext = Depends(require_web_auth),
    db: Session = Depends(get_db),
):
    check_web_csrf(auth, csrf_token)
    ok = mark_read(db, auth.require_company(), notification_id)
    db.commit()
    return _flash_redirect(
        "/app/notifications", msg="Уведомление отмечено прочитанным" if ok else None
    )
