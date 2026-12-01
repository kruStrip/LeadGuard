"""External availability watchdog for the public LeadGuard stand.

Runs in Yandex Cloud Functions on a timer trigger, independently of the VM.
Every invocation checks the public readiness endpoint (which also verifies the
PostgreSQL connection) and sends a Telegram alert when the check fails.

Only the Python standard library is used, so the deployment package is a single
file. Credentials arrive as environment variables injected from Lockbox; the
bot token is never printed.

Environment:
    TARGET_URL                 URL checked on every run (default: public /health/ready)
    CHECK_TIMEOUT_SECONDS      HTTP timeout for the health check (default 10)
    WATCHDOG_ENVIRONMENT       Label used in alert text (default production)
    TELEGRAM_BOT_TOKEN         Bot token, injected from Lockbox
    TELEGRAM_CHAT_ID           Target chat id, injected from Lockbox
    TELEGRAM_API_IP            Optional pinned Telegram edge IP (TLS SNI stays api.telegram.org)

Manual test invocation (the function has no HTTP trigger):
    yc serverless function invoke --name leadguard-watchdog \
        --data '{"test": true, "target_url": "https://example.invalid/health"}'
"""

from __future__ import annotations

import json
import os
import socket
import ssl
import urllib.error
import urllib.request
from datetime import UTC, datetime

TARGET_URL = os.environ.get("TARGET_URL", "https://leadguard.kotelnikova-ek.ru/health/ready")
CHECK_TIMEOUT_SECONDS = float(os.environ.get("CHECK_TIMEOUT_SECONDS", "10"))
WATCHDOG_ENVIRONMENT = os.environ.get("WATCHDOG_ENVIRONMENT", "production")
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")
TELEGRAM_API_IP = os.environ.get("TELEGRAM_API_IP", "").strip()

