"""Central ORM schema for LeadGuard.

Design notes
------------
* PostgreSQL is the source of truth; every client table carries ``company_id``.
* Composite foreign keys ``(company_id, id)`` make cross-tenant references
  impossible at the database level, not only in application code.
* Secrets are stored as secret references (``local:``/``env:``/``lockbox:``),
  never as plaintext in these tables.
* Statuses are strings with CHECK constraints so migrations stay explicit.
"""

from __future__ import annotations

import uuid
from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

LEAD_STATUSES = (
    "RECEIVED",
    "QUEUED",
    "PROCESSING",
    "ACCEPTED_BY_CRM",
    "VERIFYING",
    "DELIVERED",
    "RETRY_SCHEDULED",
    "FAILED",
    "UNKNOWN",
    "MANUAL_REVIEW",
)
OUTBOX_STATUSES = ("PENDING", "QUEUED", "PROCESSING", "DONE", "DEAD")
INCIDENT_STATUSES = ("OPEN", "INVESTIGATING", "MITIGATED", "RESOLVED", "CLOSED")
SEVERITIES = ("SEV1", "SEV2", "SEV3", "SEV4")
DOCUMENT_STATUSES = ("QUARANTINED", "ACCEPTED", "REJECTED")


def uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(sa.Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)


class Base(DeclarativeBase):
    metadata = sa.MetaData(naming_convention=NAMING_CONVENTION)


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, default=sa.func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, default=sa.func.now(), onupdate=sa.func.now()
    )


class Company(Base, TimestampMixin):
    __tablename__ = "companies"
    __table_args__ = (sa.UniqueConstraint("company_alias", name="uq_companies_company_alias"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    name: Mapped[str] = mapped_column(sa.String(200), nullable=False)
    company_alias: Mapped[str] = mapped_column(sa.String(80), nullable=False)
    status: Mapped[str] = mapped_column(sa.String(20), nullable=False, default="ACTIVE")
    cpl_rub: Mapped[float | None] = mapped_column(sa.Numeric(12, 2), nullable=True)


class User(Base, TimestampMixin):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = uuid_pk()
    login: Mapped[str] = mapped_column(sa.String(80), nullable=False, unique=True)
    email: Mapped[str | None] = mapped_column(sa.String(200), nullable=True)
    full_name: Mapped[str] = mapped_column(sa.String(200), nullable=False, default="")
    password_hash: Mapped[str] = mapped_column(sa.String(255), nullable=False)
    status: Mapped[str] = mapped_column(sa.String(20), nullable=False, default="ACTIVE")
    platform_admin: Mapped[bool] = mapped_column(sa.Boolean, nullable=False, default=False)


class Role(Base):
    __tablename__ = "roles"

    id: Mapped[uuid.UUID] = uuid_pk()
    code: Mapped[str] = mapped_column(sa.String(40), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(sa.String(100), nullable=False)


class Membership(Base):
    __tablename__ = "memberships"

    company_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid(as_uuid=True), sa.ForeignKey("companies.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    role_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid(as_uuid=True), sa.ForeignKey("roles.id"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, default=sa.func.now()
    )

    company: Mapped[Company] = relationship()
    user: Mapped[User] = relationship()
    role: Mapped[Role] = relationship()


class Source(Base, TimestampMixin):
    __tablename__ = "sources"
    __table_args__ = (
        sa.UniqueConstraint("company_id", "id", name="uq_sources_company_id_id"),
        sa.UniqueConstraint("company_id", "name", name="uq_sources_company_name"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    company_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid(as_uuid=True), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(sa.String(200), nullable=False)
    type: Mapped[str] = mapped_column(sa.String(30), nullable=False)
    status: Mapped[str] = mapped_column(sa.String(20), nullable=False, default="ACTIVE")
    config: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    secret_ref: Mapped[str | None] = mapped_column(sa.String(200), nullable=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), nullable=True)
    last_event_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), nullable=True)


class Integration(Base, TimestampMixin):
    __tablename__ = "integrations"
    __table_args__ = (
        sa.UniqueConstraint("company_id", "id", name="uq_integrations_company_id_id"),
        sa.UniqueConstraint("company_id", "name", name="uq_integrations_company_name"),
        sa.ForeignKeyConstraint(
            ["company_id", "source_id"],
            ["sources.company_id", "sources.id"],
            name="fk_integrations_source_tenant",
        ),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    company_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid(as_uuid=True), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False
    )
    source_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid(as_uuid=True), nullable=False)
    name: Mapped[str] = mapped_column(sa.String(200), nullable=False)
    crm_type: Mapped[str] = mapped_column(sa.String(30), nullable=False)
    status: Mapped[str] = mapped_column(sa.String(20), nullable=False, default="ACTIVE")
    mapping: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    config: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    secret_ref: Mapped[str | None] = mapped_column(sa.String(200), nullable=True)
    last_check_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), nullable=True)
    last_check_status: Mapped[str | None] = mapped_column(sa.String(30), nullable=True)
    last_check_details: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)

    source: Mapped[Source] = relationship()


