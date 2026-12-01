"""FastAPI dependencies for authentication, CSRF and permissions."""

from __future__ import annotations

from collections.abc import Callable

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AuthenticationRequired, Forbidden
from app.core.security import safe_compare
from app.db.db import get_db
from app.modules.identity.auth import SESSION_COOKIE, AuthContext, build_auth_context, resolve_session


def client_ip(request: Request) -> str | None:
    settings = get_settings()
    peer = request.client.host if request.client else None
    if peer in settings.trusted_proxies:
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded:
            return forwarded.split(",")[0].strip()[:64]
    return peer


def optional_auth(request: Request, db: Session = Depends(get_db)) -> AuthContext | None:
    raw = request.cookies.get(SESSION_COOKIE)
    if not raw:
        return None
    session = resolve_session(db, raw)
    if not session:
        return None
    auth = build_auth_context(db, session)
    if auth and auth.session.last_seen_at is not None:
        db.commit()
    return auth


def require_auth(auth: AuthContext | None = Depends(optional_auth)) -> AuthContext:
    if auth is None:
        raise AuthenticationRequired("authentication required")
    return auth


def require_company_auth(auth: AuthContext = Depends(require_auth)) -> AuthContext:
    if auth.company_id is None:
        raise Forbidden("no active company membership", code="no_company")
    return auth


def require_permission(permission: str) -> Callable[..., AuthContext]:
    def dependency(auth: AuthContext = Depends(require_company_auth)) -> AuthContext:
        auth.principal.require(permission)
        return auth

    return dependency


def require_platform_permission(permission: str) -> Callable[..., AuthContext]:
    def dependency(auth: AuthContext = Depends(require_auth)) -> AuthContext:
        auth.principal.require(permission)
        return auth

    return dependency


def verify_csrf(request: Request, auth: AuthContext = Depends(require_auth)) -> AuthContext:
    supplied = request.headers.get("x-csrf-token", "")
    if not supplied or not safe_compare(supplied, auth.session.csrf_token):
        raise Forbidden("invalid CSRF token", code="csrf_failed")
    return auth


def csrf_checked_auth(request: Request, auth: AuthContext | None = Depends(optional_auth)) -> AuthContext:
    """For JSON endpoints: reject missing session/CSRF with 403/401 semantics."""
    if auth is None:
        raise AuthenticationRequired("authentication required")
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        supplied = request.headers.get("x-csrf-token", "")
        if not supplied or not safe_compare(supplied, auth.session.csrf_token):
            raise Forbidden("invalid CSRF token", code="csrf_failed")
    if auth.company_id is None:
        raise Forbidden("no active company membership", code="no_company")
    return auth