USER_AGENT = "LeadGuardWatchdog/1.0"
MODE_LABELS = {"timer": "по расписанию", "test": "ручной тест"}


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def check_health(url: str) -> tuple[bool, str]:
    """Return (healthy, human-readable detail) for the readiness endpoint."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=CHECK_TIMEOUT_SECONDS) as response:
            status = response.status
            body = response.read(8192)
    except urllib.error.HTTPError as exc:
        return False, f"HTTP {exc.code} от {url}"
    except urllib.error.URLError as exc:
        reason = exc.reason
        if isinstance(reason, socket.gaierror):
            return False, f"не удалось разрешить имя хоста ({reason})"
        if isinstance(reason, (TimeoutError, socket.timeout)):
            return False, "истекло время ожидания соединения"
        if isinstance(reason, ssl.SSLError):
            return False, f"ошибка TLS при подключении ({reason})"
        if isinstance(reason, ConnectionError):
            return False, f"не удалось установить соединение ({reason})"
        return False, f"ошибка сети: {reason}"
    except Exception as exc:
        return False, f"непредвиденная ошибка {type(exc).__name__}: {exc}"

    if status != 200:
        return False, f"HTTP {status} от {url}"

    try:
        payload = json.loads(body)
    except ValueError:
        return False, f"HTTP {status}: ответ не в формате JSON"

    if payload.get("ok") is not True or payload.get("status") != "ready":
        return False, f"нездоровый ответ: {json.dumps(payload, ensure_ascii=False)[:300]}"

    database = payload.get("database") or {}
    if database.get("ok") is not True:
        return False, "проверка готовности сообщает, что база данных не готова"

    return True, "ok"


def _post_pinned(api_ip: str, path: str, body: bytes) -> tuple[bool, str]:
    """POST to Telegram through a pinned IP while keeping TLS SNI/Host correct."""
    context = ssl.create_default_context()
    with (
        socket.create_connection((api_ip, 443), timeout=CHECK_TIMEOUT_SECONDS) as raw,
        context.wrap_socket(raw, server_hostname="api.telegram.org") as tls,
    ):
        headers = (
            f"POST {path} HTTP/1.1\r\n"
            "Host: api.telegram.org\r\n"
            "Content-Type: application/json\r\n"
            f"Content-Length: {len(body)}\r\n"
            "Connection: close\r\n\r\n"
        ).encode("ascii")
        tls.sendall(headers + body)
        chunks: list[bytes] = []
        while True:
            chunk = tls.recv(65536)
            if not chunk:
                break
            chunks.append(chunk)

    response = b"".join(chunks)
    head, _, payload_bytes = response.partition(b"\r\n\r\n")
    try:
        status_code = int(head.split(b"\r\n", 1)[0].split()[1])
    except (IndexError, ValueError):
        return False, "malformed Telegram HTTP response"
    return _parse_telegram_response(status_code, payload_bytes)


def _parse_telegram_response(status_code: int, payload_bytes: bytes) -> tuple[bool, str]:
    try:
        payload = json.loads(payload_bytes or b"{}")
    except ValueError:
        return False, f"HTTP {status_code} with a non-JSON Telegram response"
    description = str(payload.get("description", ""))[:200]
    if status_code == 200 and payload.get("ok") is True:
        return True, "sent"
    return False, f"HTTP {status_code} {description}".strip()


def send_telegram(text: str) -> tuple[bool, str]:
    """Send one Telegram message without ever logging the bot token."""
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        return False, "Telegram credentials are missing"

    body = json.dumps(
        {"chat_id": TELEGRAM_CHAT_ID, "text": text, "disable_web_page_preview": True},
        ensure_ascii=False,
    ).encode("utf-8")
    path = f"/bot{TELEGRAM_BOT_TOKEN}/sendMessage"

    if TELEGRAM_API_IP:
        try:
            return _post_pinned(TELEGRAM_API_IP, path, body)
        except Exception as exc:  # report, do not leak the token
            return False, f"{type(exc).__name__}: {exc}"

    request = urllib.request.Request(
        f"https://api.telegram.org{path}",
        data=body,
        headers={"Content-Type": "application/json", "User-Agent": USER_AGENT},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=CHECK_TIMEOUT_SECONDS) as response:
            status_code = response.status
            payload = response.read(8192)
    except urllib.error.HTTPError as exc:
        status_code = exc.code
        payload = exc.read(8192)
    except Exception as exc:
        return False, f"{type(exc).__name__}: {exc}"
    return _parse_telegram_response(status_code, payload)


def handler(event: dict | None, context: object | None = None) -> dict:
    """Cloud Functions entrypoint. The timer event is ignored in production."""
    event = event if isinstance(event, dict) else {}
    target = TARGET_URL
    invocation = "timer"
    if event.get("test") is True:
        invocation = "test"
        override = event.get("target_url")
        if isinstance(override, str) and override.startswith("https://"):
            target = override

    checked_at = _utc_now()
    healthy, detail = check_health(target)

    if healthy:
        print(f"WATCHDOG OK target={target} at={checked_at}")
        return {"ok": True, "target": target, "checked_at": checked_at}

    message = (
        f"🔴 LeadGuard {WATCHDOG_ENVIRONMENT}: проверка доступности НЕ ПРОЙДЕНА\n"
        f"URL: {target}\n"
        f"Причина: {detail}\n"
        f"Время: {checked_at}\n"
        f"Режим: {MODE_LABELS.get(invocation, invocation)}\n"
        "Возможны проблемы с ВМ, сетью, API или PostgreSQL."
    )
    telegram_ok, telegram_detail = send_telegram(message)
    print(
        f"WATCHDOG FAIL target={target} reason={detail} at={checked_at} "
        f"mode={invocation} telegram_ok={telegram_ok} telegram={telegram_detail}"
    )

    if not telegram_ok:
        raise RuntimeError(f"Telegram alert delivery failed: {telegram_detail}")

    return {
        "ok": False,
        "target": target,
        "reason": detail,
        "checked_at": checked_at,
        "telegram_ok": True,
    }