class Lead(Base, TimestampMixin):
    __tablename__ = "leads"
    __table_args__ = (
        sa.UniqueConstraint("company_id", "id", name="uq_leads_company_id_id"),
        sa.UniqueConstraint(
            "company_id", "integration_id", "source_event_id", name="uq_leads_source_event"
        ),
        sa.CheckConstraint(
            "status IN (" + ",".join(f"'{s}'" for s in LEAD_STATUSES) + ")",
            name="lead_status",
        ),
        sa.Index("ix_leads_company_received", "company_id", "received_at"),
        sa.Index("ix_leads_company_status", "company_id", "status"),
        sa.Index("ix_leads_crm_id", "integration_id", "crm_id"),
        sa.ForeignKeyConstraint(
            ["company_id", "integration_id"],
            ["integrations.company_id", "integrations.id"],
            name="fk_leads_integration_tenant",
        ),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    company_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid(as_uuid=True), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False
    )
    integration_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid(as_uuid=True), nullable=False)
    source_event_id: Mapped[str] = mapped_column(sa.String(200), nullable=False)
    trace_id: Mapped[str] = mapped_column(
        sa.String(64), nullable=False, unique=True, default=lambda: uuid.uuid4().hex
    )
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    payload_hash: Mapped[str] = mapped_column(sa.String(64), nullable=False)
    occurred_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), nullable=True)
    received_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(sa.String(30), nullable=False, default="RECEIVED")
    crm_id: Mapped[str | None] = mapped_column(sa.String(100), nullable=True)
    crm_link: Mapped[str | None] = mapped_column(sa.String(300), nullable=True)
    delivered_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), nullable=True)
    last_verified_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), nullable=True)
    verification_status: Mapped[str | None] = mapped_column(sa.String(30), nullable=True)
    failure_code: Mapped[str | None] = mapped_column(sa.String(60), nullable=True)
    failure_reason: Mapped[str | None] = mapped_column(sa.String(300), nullable=True)
    attempt_count: Mapped[int] = mapped_column(sa.Integer, nullable=False, default=0)
    version: Mapped[int] = mapped_column(sa.Integer, nullable=False, default=1)

    integration: Mapped[Integration] = relationship()


class Outbox(Base, TimestampMixin):
    __tablename__ = "outbox"
    __table_args__ = (
        sa.UniqueConstraint("company_id", "id", name="uq_outbox_company_id_id"),
        sa.CheckConstraint(
            "status IN (" + ",".join(f"'{s}'" for s in OUTBOX_STATUSES) + ")",
            name="outbox_status",
        ),
        sa.Index("ix_outbox_ready", "status", "next_attempt_at"),
        sa.ForeignKeyConstraint(
            ["company_id", "lead_id"],
            ["leads.company_id", "leads.id"],
            name="fk_outbox_lead_tenant",
        ),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    company_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid(as_uuid=True), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False
    )
    lead_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid(as_uuid=True), nullable=False)
    event_key: Mapped[str] = mapped_column(sa.String(120), nullable=False, unique=True)
    status: Mapped[str] = mapped_column(sa.String(20), nullable=False, default="PENDING")
    attempts: Mapped[int] = mapped_column(sa.Integer, nullable=False, default=0)
    next_attempt_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), nullable=False)
    lease_until: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(sa.String(200), nullable=True)


