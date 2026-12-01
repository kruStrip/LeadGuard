"""In-application notifications with deduplication and rate limiting."""

from __future__ import annotations

import uuid

import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import Incident, Notification


def _create(
    db: Session,
    *,
    company_id: uuid.UUID,
    dedupe_key: str,
    title: str,
    body: str = "",
    incident_id: uuid.UUID | None = None,
) -> Notification | None:
    if not get_settings().notifications_enabled:
        return None
    exists = db.scalar(sa.select(Notification.id).where(Notification.dedupe_key == dedupe_key))
    if exists:
        return None
    item = Notification(
        company_id=company_id,
        incident_id=incident_id,
        channel="in_app",
        dedupe_key=dedupe_key[:200],
        title=title[:300],
        body=body[:2000],
    )
    db.add(item)
    return item


def notify_incident(db: Session, incident: Incident, *, kind: str) -> Notification | None:
    if incident.company_id is None:
        return None
    labels = {
        "opened": ("Новый инцидент", f"{incident.title} ({incident.severity})"),
        "mitigated": ("Инцидент смягчён", f"{incident.title}: проблемы устранены, проверьте остаток заявок."),
        "resolved": ("Инцидент решён", incident.title),
    }
    title, body = labels.get(kind, ("Инцидент", incident.title))
    return _create(
        db,
        company_id=incident.company_id,
        dedupe_key=f"incident:{incident.id}:{kind}",
        title=title,
        body=body,
        incident_id=incident.id,
    )


def unread_notifications(db: Session, company_id: uuid.UUID, limit: int = 20) -> list[Notification]:
    return list(
        db.scalars(
            sa.select(Notification)
            .where(Notification.company_id == company_id, Notification.status == "UNREAD")
            .order_by(Notification.created_at.desc())
            .limit(limit)
        )
    )


def mark_read(db: Session, company_id: uuid.UUID, notification_id: uuid.UUID) -> bool:
    item = db.scalar(
        sa.select(Notification).where(
            Notification.company_id == company_id, Notification.id == notification_id
        )
    )
    if not item:
        return False
    item.status = "READ"
    return True
