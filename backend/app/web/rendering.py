"""Jinja rendering helpers shared by the server-rendered web UI."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

from fastapi import Request
from fastapi.templating import Jinja2Templates

from app.core.config import get_settings
from app.modules.identity.permissions import ROLE_LABELS

TEMPLATE_DIR = Path(__file__).parent / "templates"
STATIC_DIR = Path(__file__).parent / "static"

templates = Jinja2Templates(directory=str(TEMPLATE_DIR))

STATUS_LABELS: dict[str, str] = {
    "RECEIVED": "Получена",
    "QUEUED": "В очереди",
    "PROCESSING": "Обрабатывается",
    "ACCEPTED_BY_CRM": "Принята CRM",
    "VERIFYING": "Идёт сверка",
    "DELIVERED": "Доставлена",
    "RETRY_SCHEDULED": "Повтор запланирован",
    "FAILED": "Ошибка",
    "UNKNOWN": "Неизвестно",
    "MANUAL_REVIEW": "Ручная проверка",
    "ACTIVE": "Активен",
    "DISABLED": "Отключён",
    "OK": "Норма",
    "FAIL": "Сбой",
    "PENDING": "В ожидании",
    "DONE": "Готово",
    "DEAD": "Исчерпаны попытки",
    "OPEN": "Открыт",
    "INVESTIGATING": "Расследуется",
    "MITIGATED": "Смягчён",
    "RESOLVED": "Решён",
    "CLOSED": "Закрыт",
    "QUARANTINED": "Карантин",
    "ACCEPTED": "Принят",
    "REJECTED": "Отклонён",
    "UNREAD": "Новое",
    "READ": "Прочитано",
    "VERIFIED": "Подтверждена",
    "MISMATCH": "Расхождение",
    "MISSING": "Не найдена",
    "pending": "Ожидает",
    "error": "Ошибка",
    "success": "Успех",
    "denied": "Отказано",
    "info": "Информация",
    "SEV1": "SEV1 — критический",
    "SEV2": "SEV2 — высокий",
    "SEV3": "SEV3 — средний",
    "SEV4": "SEV4 — низкий",
}

TONE_MAP: dict[str, str] = {
    "DELIVERED": "ok",
    "ACCEPTED": "ok",
    "RESOLVED": "ok",
    "CLOSED": "neutral",
    "OK": "ok",
    "VERIFIED": "ok",
    "READ": "neutral",
    "DONE": "ok",
    "ACTIVE": "ok",
    "RECEIVED": "info",
    "QUEUED": "info",
    "PROCESSING": "info",
    "ACCEPTED_BY_CRM": "info",
    "VERIFYING": "warn",
    "RETRY_SCHEDULED": "warn",
    "PENDING": "warn",
    "INVESTIGATING": "warn",
    "MITIGATED": "warn",
    "QUARANTINED": "warn",
    "UNREAD": "warn",
    "UNKNOWN": "warn",
    "MANUAL_REVIEW": "danger",
    "FAILED": "danger",
    "FAIL": "danger",
    "REJECTED": "danger",
    "MISMATCH": "danger",
    "MISSING": "warn",
    "OPEN": "danger",
    "DEAD": "danger",
    "SEV1": "danger",
    "SEV2": "danger",
    "SEV3": "warn",
    "SEV4": "info",
    "error": "danger",
    "denied": "danger",
    "success": "ok",
    "DENIED": "danger",
}


def _to_datetime(value: Any) -> datetime | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        parsed = value
    else:
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed


def format_dt(value: Any) -> str:
    parsed = _to_datetime(value)
    if parsed is None:
        return "—"
    tz = ZoneInfo(get_settings().app_timezone)
    return parsed.astimezone(tz).strftime("%d.%m.%Y %H:%M")


def format_date(value: Any) -> str:
    parsed = _to_datetime(value)
    if parsed is None:
        return "—"
    return parsed.astimezone(ZoneInfo(get_settings().app_timezone)).strftime("%d.%m.%Y")


def format_time(value: Any) -> str:
    parsed = _to_datetime(value)
    if parsed is None:
        return "—"
    return parsed.astimezone(ZoneInfo(get_settings().app_timezone)).strftime("%H:%M:%S")


def status_label(value: Any) -> str:
    if value is None:
        return "—"
    return STATUS_LABELS.get(str(value), str(value))


def status_tone(value: Any) -> str:
    return TONE_MAP.get(str(value), "neutral")


def role_label(value: Any) -> str:
    return ROLE_LABELS.get(str(value), str(value))


def pretty_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2, default=str)


def safe_url(value: Any) -> str:
    """Only allow absolute http(s) links or same-origin paths in templates."""
    text = str(value or "").strip()
    if not text:
        return ""
    parsed = urlparse(text)
    if parsed.scheme in {"http", "https"}:
        return text
    if not parsed.scheme and text.startswith("/"):
        return text
    return ""


def percent(value: Any) -> str:
    if value is None:
        return "—"
    try:
        return f"{float(value) * 100:.1f}%"
    except (TypeError, ValueError):
        return "—"


def seconds(value: Any) -> str:
    if value is None:
        return "—"
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "—"
    if number < 1:
        return f"{number * 1000:.0f} мс"
    if number < 60:
        return f"{number:.1f} с"
    return f"{number / 60:.1f} мин"


def rub(value: Any) -> str:
    if value is None:
        return "—"
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "—"
    return f"{number:,.0f} ₽".replace(",", " ")


def truncate(value: Any, length: int = 80) -> str:
    text = str(value or "")
    return text if len(text) <= length else text[: max(0, length - 1)] + "…"


def filesize(value: Any) -> str:
    try:
        size = int(value)
    except (TypeError, ValueError):
        return "—"
    if size < 1024:
        return f"{size} Б"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} КБ"
    return f"{size / 1024 / 1024:.1f} МБ"


templates.env.filters.update(
    {
        "dt": format_dt,
        "date": format_date,
        "time": format_time,
        "status_label": status_label,
        "status_tone": status_tone,
        "role_label": role_label,
        "pretty_json": pretty_json,
        "safe_url": safe_url,
        "percent": percent,
        "seconds": seconds,
        "rub": rub,
        "truncate": truncate,
        "filesize": filesize,
    }
)


def render_error_response(request: Request, exc: Any) -> Any:
    status = int(getattr(exc, "http_status", 500))
    context = {
        "request": request,
        "title": "Ошибка",
        "status": status,
        "code": getattr(exc, "code", "error"),
        "message": getattr(exc, "message", "Не удалось выполнить операцию"),
        "request_id": getattr(request.state, "request_id", ""),
        "csrf_token": "",
        "user": None,
    }
    return templates.TemplateResponse(
        request=request, name="error.html", context=context, status_code=status
    )
