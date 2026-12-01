"""Authentication, sessions and active-company resolution."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import sqlalchemy as sa
from itsdangerous import BadSignature, URLSafeSerializer
from sqlalchemy.orm import Session

from app.core.clock import get_clock
from app.core.config import get_settings
from app.core.errors import AuthenticationRequired, RateLimited
from app.core.logging import get_logger
from app.core.security import (
    generate_token,
    hash_password,
    hash_session_token,
    verify_password,
)
from app.db.models import Company, LoginAttempt, Membership, Role, SessionToken, User
from app.modules.identity.permissions import Principal, permissions_for

log = get_logger(__name__)

SESSION_COOKIE = "lg_session"
LOGIN_CSRF_COOKIE = "lg_csrf"


@dataclass
class CompanyAccess:
    membership: Membership
    role: Role
    company: Company


@dataclass
class AuthContext:
    user: User
    session: SessionToken
    company: Company | None
    role_code: str | None
    principal: Principal
    accesses: list[CompanyAccess] = field(default_factory=list)

    @property
    def company_id(self) -> uuid.UUID | None:
        return self.company.id if self.company else None

    @property
    def role(self) -> str | None:
        return self.role_code

    def require_company(self) -> uuid.UUID:
        if not self.company_id:
            raise AuthenticationRequired("active company is required")
        return self.company_id

    def accessible_company_ids(self) -> list[uuid.UUID]:
        return [a.company.id for a in self.accesses]


def _login_csrf_serializer() -> URLSafeSerializer:
    return URLSafeSerializer(get_settings().app_secret_key, salt="login-csrf-v1")


def issue_login_csrf() -> str:
    return _login_csrf_serializer().dumps(generate_token(16))


def verify_login_csrf(cookie_value: str | None, form_value: str | None) -> bool:
    if not cookie_value or not form_value or cookie_value != form_value:
        return False
    try:
        _login_csrf_serializer().loads(cookie_value, max_age=3600)
        return True
    except BadSignature:
        return False


def count_recent_failures(db: Session, login: str, ip: str | None, window_minutes: int, now: datetime) -> int:
    since = now - timedelta(minutes=window_minutes)
    conditions = [LoginAttempt.login == login]
    if ip:
        conditions.append(LoginAttempt.ip == ip)
    stmt = sa.select(sa.func.count(LoginAttempt.id)).where(
        LoginAttempt.succeeded.is_(False),
        LoginAttempt.occurred_at >= since,
        sa.or_(*conditions),
    )
    return int(db.scalar(stmt) or 0)


def record_attempt(db: Session, login: str, ip: str | None, succeeded: bool, now: datetime) -> None:
    db.add(LoginAttempt(login=login[:80], ip=ip, succeeded=succeeded, occurred_at=now))


def authenticate(db: Session, login: str, password: str, ip: str | None) -> User:
    settings = get_settings()
    now = get_clock().now()
    failures = count_recent_failures(db, login, ip, settings.login_window_minutes, now)
    if failures >= settings.login_max_attempts:
        raise RateLimited("too many failed login attempts; try again later", code="login_rate_limited")

    user = db.scalar(sa.select(User).where(User.login == login))
    ok = bool(user and user.status == "ACTIVE" and verify_password(password, user.password_hash))
    record_attempt(db, login, ip, ok, now)
    db.flush()
    if not ok:
        log.info("login failed", extra={"login": login[:80], "ip": ip})
        raise AuthenticationRequired("invalid login or password", code="invalid_credentials")
    assert user is not None
    return user


def create_session(
    db: Session,
    user: User,
    *,
    company_id: uuid.UUID | None,
    ip: str | None,
    user_agent: str | None,
) -> tuple[str, SessionToken]:
    settings = get_settings()
    now = get_clock().now()
    raw = generate_token(32)
    session = SessionToken(
        user_id=user.id,
        token_hash=hash_session_token(raw, settings.app_secret_key),
        csrf_token=generate_token(32),
        company_id=company_id,
        created_at=now,
        last_seen_at=now,
        expires_at=now + timedelta(minutes=settings.session_ttl_minutes),
        ip=ip,
        user_agent=(user_agent or "")[:300] or None,
    )
    db.add(session)
    db.flush()
    return raw, session


def resolve_session(db: Session, raw_token: str) -> SessionToken | None:
    settings = get_settings()
    now = get_clock().now()
    token_hash = hash_session_token(raw_token, settings.app_secret_key)
    session = db.scalar(sa.select(SessionToken).where(SessionToken.token_hash == token_hash))
    if not session:
        return None
    if session.revoked_at is not None or session.expires_at <= now:
        return None
    if session.last_seen_at < now - timedelta(minutes=1):
        session.last_seen_at = now
    return session


def revoke_session(db: Session, session: SessionToken) -> None:
    session.revoked_at = get_clock().now()
    db.flush()


def list_accesses(db: Session, user_id: uuid.UUID) -> list[CompanyAccess]:
    rows = db.execute(
        sa.select(Membership, Role, Company)
        .join(Role, Role.id == Membership.role_id)
        .join(Company, Company.id == Membership.company_id)
        .where(Membership.user_id == user_id, Company.status == "ACTIVE")
        .order_by(Company.name)
    ).all()
    return [CompanyAccess(membership=m, role=r, company=c) for m, r, c in rows]


def build_auth_context(db: Session, session: SessionToken) -> AuthContext | None:
    user = db.get(User, session.user_id)
    if not user or user.status != "ACTIVE":
        return None
    accesses = list_accesses(db, user.id)
    active: CompanyAccess | None = None
    if session.company_id:
        active = next((a for a in accesses if a.company.id == session.company_id), None)
    if active is None and accesses:
        active = accesses[0]
        session.company_id = active.company.id
    roles = {active.role.code} if active else set()
    principal = Principal(
        roles=frozenset(roles),
        permissions=frozenset(permissions_for(roles, platform_admin=user.platform_admin)),
        platform_admin=user.platform_admin,
    )
    return AuthContext(
        user=user,
        session=session,
        company=active.company if active else None,
        role_code=active.role.code if active else None,
        principal=principal,
        accesses=accesses,
    )


def switch_company(db: Session, auth: AuthContext, company_id: uuid.UUID) -> AuthContext:
    access = next((a for a in auth.accesses if a.company.id == company_id), None)
    if access is None:
        from app.core.errors import Forbidden

        raise Forbidden("no access to the requested company")
    auth.session.company_id = company_id
    db.flush()
    return build_auth_context(db, auth.session) or auth


def provision_user(
    db: Session,
    *,
    login: str,
    password: str,
    full_name: str = "",
    email: str | None = None,
    platform_admin: bool = False,
) -> User:
    user = User(
        login=login,
        email=email,
        full_name=full_name,
        password_hash=hash_password(password),
        platform_admin=platform_admin,
    )
    db.add(user)
    db.flush()
    return user
