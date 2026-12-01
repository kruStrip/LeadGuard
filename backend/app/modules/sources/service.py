"""Source and integration management."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.adapters.secrets import get_secret_store
from app.core.clock import get_clock
from app.core.errors import Conflict, NotFound, ValidationFailed
from app.core.security import payload_hash
from app.db.models import Integration, Source

SOURCE_TYPES = {"web_form", "backend", "simulator"}
CRM_TYPES = {"emulator", "amocrm"}


def list_sources(db: Session, company_id: uuid.UUID) -> list[Source]:
    return list(
        db.scalars(
            sa.select(Source)
            .where(Source.company_id == company_id)
            .order_by(Source.created_at, Source.id)
        )
    )


def get_source(db: Session, company_id: uuid.UUID, source_id: uuid.UUID) -> Source:
    source = db.scalar(sa.select(Source).where(Source.company_id == company_id, Source.id == source_id))
    if not source:
        raise NotFound("source not found")
    return source


def create_source(
    db: Session,
    *,
    company_id: uuid.UUID,
    name: str,
    type_: str,
    config: dict[str, Any] | None = None,
    secret: str | None = None,
) -> tuple[Source, str | None]:
    if type_ not in SOURCE_TYPES:
        raise ValidationFailed("unsupported source type")
    if not name.strip():
        raise ValidationFailed("source name is required")
    exists = db.scalar(
        sa.select(Source.id).where(Source.company_id == company_id, Source.name == name.strip())
    )
    if exists:
        raise Conflict("source with this name already exists")
    store = get_secret_store()
    secret_ref = store.create(secret, hint="source")
    source = Source(
        company_id=company_id,
        name=name.strip()[:200],
        type=type_,
        config=config or {},
        secret_ref=secret_ref,
        status="ACTIVE",
    )
    db.add(source)
    db.flush()
    return source, (secret or store.resolve(secret_ref)) if secret_ref else None


def rotate_source_secret(db: Session, source: Source) -> str:
    store = get_secret_store()
    new_secret = store.create(hint="source-rotated")
    # Local store: keep old ref name for audit continuity is not possible without exposing values.
    source.secret_ref = new_secret
    db.flush()
    return store.resolve(new_secret)


def touch_source(db: Session, source: Source, when: datetime | None = None) -> None:
    source.last_seen_at = when or get_clock().now()


def list_integrations(db: Session, company_id: uuid.UUID) -> list[Integration]:
    return list(
        db.scalars(
            sa.select(Integration)
            .where(Integration.company_id == company_id)
            .order_by(Integration.created_at, Integration.id)
        )
    )


def get_integration(db: Session, company_id: uuid.UUID, integration_id: uuid.UUID) -> Integration:
    integration = db.scalar(
        sa.select(Integration).where(Integration.company_id == company_id, Integration.id == integration_id)
    )
    if not integration:
        raise NotFound("integration not found")
    return integration


def create_integration(
    db: Session,
    *,
    company_id: uuid.UUID,
    source_id: uuid.UUID,
    name: str,
    crm_type: str,
    mapping: dict[str, Any] | None = None,
    config: dict[str, Any] | None = None,
) -> Integration:
    get_source(db, company_id, source_id)
    if crm_type not in CRM_TYPES:
        raise ValidationFailed("unsupported CRM type")
    integration = Integration(
        company_id=company_id,
        source_id=source_id,
        name=name.strip()[:200] or crm_type,
        crm_type=crm_type,
        mapping=mapping or {},
        config=config or {},
        status="ACTIVE",
    )
    db.add(integration)
    db.flush()
    return integration


def mapping_fingerprint(mapping: dict[str, Any]) -> str:
    return payload_hash(mapping)
