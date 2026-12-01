"""Ingestion: signed source events committed atomically with the outbox task."""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.adapters.secrets import get_secret_store
from app.core.clock import get_clock
from app.core.config import get_settings
from app.core.errors import AuthenticationRequired, RateLimited, ValidationFailed
from app.core.metrics import INGEST_EVENTS
from app.core.security import payload_hash, verify_ingest_signature
from app.db.models import Integration, Lead, Outbox, Source, SourceEvent
from app.modules.events.service import record_event
from app.modules.sources.service import touch_source

MAX_PAYLOAD_KEYS = 50
MAX_STRING = 5000


@dataclass
class IngestResult:
    outcome: str  # accepted | duplicate | conflict
    http_status: int
    lead_id: uuid.UUID
    trace_id: str
    status: str
    integration_id: uuid.UUID


def _validate_payload(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict) or not payload:
        raise ValidationFailed("payload must be a non-empty object")
    if len(payload) > MAX_PAYLOAD_KEYS:
        raise ValidationFailed("payload contains too many fields")
    safe: dict[str, Any] = {}
    for key, value in payload.items():
        if not isinstance(key, str) or len(key) > 80:
            raise ValidationFailed("payload field names must be short strings")
        if isinstance(value, str):
            if len(value) > MAX_STRING:
                raise ValidationFailed("payload field value is too long")
        elif not isinstance(value, (int, float, bool, type(None))):
            raise ValidationFailed("payload supports only scalar values")
        safe[key] = value
    # Basic lead quality: at least one contact channel or a name.
    if not any(safe.get(k) for k in ("name", "phone", "email", "comment")):
        raise ValidationFailed("payload must contain name, phone, email or comment")
    return safe


def _resolve_integration(
    db: Session, source: Source, requested: uuid.UUID | None
) -> Integration:
    configured = source.config.get("integration_id") if source.config else None
    integration_id = requested
    if requested is not None:
        integration = db.scalar(
            sa.select(Integration).where(
                Integration.company_id == source.company_id,
                Integration.id == requested,
                Integration.source_id == source.id,
                Integration.status == "ACTIVE",
            )
        )
        if not integration:
            raise ValidationFailed("integration does not belong to this source")
        return integration
    if configured:
        try:
            integration_id = uuid.UUID(str(configured))
        except ValueError:
            integration_id = None
    stmt = sa.select(Integration).where(
        Integration.company_id == source.company_id,
        Integration.source_id == source.id,
        Integration.status == "ACTIVE",
    )
    if integration_id:
        stmt = stmt.where(Integration.id == integration_id)
    integration = db.scalar(stmt.order_by(Integration.created_at).limit(1))
    if not integration:
        raise ValidationFailed("source has no active integration")
    return integration


