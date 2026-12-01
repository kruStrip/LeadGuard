"""Telegram alert notifier: parsing, deduplication and token-safe errors."""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from app.modules.notifications.telegram import (
    Alert,
    NotifierState,
    TelegramClient,
    TelegramError,
    _TokenRedactionFilter,
    configure_logging,
    format_baseline,
    format_firing,
    format_recovery,
    load_state,
    parse_alerts,
    plan_notifications,
    save_state,
)

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


def _alert(
    name: str = "LeadGuardApiDown",
    *,
    state: str = "firing",
    severity: str = "critical",
    instance: str = "127.0.0.1:8000",
) -> Alert:
    return Alert(
        labels={
            "alertname": name,
            "severity": severity,
            "instance": instance,
            "job": "leadguard-api",
        },
        annotations={
            "summary": "LeadGuard API is not scrapeable",
            "description": "The API target has been down for 2 minutes.",
        },
        state=state,
        active_at="2026-12-01T11:58:00Z",
    )


def _payload(*alerts: Alert) -> dict[str, object]:
    return {
        "status": "success",
        "data": {
            "alerts": [
                {
                    "labels": dict(alert.labels),
                    "annotations": dict(alert.annotations),
                    "state": alert.state,
                    "activeAt": alert.active_at,
                }
                for alert in alerts
            ]
        },
    }


def test_parse_alerts_ignores_malformed_items() -> None:
    payload = _payload(_alert(), _alert("Other", instance="other"))
    data = payload["data"]
    assert isinstance(data, dict)
    data["alerts"].append({"labels": "broken"})  # type: ignore[union-attr]

    alerts = parse_alerts(payload)

    assert [alert.name for alert in alerts] == ["LeadGuardApiDown", "Other"]
    assert alerts[0].severity == "critical"
    assert alerts[0].active_at == "2026-12-01T11:58:00Z"


def test_parse_alerts_rejects_unsuccessful_response() -> None:
    with pytest.raises(ValueError):
        parse_alerts({"status": "error", "data": {"alerts": []}})
    with pytest.raises(ValueError):
        parse_alerts({"status": "success", "data": {}})


def test_fingerprint_is_stable_and_label_sensitive() -> None:
    first = _alert()
    same = _alert()
    other = _alert(instance="127.0.0.1:8001")

    assert first.fingerprint == same.fingerprint
    assert first.fingerprint != other.fingerprint
    assert len(first.fingerprint) == 16


def test_first_run_sends_baseline_and_does_not_repeat() -> None:
    alert = _alert()
    state, messages = plan_notifications(NotifierState(initialized=False), [alert], NOW)

    assert len(messages) == 1
    assert "Telegram-алерты подключены" in messages[0]
    assert "LeadGuardApiDown" in messages[0]
    assert alert.fingerprint in state.alerts
    assert state.initialized is True

    next_state, next_messages = plan_notifications(state, [alert], NOW)

    assert next_messages == []
    assert next_state.alerts == state.alerts


def test_new_firing_and_recovery_are_emitted_once() -> None:
    state = NotifierState(alerts={}, initialized=True)
    alert = _alert()

    firing_state, firing_messages = plan_notifications(state, [alert], NOW)
    assert len(firing_messages) == 1
    assert firing_messages[0].startswith("🔥 LeadGuard: АЛЕРТ СРАБОТАЛ")
    assert "LeadGuardApiDown" in firing_messages[0]

    unchanged_state, unchanged_messages = plan_notifications(firing_state, [alert], NOW)
    assert unchanged_messages == []
    assert unchanged_state.alerts == firing_state.alerts

    recovered_state, recovered_messages = plan_notifications(unchanged_state, [], NOW)
    assert len(recovered_messages) == 1
    assert recovered_messages[0].startswith("✅ LeadGuard: ВОССТАНОВЛЕНО")
    assert "LeadGuardApiDown" in recovered_messages[0]
    assert recovered_state.alerts == {}


def test_pending_alert_is_not_reported_until_firing() -> None:
    pending = _alert(state="pending")
    state, messages = plan_notifications(NotifierState(alerts={}, initialized=True), [pending], NOW)
    assert messages == []
    assert state.alerts == {}

    firing = _alert(state="firing")
    state, messages = plan_notifications(state, [firing], NOW)
    assert len(messages) == 1
    assert "АЛЕРТ СРАБОТАЛ" in messages[0]