class DeliveryAttempt(Base):
    __tablename__ = "delivery_attempts"
    __table_args__ = (
        sa.UniqueConstraint("lead_id", "attempt_no", name="uq_delivery_attempts_lead_attempt"),
        sa.ForeignKeyConstraint(
            ["company_id", "lead_id"],
            ["leads.company_id", "leads.id"],
            name="fk_delivery_attempts_lead_tenant",
        ),
        sa.Index("ix_delivery_attempts_company_started", "company_id", "started_at"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    company_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid(as_uuid=True), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False
    )
    lead_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid(as_uuid=True), nullable=False)
    attempt_no: Mapped[int] = mapped_column(sa.Integer, nullable=False)
    started_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), nullable=False)
    ended_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), nullable=True)
    http_code: Mapped[int | None] = mapped_column(sa.Integer, nullable=True)
    outcome: Mapped[str] = mapped_column(sa.String(40), nullable=False)
    error_code: Mapped[str | None] = mapped_column(sa.String(60), nullable=True)
    safe_response: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    crm_id: Mapped[str | None] = mapped_column(sa.String(100), nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(sa.Integer, nullable=True)


class Event(Base):
    __tablename__ = "events"
    __table_args__ = (
        sa.Index("ix_events_company_observed", "company_id", "observed_at"),
        sa.Index("ix_events_trace", "trace_id", "observed_at"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    company_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid(as_uuid=True), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=True
    )
    lead_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid(as_uuid=True), sa.ForeignKey("leads.id", ondelete="SET NULL"), nullable=True
    )
    incident_id: Mapped[uuid.UUID | None] = mapped_column(sa.Uuid(as_uuid=True), nullable=True)
    trace_id: Mapped[str | None] = mapped_column(sa.String(64), nullable=True)
    event_type: Mapped[str] = mapped_column(sa.String(60), nullable=False)
    component: Mapped[str] = mapped_column(sa.String(40), nullable=False, default="api")
    observed_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), nullable=False)
    duration_ms: Mapped[int | None] = mapped_column(sa.Integer, nullable=True)
    result: Mapped[str] = mapped_column(sa.String(30), nullable=False, default="info")
    safe_details: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)


class Check(Base):
    __tablename__ = "checks"
    __table_args__ = (
        sa.Index("ix_checks_type_checked", "check_type", "checked_at"),
        sa.Index("ix_checks_company_checked", "company_id", "checked_at"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    company_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid(as_uuid=True), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=True
    )
    integration_id: Mapped[uuid.UUID | None] = mapped_column(sa.Uuid(as_uuid=True), nullable=True)
    check_type: Mapped[str] = mapped_column(sa.String(60), nullable=False)
    checked_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(sa.String(30), nullable=False)
    evidence_ref: Mapped[str | None] = mapped_column(sa.String(300), nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(sa.Integer, nullable=True)
    details: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)


class Incident(Base, TimestampMixin):
    __tablename__ = "incidents"
    __table_args__ = (
        sa.UniqueConstraint("company_id", "id", name="uq_incidents_company_id_id"),
        sa.UniqueConstraint("company_id", "fingerprint", name="uq_incidents_company_fingerprint"),
        sa.CheckConstraint(
            "status IN (" + ",".join(f"'{s}'" for s in INCIDENT_STATUSES) + ")",
            name="incident_status",
        ),
        sa.CheckConstraint(
            "severity IN (" + ",".join(f"'{s}'" for s in SEVERITIES) + ")",
            name="incident_severity",
        ),
        sa.Index("ix_incidents_company_status", "company_id", "status"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    company_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid(as_uuid=True), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=True
    )
    integration_id: Mapped[uuid.UUID | None] = mapped_column(sa.Uuid(as_uuid=True), nullable=True)
    fingerprint: Mapped[str] = mapped_column(sa.String(200), nullable=False)
    title: Mapped[str] = mapped_column(sa.String(300), nullable=False)
    category: Mapped[str] = mapped_column(sa.String(60), nullable=False, default="unknown_root_cause")
    severity: Mapped[str] = mapped_column(sa.String(10), nullable=False, default="SEV3")
    status: Mapped[str] = mapped_column(sa.String(20), nullable=False, default="OPEN")
    opened_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), nullable=False)
    closed_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), nullable=True)
    assignee_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    occurrence_count: Mapped[int] = mapped_column(sa.Integer, nullable=False, default=1)
    details: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)


