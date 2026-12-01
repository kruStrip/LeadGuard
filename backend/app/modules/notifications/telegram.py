"""Telegram notifications for Prometheus alerts.

The notifier polls the local Prometheus HTTP API directly, so no Alertmanager
or third-party bridge is required. It sends one message per firing/recovery
transition and records delivery state in a JSON file.

Delivery is at-least-once: the state file is only advanced after a message is
accepted by Telegram, so a failed send is retried on the next poll.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import re
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

LOGGER = logging.getLogger("leadguard.telegram_alerts")

# Bot tokens look like ``123456:AA...``. They end up in request URLs, so any
# log record that still contains one is redacted before it reaches a handler.
TOKEN_PATTERN = re.compile(r"\d{6,}:[A-Za-z0-9_-]{20,}\b")

DEFAULT_PROMETHEUS_URL = "http://127.0.0.1:9090"
DEFAULT_STATE_PATH = Path("/var/lib/leadguard/telegram-alerts.json")
DEFAULT_POLL_SECONDS = 30.0
MAX_MESSAGE_CHARS = 3500


class TelegramError(RuntimeError):
    """A delivery error whose text never contains the bot token."""


@dataclass(frozen=True)
class Alert:
    """One alert from the Prometheus API."""

    labels: Mapping[str, str]
    annotations: Mapping[str, str]
    state: str
    active_at: str

    @property
    def name(self) -> str:
        return self.labels.get("alertname", "unknown")

    @property
    def severity(self) -> str:
        return self.labels.get("severity", "unknown")

    @property
    def fingerprint(self) -> str:
        canonical = json.dumps(dict(self.labels), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


@dataclass
class NotifierState:
    """Alerts that were already reported as firing."""

    alerts: dict[str, dict[str, str]] = field(default_factory=dict)
    initialized: bool = True


@dataclass(frozen=True)
class NotifierConfig:
    prometheus_url: str
    token: str
    chat_id: str
    state_path: Path
    poll_seconds: float
    api_ip: str = ""

    @classmethod
    def from_env(cls) -> NotifierConfig:
        return cls(
            prometheus_url=os.environ.get("PROMETHEUS_URL", DEFAULT_PROMETHEUS_URL),
            token=os.environ.get("TELEGRAM_BOT_TOKEN", ""),
            chat_id=os.environ.get("TELEGRAM_CHAT_ID", ""),
            state_path=Path(os.environ.get("ALERT_STATE_PATH", str(DEFAULT_STATE_PATH))),
            poll_seconds=float(os.environ.get("ALERT_POLL_SECONDS", str(DEFAULT_POLL_SECONDS))),
            api_ip=os.environ.get("TELEGRAM_API_IP", ""),
        )


def parse_alerts(payload: Any) -> list[Alert]:
    """Parse a Prometheus ``/api/v1/alerts`` response."""

    if not isinstance(payload, dict) or payload.get("status") != "success":
        raise ValueError("Prometheus API did not return status=success")
    data = payload.get("data")
    if not isinstance(data, dict) or not isinstance(data.get("alerts"), list):
        raise ValueError("Prometheus API response has no data.alerts list")

    alerts: list[Alert] = []
    for item in data["alerts"]:
        if not isinstance(item, dict):
            continue
        labels = item.get("labels")
        annotations = item.get("annotations")
        if not isinstance(labels, dict) or not isinstance(annotations, dict):
            continue
        alerts.append(
            Alert(
                labels={str(key): str(value) for key, value in labels.items()},
                annotations={str(key): str(value) for key, value in annotations.items()},
                state=str(item.get("state", "")),
                active_at=str(item.get("activeAt", "")),
            )
        )
    return alerts


def _utc(value: str) -> str:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return value or "неизвестно"
    return parsed.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")


SEVERITY_LABELS = {
    "critical": "критично",
    "warning": "предупреждение",
    "info": "информация",
    "unknown": "неизвестно",
}


def _severity(value: str) -> str:
    key = (value or "").strip().lower()
    if not key:
        return "неизвестно"
    return SEVERITY_LABELS.get(key, value)


def _trim(text: str) -> str:
    if len(text) <= MAX_MESSAGE_CHARS:
        return text
    return text[: MAX_MESSAGE_CHARS - 1] + "…"


def format_firing(alert: Alert) -> str:
    lines = [
        "🔥 LeadGuard: АЛЕРТ СРАБОТАЛ",
        f"Алерт: {alert.name}",
        f"Важность: {_severity(alert.severity)}",
        f"Активен с: {_utc(alert.active_at)}",
    ]
    summary = alert.annotations.get("summary")
    description = alert.annotations.get("description")
    if summary:
        lines.append(f"Кратко: {summary}")
    if description:
        lines.append(f"Описание: {description}")
    return _trim("\n".join(lines))


def format_recovery(record: Mapping[str, str]) -> str:
    return _trim(
        "\n".join(
            [
                "✅ LeadGuard: ВОССТАНОВЛЕНО",
                f"Алерт: {record.get('name', 'неизвестно')}",
                f"Важность: {_severity(record.get('severity', 'unknown'))}",
                f"Был активен с: {_utc(record.get('active_at', ''))}",
            ]
        )
    )


def format_baseline(firing: list[Alert]) -> str:
    if not firing:
        return "✅ LeadGuard: Telegram-алерты подключены. Активных алертов нет."
    names = ", ".join(sorted({alert.name for alert in firing}))
    return (
        "✅ LeadGuard: Telegram-алерты подключены. "
        f"Сейчас активны: {len(firing)} ({names}). "
        "Дальше буду присылать только новые срабатывания и восстановления."
    )


def _record(alert: Alert, now: datetime) -> dict[str, str]:
    return {
        "name": alert.name,
        "severity": alert.severity,
        "active_at": alert.active_at,
        "notified_at": now.isoformat(),
    }


def plan_notifications(
    state: NotifierState, alerts: list[Alert], now: datetime
) -> tuple[NotifierState, list[str]]:
    """Return the next state and the messages that should be delivered."""

    firing = {alert.fingerprint: alert for alert in alerts if alert.state == "firing"}

    if not state.initialized:
        baseline = [format_baseline(list(firing.values()))]
        recorded = {fingerprint: _record(alert, now) for fingerprint, alert in firing.items()}
        return NotifierState(alerts=recorded, initialized=True), baseline

    messages: list[str] = []
    recorded = dict(state.alerts)

    for fingerprint, alert in firing.items():
        if fingerprint not in recorded:
            messages.append(format_firing(alert))
            recorded[fingerprint] = _record(alert, now)

    for fingerprint, record in list(recorded.items()):
        if fingerprint not in firing:
            messages.append(format_recovery(record))
            del recorded[fingerprint]

    return NotifierState(alerts=recorded, initialized=True), messages


def load_state(path: Path) -> NotifierState:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return NotifierState(initialized=False)
    except (OSError, ValueError) as exc:
        LOGGER.warning("cannot read alert state %s: %s; starting fresh", path, exc)
        return NotifierState(initialized=False)

    if not isinstance(raw, dict) or not isinstance(raw.get("alerts"), dict):
        return NotifierState(initialized=False)
    recorded = {
        str(fingerprint): record for fingerprint, record in raw["alerts"].items() if isinstance(record, dict)
    }
    return NotifierState(alerts=recorded, initialized=True)


def save_state(path: Path, state: NotifierState) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    payload = {"version": 1, "alerts": state.alerts}
    temporary.write_text(json.dumps(payload, ensure_ascii=False, sort_keys=True), encoding="utf-8")
    os.chmod(temporary, 0o600)
    os.replace(temporary, path)


class TelegramClient:
    """Minimal Telegram Bot API client with token-safe errors."""

    def __init__(
        self,
        token: str,
        chat_id: str,
        *,
        api_ip: str = "",
        http: httpx.Client | None = None,
    ) -> None:
        if not token or ":" not in token:
            raise ValueError("TELEGRAM_BOT_TOKEN is missing or malformed")
        if not chat_id:
            raise ValueError("TELEGRAM_CHAT_ID is missing")
        self._token = token
        self._chat_id = chat_id
        self._api_ip = api_ip.strip()
        self._http = http or httpx.Client(timeout=10.0)

    def __repr__(self) -> str:
        return "TelegramClient(token=<redacted>, chat_id=<redacted>)"

    def send(self, text: str) -> None:
        payload = {
            "chat_id": self._chat_id,
            "text": text,
            "disable_web_page_preview": True,
        }
        headers: dict[str, str] = {}
        extensions: dict[str, str] = {}
        if self._api_ip:
            # Some restricted networks return a blocked API address through
            # DNS. Connecting to a reachable Telegram IP keeps TLS verification
            # intact by sending the real hostname as SNI and Host.
            url = f"https://{self._api_ip}/bot{self._token}/sendMessage"
            headers["Host"] = "api.telegram.org"
            extensions["sni_hostname"] = "api.telegram.org"
        else:
            url = f"https://api.telegram.org/bot{self._token}/sendMessage"
        try:
            response = self._http.post(url, json=payload, headers=headers, extensions=extensions)
        except httpx.HTTPError as exc:
            raise TelegramError(f"Telegram request failed: {type(exc).__name__}") from None

        if response.status_code >= 400:
            description = ""
            try:
                body = response.json()
            except ValueError:
                body = None
            if isinstance(body, dict):
                description = str(body.get("description", ""))[:200]
            raise TelegramError(f"Telegram HTTP {response.status_code}: {description or 'request rejected'}")

        try:
            body = response.json()
        except ValueError:
            raise TelegramError("Telegram returned non-JSON response") from None
        if not isinstance(body, dict) or body.get("ok") is not True:
            raise TelegramError("Telegram did not confirm ok=true")


def fetch_alerts(prometheus_url: str, *, http: httpx.Client | None = None) -> list[Alert]:
    client = http or httpx.Client(timeout=10.0)
    try:
        response = client.get(f"{prometheus_url.rstrip('/')}/api/v1/alerts")
        response.raise_for_status()
        return parse_alerts(response.json())
    except httpx.HTTPError as exc:
        raise RuntimeError(f"Prometheus request failed: {type(exc).__name__}") from None


def run_once(config: NotifierConfig, client: TelegramClient) -> int:
    state = load_state(config.state_path)
    alerts = fetch_alerts(config.prometheus_url)
    next_state, messages = plan_notifications(state, alerts, datetime.now(UTC))
    for message in messages:
        client.send(message)
    if messages or next_state != state:
        save_state(config.state_path, next_state)
    LOGGER.info("checked %d alerts, sent %d messages", len(alerts), len(messages))
    return len(messages)


class _TokenRedactionFilter(logging.Filter):
    """Remove bot tokens from any log message that still carries one."""

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        if TOKEN_PATTERN.search(message):
            record.msg = TOKEN_PATTERN.sub("bot<redacted>", message)
            record.args = ()
        return True


def configure_logging() -> None:
    """Set up journal-friendly logging without request URLs.

    ``httpx`` logs every request URL at INFO level, and the Telegram Bot API
    puts the token in the path. Those loggers are therefore kept at WARNING,
    and a redaction filter on every handler is a second line of defence.
    """

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    redaction = _TokenRedactionFilter()
    for handler in logging.getLogger().handlers:
        handler.addFilter(redaction)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Send Prometheus alerts to Telegram")
    parser.add_argument("--once", action="store_true", help="poll once and exit")
    parser.add_argument("--test-message", action="store_true", help="send one test message and exit")
    args = parser.parse_args(argv)

    configure_logging()
    config = NotifierConfig.from_env()
    client = TelegramClient(config.token, config.chat_id, api_ip=config.api_ip)

    if args.test_message:
        client.send("✅ LeadGuard: тестовое сообщение. Telegram-алерты настроены.")
        LOGGER.info("test message delivered")
        return 0

    if args.once:
        run_once(config, client)
        return 0

    while True:
        try:
            run_once(config, client)
        except (TelegramError, RuntimeError, ValueError) as exc:
            LOGGER.error("alert poll failed: %s", exc)
        time.sleep(config.poll_seconds)


if __name__ == "__main__":
    raise SystemExit(main())
