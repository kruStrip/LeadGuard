"""Application audit journal (safe details only)."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.core.clock import get_clock
from app.core.security import scrub
from app.db.models import AuditLog


def audit(
    db: Session,
    *,
    action: str,
    company_id: uuid.UUID | None = None,
    actor_id: uuid.UUID | None = None,
    actor_type: str = "user",
    target_type: str = "",
    target_id: str | uuid.UUID | None = None,
    result: str = "success",
    details: dict[str, Any] | None = None,
    ip: str | None = None,
) -> AuditLog:
    entry = AuditLog(
        company_id=company_id,
        actor_id=actor_id,
        actor_type=actor_type,
        action=action,
        target_type=target_type,
        target_id=str(target_id) if target_id is not None else None,
        result=result,
        occurred_at=get_clock().now(),
        safe_details=scrub(details or {}),
        ip=ip,
    )
    db.add(entry)
    return entry