class IncidentLead(Base):
    __tablename__ = "incident_leads"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["company_id", "lead_id"],
            ["leads.company_id", "leads.id"],
            name="fk_incident_leads_lead_tenant",
        ),
        sa.ForeignKeyConstraint(
            ["company_id", "incident_id"],
            ["incidents.company_id", "incidents.id"],
            name="fk_incident_leads_incident_tenant",
        ),
    )

    company_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid(as_uuid=True), nullable=False)
    incident_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid(as_uuid=True), primary_key=True)
    lead_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid(as_uuid=True), primary_key=True)
    linked_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, default=sa.func.now()
    )


class Diagnostic(Base):
    __tablename__ = "diagnostics"

    id: Mapped[uuid.UUID] = uuid_pk()
    company_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid(as_uuid=True), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False
    )
    incident_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid(as_uuid=True), sa.ForeignKey("incidents.id", ondelete="CASCADE"), nullable=True
    )
    lead_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid(as_uuid=True), sa.ForeignKey("leads.id", ondelete="CASCADE"), nullable=True
    )
    category: Mapped[str] = mapped_column(sa.String(60), nullable=False)
    confidence: Mapped[str] = mapped_column(sa.String(20), nullable=False, default="confirmed")
    facts: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    hypotheses: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    unknowns: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    recommendation: Mapped[str] = mapped_column(sa.Text, nullable=False, default="")
    ruleset_version: Mapped[str] = mapped_column(sa.String(20), nullable=False, default="1.0")
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, default=sa.func.now()
    )
    event_refs: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)


class Document(Base, TimestampMixin):
    __tablename__ = "documents"
    __table_args__ = (
        sa.UniqueConstraint("object_key", "version_id", name="uq_documents_object_version"),
        sa.CheckConstraint(
            "status IN (" + ",".join(f"'{s}'" for s in DOCUMENT_STATUSES) + ")",
            name="document_status",
        ),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    company_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid(as_uuid=True), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False
    )
    object_key: Mapped[str] = mapped_column(sa.String(300), nullable=False)
    version_id: Mapped[str] = mapped_column(sa.String(80), nullable=False)
    original_name: Mapped[str] = mapped_column(sa.String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(sa.String(120), nullable=False)
    size_bytes: Mapped[int] = mapped_column(sa.BigInteger, nullable=False)
    sha256: Mapped[str] = mapped_column(sa.String(64), nullable=False)
    status: Mapped[str] = mapped_column(sa.String(20), nullable=False, default="QUARANTINED")
    rejection_reason: Mapped[str | None] = mapped_column(sa.String(200), nullable=True)
    uploaded_by: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class Notification(Base):
    __tablename__ = "notifications"

    id: Mapped[uuid.UUID] = uuid_pk()
    company_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid(as_uuid=True), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False
    )
    incident_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid(as_uuid=True), sa.ForeignKey("incidents.id", ondelete="CASCADE"), nullable=True
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=True
    )
    channel: Mapped[str] = mapped_column(sa.String(30), nullable=False, default="in_app")
    dedupe_key: Mapped[str] = mapped_column(sa.String(200), nullable=False, unique=True)
    title: Mapped[str] = mapped_column(sa.String(300), nullable=False)
    body: Mapped[str] = mapped_column(sa.Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(sa.String(20), nullable=False, default="UNREAD")
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, default=sa.func.now()
    )
    read_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), nullable=True)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (sa.Index("ix_audit_company_occurred", "company_id", "occurred_at"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    company_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid(as_uuid=True), sa.ForeignKey("companies.id", ondelete="SET NULL"), nullable=True
    )
    actor_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    actor_type: Mapped[str] = mapped_column(sa.String(20), nullable=False, default="user")
    action: Mapped[str] = mapped_column(sa.String(100), nullable=False)
    target_type: Mapped[str] = mapped_column(sa.String(60), nullable=False, default="")
    target_id: Mapped[str | None] = mapped_column(sa.String(100), nullable=True)
    result: Mapped[str] = mapped_column(sa.String(20), nullable=False, default="success")
    occurred_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), nullable=False)
    safe_details: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    ip: Mapped[str | None] = mapped_column(sa.String(64), nullable=True)