def ingest_event(
    db: Session,
    *,
    source: Source,
    body: bytes,
    timestamp: str | None,
    signature: str | None,
    integration_id: uuid.UUID | None = None,
    ip: str | None = None,
) -> IngestResult:
    settings = get_settings()
    if len(body) > settings.ingest_max_body_bytes:
        raise ValidationFailed("request body is too large")
    if source.status != "ACTIVE":
        raise AuthenticationRequired("source is disabled", code="source_disabled")

    try:
        secret = get_secret_store().resolve(source.secret_ref)
    except Exception as exc:
        raise AuthenticationRequired("source credential is unavailable", code="source_auth") from exc
    ok, reason = verify_ingest_signature(
        secret=secret,
        timestamp=timestamp or "",
        body=body,
        signature=signature or "",
        skew_seconds=settings.ingest_clock_skew_seconds,
    )
    if not ok:
        record_event(
            db,
            company_id=source.company_id,
            event_type="ingest.rejected",
            result="error",
            details={"reason": reason, "source_id": str(source.id), "ip": ip},
        )
        INGEST_EVENTS.labels(result="rejected").inc()
        raise AuthenticationRequired("invalid source signature", code=reason)

    try:
        document = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise ValidationFailed("body must be valid JSON") from exc
    if not isinstance(document, dict):
        raise ValidationFailed("body must be a JSON object")
    event_id = document.get("source_event_id")
    if not isinstance(event_id, str) or not event_id.strip() or len(event_id) > 200:
        raise ValidationFailed("source_event_id is required")
    event_id = event_id.strip()
    raw_occurred = document.get("occurred_at")
    if not isinstance(raw_occurred, str):
        raise ValidationFailed("occurred_at is required (ISO 8601)")
    try:
        parsed_occurred = datetime.fromisoformat(raw_occurred.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValidationFailed("occurred_at must be an ISO 8601 timestamp") from exc
    if parsed_occurred.tzinfo is None:
        raise ValidationFailed("occurred_at must include a timezone")
    occurred_at = parsed_occurred.astimezone(UTC)
    payload = _validate_payload(document.get("payload"))
    digest = payload_hash(payload)
    integration = _resolve_integration(db, source, integration_id)

    now = get_clock().now()
    minute_ago = now.timestamp() - 60
    recent = db.scalar(
        sa.select(sa.func.count(Lead.id)).where(
            Lead.company_id == source.company_id,
            Lead.integration_id == integration.id,
            Lead.received_at >= datetime.fromtimestamp(minute_ago, tz=UTC),
        )
    )
    if int(recent or 0) >= settings.ingest_rate_limit_per_minute:
        raise RateLimited("source ingestion rate limit exceeded", code="ingest_rate_limited")

    existing = db.scalar(
        sa.select(Lead).where(
            Lead.company_id == source.company_id,
            Lead.integration_id == integration.id,
            Lead.source_event_id == event_id,
        )
    )
    if existing:
        if existing.payload_hash == digest:
            INGEST_EVENTS.labels(result="duplicate").inc()
            return IngestResult(
                outcome="duplicate",
                http_status=200,
                lead_id=existing.id,
                trace_id=existing.trace_id,
                status=existing.status,
                integration_id=integration.id,
            )
        record_event(
            db,
            company_id=source.company_id,
            event_type="ingest.conflict",
            trace_id=existing.trace_id,
            lead_id=existing.id,
            result="error",
            details={"source_event_id": event_id, "reason": "payload_hash_mismatch"},
        )
        INGEST_EVENTS.labels(result="conflict").inc()
        return IngestResult(
            outcome="conflict",
            http_status=409,
            lead_id=existing.id,
            trace_id=existing.trace_id,
            status=existing.status,
            integration_id=integration.id,
        )

    lead = Lead(
        company_id=source.company_id,
        integration_id=integration.id,
        source_event_id=event_id,
        trace_id=uuid.uuid4().hex,
        payload=payload,
        payload_hash=digest,
        occurred_at=occurred_at,
        received_at=now,
        status="RECEIVED",
    )
    db.add(lead)
    try:
        db.flush()
        outbox = Outbox(
            company_id=source.company_id,
            lead_id=lead.id,
            event_key=f"lead:{lead.id}:delivery",
            status="PENDING",
            attempts=0,
            next_attempt_at=now,
        )
        db.add(outbox)
        db.add(
            SourceEvent(
                company_id=source.company_id,
                source_id=source.id,
                source_event_id=event_id,
                payload_hash=digest,
                received_at=now,
                lead_id=lead.id,
            )
        )
        record_event(
            db,
            company_id=source.company_id,
            event_type="ingest.accepted",
            trace_id=lead.trace_id,
            lead_id=lead.id,
            result="ok",
            details={"source_id": str(source.id), "integration_id": str(integration.id), "ip": ip},
        )
        touch_source(db, source, now)
        source.last_event_at = now
        db.flush()
    except IntegrityError:
        db.rollback()
        existing = db.scalar(
            sa.select(Lead).where(
                Lead.company_id == source.company_id,
                Lead.integration_id == integration.id,
                Lead.source_event_id == event_id,
            )
        )
        if existing and existing.payload_hash == digest:
            INGEST_EVENTS.labels(result="duplicate").inc()
            return IngestResult(
                outcome="duplicate",
                http_status=200,
                lead_id=existing.id,
                trace_id=existing.trace_id,
                status=existing.status,
                integration_id=integration.id,
            )
        raise ValidationFailed("conflicting event was received concurrently") from None
    INGEST_EVENTS.labels(result="accepted").inc()
    return IngestResult(
        outcome="accepted",
        http_status=201,
        lead_id=lead.id,
        trace_id=lead.trace_id,
        status=lead.status,
        integration_id=integration.id,
    )
