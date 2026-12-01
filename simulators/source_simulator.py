"""LeadGuard source simulator.

Sends signed lead events to the public ingestion endpoint exactly the way a real
web form or backend would. It is a development and demonstration tool: it signs
with a source secret obtained from the UI or ``python -m app.cli source-secret``.

Run with::

    python -m simulators.source_simulator \
        --source-id <uuid> --secret <secret> --count 20 --interval 0.2

Fault modes reproduce the cases an operator must be able to diagnose:

    bad_signature   wrong HMAC
    stale_timestamp unsigned timestamp outside the skew window
    duplicate       resend the previous event byte-for-byte
    conflict        reuse the event id with a different payload
    bad_payload     payload without name/phone/email/comment
    bad_json        body that is not valid JSON
    rate_limit      burst more events than the source limit allows
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import uuid
from datetime import UTC, datetime

import httpx

from app.core.security import sign_ingest

FAULTS = (
    "ok",
    "bad_signature",
    "stale_timestamp",
    "duplicate",
    "conflict",
    "bad_payload",
    "bad_json",
    "rate_limit",
)

NAMES = ["Анна", "Борис", "Вера", "Глеб", "Дарья", "Егор", "Жанна", "Захар"]
TOPICS = ["сайт", "лендинг", "конференция", "реклама", "партнёр"]


def build_payload(index: int) -> dict:
    return {
        "name": f"{NAMES[index % len(NAMES)]} Тестовый",
        "phone": f"+7 900 {index:07d}",
        "email": f"lead{index}@example.test",
        "comment": f"Синтетическая заявка #{index} ({TOPICS[index % len(TOPICS)]})",
        "amount": 1000 + index * 10,
    }


def build_body(
    source_event_id: str,
    payload: dict,
    *,
    occurred_at: datetime | None = None,
) -> bytes:
    document = {
        "source_event_id": source_event_id,
        "occurred_at": (occurred_at or datetime.now(UTC)).isoformat(),
        "payload": payload,
    }
    return json.dumps(document, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def send(
    client: httpx.Client,
    url: str,
    secret: str,
    body: bytes,
    *,
    fault: str = "ok",
    timestamp: int | None = None,
) -> tuple[int, dict | str]:
    ts = str(timestamp if timestamp is not None else int(time.time()))
    signature = sign_ingest(secret, ts, body)
    if fault == "bad_signature":
        signature = "0" * 64
    if fault == "stale_timestamp":
        ts = str(int(time.time()) - 3600)
        signature = sign_ingest(secret, ts, body)
    response = client.post(
        url,
        content=body,
        headers={
            "content-type": "application/json",
            "x-leadguard-timestamp": ts,
            "x-leadguard-signature": f"sha256={signature}",
        },
    )
    try:
        return response.status_code, response.json()
    except ValueError:
        return response.status_code, response.text[:300]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="LeadGuard signed source simulator")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--source-id", required=True)
    parser.add_argument("--secret", required=True)
    parser.add_argument("--count", type=int, default=1)
    parser.add_argument("--interval", type=float, default=0.0, help="seconds between events")
    parser.add_argument("--fault", choices=FAULTS, default="ok")
    parser.add_argument("--event-prefix", default=None)
    parser.add_argument("--timeout", type=float, default=10.0)
    args = parser.parse_args(argv)

    if args.count < 1:
        parser.error("--count must be at least 1")

    url = f"{args.base_url.rstrip('/')}/api/v1/ingest/{args.source_id}"
    prefix = args.event_prefix or f"sim-{uuid.uuid4().hex[:8]}"
    accepted = duplicates = failures = 0
    previous: tuple[bytes, str] | None = None

    with httpx.Client(timeout=args.timeout) as client:
        for index in range(args.count):
            event_id = f"{prefix}-{index:05d}"
            payload = build_payload(index)
            body = build_body(event_id, payload)
            fault = args.fault

            if fault == "duplicate":
                if previous is None:
                    previous = (body, event_id)
                else:
                    body, event_id = previous
            elif fault == "conflict":
                if previous is None:
                    previous = (body, event_id)
                    fault = "ok"
                else:
                    _, previous_id = previous
                    event_id = previous_id
                    payload = {**payload, "comment": "Конфликтующая версия события"}
                    body = build_body(event_id, payload)
            elif fault == "bad_payload":
                body = build_body(event_id, {"comment": ""})
            elif fault == "bad_json":
                body = b'{"source_event_id": "broken"'

            if fault == "rate_limit":
                fault = "ok"

            status, data = send(client, url, args.secret, body, fault=fault)
            if status in (200, 201):
                outcome = data.get("outcome") if isinstance(data, dict) else "?"
                if outcome == "duplicate":
                    duplicates += 1
                else:
                    accepted += 1
                lead_id = data.get("lead_id", "") if isinstance(data, dict) else ""
                print(f"{index:04d} {status} {outcome} {lead_id}")
            else:
                failures += 1
                print(f"{index:04d} {status} {data}")

            if args.interval and index + 1 < args.count:
                time.sleep(args.interval)

    print()
    print(f"accepted={accepted} duplicates={duplicates} failed={failures}")
    if args.fault == "rate_limit" and failures == 0:
        print("no rate limit hit; raise --count or lower INGEST_RATE_LIMIT_PER_MINUTE")
    return 0 if failures == 0 or args.fault not in ("ok", "rate_limit") else 1


if __name__ == "__main__":
    sys.exit(main())