def test_message_formats_include_annotations_and_utc_time() -> None:
    firing = format_firing(_alert())
    assert "Важность: критично" in firing
    assert "Активен с: 2026-12-01 11:58 UTC" in firing
    assert "Кратко: LeadGuard API is not scrapeable" in firing

    recovery = format_recovery({"name": "LeadGuardApiDown", "severity": "critical"})
    assert "ВОССТАНОВЛЕНО" in recovery
    assert "LeadGuardApiDown" in recovery

    baseline = format_baseline([])
    assert "Активных алертов нет" in baseline


def test_state_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "alerts.json"
    state = NotifierState(alerts={"abc": {"name": "LeadGuardApiDown"}}, initialized=True)

    save_state(path, state)

    assert load_state(path).alerts == state.alerts
    assert path.stat().st_mode & 0o777 == 0o600
    assert json.loads(path.read_text(encoding="utf-8"))["version"] == 1


def test_missing_state_is_not_initialized(tmp_path: Path) -> None:
    state = load_state(tmp_path / "absent.json")
    assert state.initialized is False
    assert state.alerts == {}


class _FakeResponse:
    def __init__(self, status_code: int, body: dict[str, object]) -> None:
        self.status_code = status_code
        self._body = body

    def json(self) -> dict[str, object]:
        return self._body


class _FakeHttp:
    def __init__(self, response: _FakeResponse) -> None:
        self.response = response
        self.calls: list[tuple[str, dict[str, object]]] = []
        self.headers: dict[str, str] = {}
        self.extensions: dict[str, str] = {}

    def post(
        self,
        url: str,
        json: dict[str, object],
        headers: dict[str, str] | None = None,
        extensions: dict[str, str] | None = None,
    ) -> _FakeResponse:
        self.calls.append((url, json))
        self.headers = headers or {}
        self.extensions = extensions or {}
        return self.response


def test_telegram_client_sends_expected_payload() -> None:
    http = _FakeHttp(_FakeResponse(200, {"ok": True}))
    client = TelegramClient("123:secret-token", "42", http=http)  # type: ignore[arg-type]

    client.send("hello")

    url, payload = http.calls[0]
    assert url.endswith("/sendMessage")
    assert "secret-token" in url
    assert payload["chat_id"] == "42"
    assert payload["text"] == "hello"
    assert payload["disable_web_page_preview"] is True
    assert "secret-token" not in repr(client)


def test_telegram_client_uses_fixed_ip_with_real_sni_and_host() -> None:
    http = _FakeHttp(_FakeResponse(200, {"ok": True}))
    client = TelegramClient("123:secret-token", "42", api_ip="149.154.167.220", http=http)  # type: ignore[arg-type]

    client.send("hello")

    url, _ = http.calls[0]
    assert url.startswith("https://149.154.167.220/bot")
    assert http.headers["Host"] == "api.telegram.org"
    assert http.extensions["sni_hostname"] == "api.telegram.org"


def test_telegram_error_does_not_leak_token() -> None:
    http = _FakeHttp(_FakeResponse(401, {"ok": False, "description": "Unauthorized"}))
    client = TelegramClient("123:secret-token", "42", http=http)  # type: ignore[arg-type]

    with pytest.raises(TelegramError) as error:
        client.send("hello")

    assert "401" in str(error.value)
    assert "secret-token" not in str(error.value)


def test_network_error_does_not_leak_token() -> None:
    class _Broken:
        def post(
            self,
            url: str,
            json: dict[str, object],
            headers: dict[str, str] | None = None,
            extensions: dict[str, str] | None = None,
        ) -> _FakeResponse:
            raise httpx.ConnectError(f"cannot connect to {url}")

    client = TelegramClient("123:secret-token", "42", http=_Broken())  # type: ignore[arg-type]

    with pytest.raises(TelegramError) as error:
        client.send("hello")

    assert "secret-token" not in str(error.value)
    assert "ConnectError" in str(error.value)


def test_configure_logging_quiets_request_url_loggers() -> None:
    configure_logging()

    assert logging.getLogger("httpx").level == logging.WARNING
    assert logging.getLogger("httpcore").level == logging.WARNING


def test_token_is_redacted_from_log_records() -> None:
    record = logging.LogRecord(
        name="httpx",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="HTTP Request: POST https://149.154.167.220/bot123456:secret-token-value-1234567890/sendMessage",
        args=(),
        exc_info=None,
    )

    assert _TokenRedactionFilter().filter(record) is True
    assert "secret-token-value-1234567890" not in record.getMessage()
    assert "bot<redacted>" in record.getMessage()
