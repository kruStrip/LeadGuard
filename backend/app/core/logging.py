"""Structured JSON logging with request correlation and secret redaction."""

from __future__ import annotations

import json
import logging
import sys
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

from app.core.security import scrub

request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)
trace_id_var: ContextVar[str | None] = ContextVar("trace_id", default=None)
component_var: ContextVar[str] = ContextVar("component", default="api")

_STANDARD_ATTRS = set(logging.LogRecord("", 0, "", 0, "", (), None).__dict__) | {
    "message",
    "asctime",
    "taskName",
}


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "component": getattr(record, "component", None) or component_var.get(),
        }
        rid = getattr(record, "request_id", None) or request_id_var.get()
        tid = getattr(record, "trace_id", None) or trace_id_var.get()
        if rid:
            payload["request_id"] = rid
        if tid:
            payload["trace_id"] = tid
        for key, value in record.__dict__.items():
            if key in _STANDARD_ATTRS or key.startswith("_"):
                continue
            payload[key] = scrub(value)
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False, default=str)


class RedactionFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        for attr in ("password", "secret", "token"):
            if hasattr(record, attr):
                setattr(record, attr, "***")
        return True


_config_state: dict[str, Any] = {"configured": False, "level": "INFO"}


def configure_logging(level: str = "INFO", *, force: bool = False) -> None:
    if _config_state["configured"] and not force and _config_state["level"] == level:
        return
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    handler.addFilter(RedactionFilter())
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level.upper())
    for noisy in ("uvicorn.access", "httpx", "botocore", "boto3"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    _config_state.update(configured=True, level=level)


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)


def set_component(component: str) -> None:
    component_var.set(component)
