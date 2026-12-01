"""Independent PostgreSQL check for Yandex Cloud Functions.

The function runs outside the application VM, so a VM failure cannot suppress
its result.  It only executes ``SELECT 1`` and inserts one row into ``checks``;
it never reads business data.

Environment:
    DATABASE_URL  PostgreSQL DSN with a least-privilege role that may INSERT
                  into ``checks`` and run SELECT 1.
"""

from __future__ import annotations

import json
import os
import time
import uuid
from datetime import UTC, datetime

import psycopg
from psycopg.types.json import Jsonb

CHECK_TYPE = "database_external"
TIMEOUT_SECONDS = 10


def handler(event: dict | None = None, context: object | None = None) -> dict:
    dsn = os.environ.get("DATABASE_URL", "")
    if not dsn:
        return {"ok": False, "error": "DATABASE_URL is not configured"}

    started = time.monotonic()
    status = "OK"
    details: dict[str, object] = {"source": "cloud_function", "statement": "SELECT 1"}
    error_text = None
    try:
        with psycopg.connect(dsn, connect_timeout=TIMEOUT_SECONDS) as conn, conn.cursor() as cur:
            cur.execute("SELECT 1")
            cur.fetchone()
            duration_ms = int((time.monotonic() - started) * 1000)
            cur.execute(
                """
                    INSERT INTO checks
                        (id, company_id, integration_id, check_type, checked_at,
                         status, evidence_ref, duration_ms, details)
                    VALUES
                        (%s, NULL, NULL, %s, %s, %s, %s, %s, %s)
                    """,
                (
                    uuid.uuid4(),
                    CHECK_TYPE,
                    datetime.now(UTC),
                    status,
                    "cloud-function",
                    duration_ms,
                    Jsonb(details),
                ),
            )
    except Exception as exc:
        status = "FAIL"
        duration_ms = int((time.monotonic() - started) * 1000)
        error_text = f"{type(exc).__name__}: {exc}"
        details["error"] = error_text[:300]
        try:
            with (
                psycopg.connect(dsn, connect_timeout=TIMEOUT_SECONDS) as conn,
                conn.cursor() as cur,
            ):
                cur.execute(
                        """
                        INSERT INTO checks
                            (id, company_id, integration_id, check_type, checked_at,
                             status, evidence_ref, duration_ms, details)
                        VALUES
                            (%s, NULL, NULL, %s, %s, %s, %s, %s, %s)
                        """,
                        (
                            uuid.uuid4(),
                            CHECK_TYPE,
                            datetime.now(UTC),
                            status,
                            "cloud-function",
                            duration_ms,
                            Jsonb(details),
                        ),
                    )
        except Exception as insert_exc:
            details["insert_error"] = f"{type(insert_exc).__name__}: {insert_exc}"[:300]

    return {
        "ok": status == "OK",
        "status": status,
        "duration_ms": int((time.monotonic() - started) * 1000),
        "details": json.loads(json.dumps(details, default=str)),
    }
