"""Dependencies for the server-rendered UI (cookie session + form CSRF)."""

from __future__ import annotations

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.core.errors import Forbidden
from app.core.security import safe_compare
from app.db.db import get_db
from app.modules.identity.auth import SESSION_COOKIE, AuthContext, build_auth_context, resolve_session


class WebLoginRequired(Exception):
    """Raised when an HTML page is requested without a valid session."""


def require_web_auth(request: Request, db: Session = Depends(get_db)) -> AuthContext:
    raw = request.cookies.get(SESSION_COOKIE)
    if not raw:
        raise WebLoginRequired
    session = resolve_session(db, raw)
    if session is None:
        raise WebLoginRequired
    auth = build_auth_context(db, session)
    if auth is None:
        raise WebLoginRequired
    if auth.session.last_seen_at is not None:
        db.commit()
    if auth.company_id is None:
        raise Forbidden("У пользователя нет активной компании", code="no_company")
    request.state.auth = auth
    return auth


def check_web_csrf(auth: AuthContext, supplied: str | None) -> None:
    if not supplied or not safe_compare(supplied, auth.session.csrf_token):
        raise Forbidden("Форма устарела или недействительна", code="csrf_failed")
