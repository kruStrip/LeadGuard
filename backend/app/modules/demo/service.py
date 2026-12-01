"""Demo laboratory: synthetic ingestion and controlled CRM fault injection.

Only available outside production.  Generated payloads are explicitly marked as
synthetic and never resemble real personal data.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

import httpx
import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.adapters.secrets import get_secret_store
from app.core.clock import get_clock
from app.core.config import get_settings
from app.core.errors import Forbidden, PreconditionFailed, ValidationFailed
from app.core.security import sign_ingest
from app.db.models import Source
from app.modules.audit.service import audit
from app.modules.ingestion.service import ingest_event

SCENARIOS: dict[str, dict[str, Any]] = {
    "normal": {"label": "Нормальная доставка", "fault": {"mode": "ok"}},
    "auth_401": {"label": "CRM отвечает 401", "fault": {"mode": "auth_401"}},
    "rate_429": {"label": "CRM отвечает 429", "fault": {"mode": "rate_429"}},
    "server_500": {"label": "CRM отвечает 500 после создания", "fault": {"mode": "server_error"}},
    "timeout_after_create": {
        "label": "Таймаут после создания сделки",
        "fault": {"mode": "timeout_after_create"},
    },
    "verify_missing": {
        "label": "Сделка не находится при сверке",
        "fault": {"mode": "verify_missing"},
    },
    "verify_mismatch": {
        "label": "Несовпадение поля при сверке",
        "fault": {"mode": "verify_mismatch"},
    },
}

MAX_BATCH = 100


def _ensure_enabled() -> None:
    if not get_settings().demo_enabled:
        raise Forbidden("Демо-лаборатория отключена в этой среде", code="demo_disabled")


def _source(db: Session, company_id: uuid.UUID, source_id: uuid.UUID) -> Source:
    source = db.scalar(
        sa.select(Source).where(Source.company_id == company_id, Source.id == source_id)
    )
    if source is None:
        raise ValidationFailed("Источник не найден в текущей организации")
    if source.status != "ACTIVE":
        raise PreconditionFailed("Источник отключён")
    return source


def _payload(index: int, batch: str) -> dict[str, Any]:
    return {
        "name": f"Синтетическая заявка {batch}-{index}",
        "phone": f"+7999000{index:04d}",
        "email": f"demo+{batch}-{index}@example.invalid",
        "comment": "Сгенерировано демо-лабораторией LeadGuard; не реальные данные.",
        "synthetic": True,
        "batch": batch,
    }


def generate(
    db: Session,
    *,
    company_id: uuid.UUID,
    source_id: uuid.UUID,
    count: int,
    actor_id: uuid.UUID | None,
    ip: str | None = None,
) -> dict[str, Any]:
    _ensure_enabled()
    if count < 1 or count > MAX_BATCH:
        raise ValidationFailed(f"Количество заявок должно быть от 1 до {MAX_BATCH}")
    source = _source(db, company_id, source_id)
    secret = get_secret_store().resolve(source.secret_ref)
    batch = uuid.uuid4().hex[:8]
    now = get_clock().now()
    timestamp = str(int(now.timestamp()))
    accepted = duplicates = conflicts = 0
    errors: list[str] = []
    lead_ids: list[str] = []
    for index in range(1, count + 1):
        document = {
            "source_event_id": f"demo-{batch}-{index}",
            "occurred_at": now.isoformat(),
            "payload": _payload(index, batch),
        }
        body = json.dumps(document, ensure_ascii=False, separators=(",", ":")).encode()
        try:
            result = ingest_event(
                db,
                source=source,
                body=body,
                timestamp=timestamp,
                signature=sign_ingest(secret, timestamp, body),
                ip=ip,
            )
        except Exception as exc:
            errors.append(type(exc).__name__)
            continue
        if result.outcome == "accepted":
            accepted += 1
            lead_ids.append(str(result.lead_id))
        elif result.outcome == "duplicate":
            duplicates += 1
        else:
            conflicts += 1
    audit(
        db,
        action="demo.generated",
        company_id=company_id,
        actor_id=actor_id,
        target_type="source",
        target_id=source.id,
        details={"count": count, "accepted": accepted, "batch": batch},
        ip=ip,
    )
    return {
        "batch": batch,
        "requested": count,
        "accepted": accepted,
        "duplicates": duplicates,
        "conflicts": conflicts,
        "errors": errors[:10],
        "lead_ids": lead_ids[:50],
        "synthetic": True,
    }


def _emulator_request(method: str, path: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    settings = get_settings()
    if not settings.emulator_enabled:
        raise Forbidden("CRM-эмулятор отключён в этой среде", code="emulator_disabled")
    headers = {"X-Control-Token": settings.crm_emulator_control_token}
    try:
        with httpx.Client(
            base_url=settings.crm_emulator_url, timeout=5.0, headers=headers
        ) as client:
            response = client.request(method, path, json=payload)
            response.raise_for_status()
            data = response.json()
            return data if isinstance(data, dict) else {"result": data}
    except httpx.HTTPStatusError as exc:
        raise PreconditionFailed(
            f"Эмулятор отклонил управляющий запрос: HTTP {exc.response.status_code}"
        ) from exc
    except httpx.HTTPError as exc:
        raise PreconditionFailed(
            "CRM-эмулятор недоступен; запустите simulator и повторите"
        ) from exc


def set_fault(company_id: uuid.UUID, actor_id: uuid.UUID | None, scenario: str) -> dict[str, Any]:
    _ensure_enabled()
    preset = SCENARIOS.get(scenario)
    if preset is None:
        raise ValidationFailed("Неизвестный сценарий")
    return _emulator_request(
        "POST",
        "/control/faults",
        {"company_id": str(company_id), **preset["fault"]},
    )


def reset_faults(company_id: uuid.UUID) -> dict[str, Any]:
    _ensure_enabled()
    return _emulator_request("POST", "/control/reset", {"company_id": str(company_id)})


def emulator_state() -> dict[str, Any]:
    _ensure_enabled()
    return _emulator_request("GET", "/control/state")


def scenarios() -> list[dict[str, Any]]:
    return [{"code": key, **value} for key, value in SCENARIOS.items()]
