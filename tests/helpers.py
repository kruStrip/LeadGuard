"""Test helpers for signed ingestion and authenticated API calls."""

from __future__ import annotations

import json
import time
import uuid
from datetime import UTC, datetime

from app.core.security import sign_ingest

SOURCE_SECRET = "test-source-secret"


def lead_document(
    event_id: str | None = None,
    *,
    name: str = "Иван Тестов",
    phone: str = "+7 900 000-00-00",
    comment: str = "Синтетическая заявка",
    occurred_at: datetime | None = None,
) -> bytes:
    document = {
        "source_event_id": event_id or f"test-{uuid.uuid4().hex}",
        "occurred_at": (occurred_at or datetime.now(UTC)).isoformat(),
        "payload": {"name": name, "phone": phone, "comment": comment},
    }
    return json.dumps(document, ensure_ascii=False, separators=(",", ":")).encode()


def signed_headers(
    body: bytes,
    *,
    secret: str = SOURCE_SECRET,
    timestamp: int | None = None,
    signature: str | None = None,
) -> dict[str, str]:
    ts = str(timestamp if timestamp is not None else int(time.time()))
    value = signature or sign_ingest(secret, ts, body)
    return {
        "content-type": "application/json",
        "x-leadguard-timestamp": ts,
        "x-leadguard-signature": f"sha256={value}",
    }


def post_lead(
    client,
    source_id,
    body: bytes,
    *,
    secret: str = SOURCE_SECRET,
    timestamp: int | None = None,
    signature: str | None = None,
):
    return client.post(
        f"/api/v1/ingest/{source_id}",
        content=body,
        headers=signed_headers(secret=secret, body=body, timestamp=timestamp, signature=signature),
    )


def auth_headers(user: dict) -> dict[str, str]:
    return {"x-csrf-token": user["csrf_token"]}