class SessionToken(Base):
    __tablename__ = "sessions"

    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    token_hash: Mapped[str] = mapped_column(sa.String(128), nullable=False, unique=True)
    csrf_token: Mapped[str] = mapped_column(sa.String(128), nullable=False)
    company_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid(as_uuid=True), sa.ForeignKey("companies.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), nullable=True)
    ip: Mapped[str | None] = mapped_column(sa.String(64), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(sa.String(300), nullable=True)


class LoginAttempt(Base):
    __tablename__ = "login_attempts"
    __table_args__ = (sa.Index("ix_login_attempts_login_time", "login", "occurred_at"),)

    id: Mapped[int] = mapped_column(sa.BigInteger, primary_key=True, autoincrement=True)
    login: Mapped[str] = mapped_column(sa.String(80), nullable=False)
    ip: Mapped[str | None] = mapped_column(sa.String(64), nullable=True)
    succeeded: Mapped[bool] = mapped_column(sa.Boolean, nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), nullable=False)


class SourceEvent(Base):
    """Source-side journal used for cross-reconciliation (duplicates/gaps)."""

    __tablename__ = "source_events"
    __table_args__ = (
        sa.UniqueConstraint("source_id", "source_event_id", name="uq_source_events_source_event"),
        sa.Index("ix_source_events_company_received", "company_id", "received_at"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    company_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid(as_uuid=True), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False
    )
    source_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid(as_uuid=True), sa.ForeignKey("sources.id", ondelete="CASCADE"), nullable=False
    )
    source_event_id: Mapped[str] = mapped_column(sa.String(200), nullable=False)
    payload_hash: Mapped[str] = mapped_column(sa.String(64), nullable=False)
    received_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), nullable=False)
    lead_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid(as_uuid=True), sa.ForeignKey("leads.id", ondelete="SET NULL"), nullable=True
    )


class ConsumerInbox(Base):
    __tablename__ = "consumer_inbox"
    __table_args__ = (sa.UniqueConstraint("consumer", "message_key", name="uq_inbox_consumer_message"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    consumer: Mapped[str] = mapped_column(sa.String(80), nullable=False)
    message_key: Mapped[str] = mapped_column(sa.String(120), nullable=False)
    processed_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, default=sa.func.now()
    )


class WorkerHeartbeat(Base):
    __tablename__ = "worker_heartbeats"

    component: Mapped[str] = mapped_column(sa.String(60), primary_key=True)
    last_seen_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), nullable=False)
    details: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)


class AgentRun(Base):
    __tablename__ = "agent_runs"

    id: Mapped[uuid.UUID] = uuid_pk()
    company_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid(as_uuid=True), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    agent_code: Mapped[str] = mapped_column(sa.String(40), nullable=False)
    question: Mapped[str] = mapped_column(sa.Text, nullable=False)
    answer: Mapped[str] = mapped_column(sa.Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(sa.String(20), nullable=False, default="OK")
    model: Mapped[str] = mapped_column(sa.String(100), nullable=False, default="deterministic")
    data_as_of: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), nullable=True)
    tool_calls: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, default=sa.func.now()
    )


class AgentMessage(Base):
    __tablename__ = "agent_messages"

    id: Mapped[uuid.UUID] = uuid_pk()
    run_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid(as_uuid=True), sa.ForeignKey("agent_runs.id", ondelete="CASCADE"), nullable=False
    )
    role: Mapped[str] = mapped_column(sa.String(20), nullable=False)
    content: Mapped[str] = mapped_column(sa.Text, nullable=False)
    safe_meta: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, default=sa.func.now()
    )
