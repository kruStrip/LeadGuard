"""Authentication API: cookie sessions, login throttling and company switch."""

from __future__ import annotations

import uuid

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.orm import Session

from app.api.deps import client_ip, csrf_checked_auth, optional_auth, require_auth
from app.api.schemas import LoginRequest, MembershipRoleUpdate, SwitchCompanyRequest
from app.core.config import get_settings
from app.core.errors import AppError, NotFound, PreconditionFailed, ValidationFailed
from app.db.db import get_db
from app.db.models import Company, Membership, Role, User
from app.modules.audit.service import audit
from app.modules.identity.auth import (
    SESSION_COOKIE,
    AuthContext,
    authenticate,
    build_auth_context,
    create_session,
    revoke_session,
    switch_company,
)

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


def _set_session_cookie(response: Response, raw: str) -> None:
    settings = get_settings()
    response.set_cookie(
        SESSION_COOKIE,
        raw,
        max_age=settings.session_ttl_minutes * 60,
        httponly=True,
        secure=settings.app_cookie_secure,
        samesite="lax",
        path="/",
    )


def _user_payload(auth: AuthContext) -> dict:
    return {
        "id": str(auth.user.id),
        "login": auth.user.login,
        "full_name": auth.user.full_name,
        "platform_admin": auth.user.platform_admin,
        "company": (
            {"id": str(auth.company.id), "name": auth.company.name} if auth.company else None
        ),
        "role": auth.role_code,
        "permissions": sorted(auth.principal.permissions),
        "can_view_payload": auth.principal.can_view_payload,
        "csrf_token": auth.session.csrf_token,
        "accesses": [
            {
                "company_id": str(access.company.id),
                "company_name": access.company.name,
                "role": access.role.code,
            }
            for access in auth.accesses
        ],
        "env": get_settings().app_env,
        "demo_enabled": get_settings().demo_enabled,
    }


@router.post("/login")
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> dict:
    try:
        user = authenticate(db, payload.login, payload.password, client_ip(request))
    except AppError:
        db.commit()
        raise
    session_company = None
    membership = db.scalar(
        sa.select(Membership)
        .where(Membership.user_id == user.id)
        .order_by(Membership.created_at)
        .limit(1)
    )
    if membership is not None:
        session_company = membership.company_id
    raw, session = create_session(
        db,
        user,
        company_id=session_company,
        ip=client_ip(request),
        user_agent=request.headers.get("user-agent"),
    )
    db.commit()
    auth = build_auth_context(db, session)
    assert auth is not None
    db.commit()
    _set_session_cookie(response, raw)
    return {"ok": True, "user": _user_payload(auth)}


@router.get("/me")
def me(auth: AuthContext | None = Depends(optional_auth)) -> dict:
    if auth is None:
        return {"authenticated": False}
    return {"authenticated": True, "user": _user_payload(auth)}


@router.post("/logout")
def logout(
    response: Response,
    auth: AuthContext = Depends(csrf_checked_auth),
    db: Session = Depends(get_db),
) -> dict:
    revoke_session(db, auth.session)
    db.commit()
    response.delete_cookie(SESSION_COOKIE, path="/")
    return {"ok": True}


@router.post("/switch-company")
def switch(
    payload: SwitchCompanyRequest,
    auth: AuthContext = Depends(csrf_checked_auth),
    db: Session = Depends(get_db),
) -> dict:
    updated = switch_company(db, auth, payload.company_id)
    db.commit()
    return {"ok": True, "user": _user_payload(updated)}


@router.get("/companies")
def companies(auth: AuthContext = Depends(require_auth)) -> dict:
    return {
        "companies": [
            {"id": str(access.company.id), "name": access.company.name, "role": access.role.code}
            for access in auth.accesses
        ]
    }


@router.get("/memberships")
def memberships(
    auth: AuthContext = Depends(csrf_checked_auth), db: Session = Depends(get_db)
) -> dict:
    rows = db.execute(
        sa.select(Membership, User, Role)
        .join(User, User.id == Membership.user_id)
        .join(Role, Role.id == Membership.role_id)
        .where(Membership.company_id == auth.require_company())
        .order_by(User.full_name, User.login)
    ).all()
    return {
        "members": [
            {
                "membership_id": str(m.user_id),
                "user_id": str(u.id),
                "login": u.login,
                "full_name": u.full_name,
                "email": u.email,
                "role": r.code,
                "role_label": r.name,
                "status": u.status,
            }
            for m, u, r in rows
        ]
    }


@router.get("/company")
def company(auth: AuthContext = Depends(csrf_checked_auth), db: Session = Depends(get_db)) -> dict:
    company_row = db.get(Company, auth.require_company())
    assert company_row is not None
    return {
        "id": str(company_row.id),
        "name": company_row.name,
        "alias": company_row.company_alias,
        "status": company_row.status,
        "cpl_rub": float(company_row.cpl_rub) if company_row.cpl_rub is not None else None,
    }


@router.post("/memberships/{user_id}/role")
def update_membership_role(
    user_id: uuid.UUID,
    payload: MembershipRoleUpdate,
    auth: AuthContext = Depends(csrf_checked_auth),
    db: Session = Depends(get_db),
) -> dict:
    auth.principal.require("members.write")
    company_id = auth.require_company()
    membership = db.scalar(
        sa.select(Membership).where(
            Membership.company_id == company_id, Membership.user_id == user_id
        )
    )
    if membership is None:
        raise NotFound("Участник не найден")
    role = db.scalar(sa.select(Role).where(Role.code == payload.role))
    if role is None:
        raise ValidationFailed("Неизвестная роль")
    if membership.role.code == "owner" and payload.role != "owner":
        owners = int(
            db.scalar(
                sa.select(sa.func.count(Membership.user_id))
                .join(Role, Role.id == Membership.role_id)
                .where(Membership.company_id == company_id, Role.code == "owner")
            )
            or 0
        )
        if owners <= 1:
            raise PreconditionFailed("Нельзя снять роль владельца с последнего владельца")
    before = membership.role.code
    membership.role_id = role.id
    audit(
        db,
        action="membership.role_changed",
        company_id=company_id,
        actor_id=auth.user.id,
        target_type="membership",
        target_id=membership.user_id,
        details={"before": before, "after": role.code},
    )
    db.commit()
    return {"ok": True, "membership_id": str(membership.user_id), "role": role.code}
