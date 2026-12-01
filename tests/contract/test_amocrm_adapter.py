"""Contract tests for the real amoCRM API v4 adapter (no network)."""

from __future__ import annotations

import json
import uuid
from types import SimpleNamespace

import httpx
import pytest

from app.adapters.crm.amocrm import AmoCRMAdapter, compose_name, trace_marker
from app.adapters.crm.base import (
    AUTH,
    CREATED,
    FOUND,
    MALFORMED,
    MISMATCH,
    MISSING,
    RATE_LIMITED,
    REJECTED,
    SERVER_ERROR,
    TIMEOUT,
    VERIFIED,
)
from app.adapters.crm.factory import build_adapter
from app.core.errors import ConfigurationError

TOKEN = "test-long-lived-token"
BASE = "https://example.amocrm.ru"


def _payload() -> dict[str, str]:
    return {
        "name": "Иван Тестов",
        "phone": "+7 900 000-00-00",
        "email": "lead@example.test",
        "comment": "Синтетическая заявка",
        "amount": "1500",
        "unknown_field": "must not be sent",
    }


class Recorder:
    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.bodies: list[dict] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.content:
            try:
                self.bodies.append(json.loads(request.content))
            except ValueError:
                self.bodies.append({})
        return self.route(request)

    def route(self, request: httpx.Request) -> httpx.Response:  # pragma: no cover - overridden
        raise AssertionError(f"unexpected request {request.method} {request.url}")


def _adapter(handler, *, pipeline_id: int | None = 11555110, status_id: int | None = 1, mapping=None):
    return AmoCRMAdapter(
        base_url=BASE,
        access_token=TOKEN,
        mapping=mapping if mapping is not None else {},
        timeout=2.0,
        pipeline_id=pipeline_id,
        status_id=status_id,
        transport=httpx.MockTransport(handler),
    )


def _happy_path(trace_id: str) -> Recorder:
    recorder = Recorder()

    def route(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "POST" and path == "/api/v4/leads":
            return httpx.Response(
                200, json={"_embedded": {"leads": [{"id": 555, "request_id": "0"}]}}
            )
        if request.method == "POST" and path == "/api/v4/leads/555/notes":
            return httpx.Response(200, json={"_embedded": {"notes": [{"id": 9}]}})
        if request.method == "GET" and path == "/api/v4/leads/555":
            return httpx.Response(
                200,
                json={
                    "id": 555,
                    "name": compose_name("Иван Тестов", trace_id),
                    "price": 1500,
                    "pipeline_id": 11555110,
                    "status_id": 1,
                },
            )
        if request.method == "GET" and path == "/api/v4/leads/555/notes":
            text = (
                "LeadGuard trace: "
                + trace_id
                + "\nТелефон: +7 900 000-00-00\nEmail: lead@example.test"
                + "\nКомментарий: Синтетическая заявка"
            )
            return httpx.Response(200, json={"_embedded": {"notes": [{"params": {"text": text}}]}})
        return httpx.Response(418, json={"detail": path})

    recorder.route = route
    return recorder


def test_create_sends_lead_note_and_authorizes() -> None:
    trace_id = uuid.uuid4().hex
    recorder = _happy_path(trace_id)
    adapter = _adapter(recorder)
    try:
        result = adapter.create_lead(_payload(), trace_id)
    finally:
        adapter.close()

    assert result.kind == CREATED
    assert result.crm_id == "555"
    assert result.evidence["note_created"] is True
    lead_request, note_request = recorder.requests[0], recorder.requests[1]
    assert lead_request.headers["authorization"] == f"Bearer {TOKEN}"
    assert note_request.url.path == "/api/v4/leads/555/notes"
    lead_body = recorder.bodies[0][0]
    assert lead_body["name"] == f"Иван Тестов {trace_marker(trace_id)}"
    assert lead_body["price"] == 1500
    assert lead_body["pipeline_id"] == 11555110
    assert lead_body["status_id"] == 1
    assert "unknown_field" not in json.dumps(lead_body)
    note_text = recorder.bodies[1][0]["params"]["text"]
    assert trace_id in note_text
    assert "+7 900 000-00-00" in note_text


def test_verify_uses_create_id_and_checks_fields_and_note() -> None:
    trace_id = uuid.uuid4().hex
    recorder = _happy_path(trace_id)
    adapter = _adapter(recorder)
    try:
        created = adapter.create_lead(_payload(), trace_id)
        verified = adapter.verify_delivery(trace_id, _payload())
    finally:
        adapter.close()

    assert created.kind == CREATED
    assert verified.kind == VERIFIED
    assert verified.crm_id == "555"
    # No search request: the create response id is trusted for the first check.
    assert all("query=" not in str(r.url) for r in recorder.requests)


def test_find_by_trace_marker_in_search_results() -> None:
    trace_id = uuid.uuid4().hex

    def route(request: httpx.Request) -> httpx.Response:
        assert request.url.params["query"] == f"LG{trace_id}"
        return httpx.Response(
            200,
            json={
                "_embedded": {
                    "leads": [
                        {"id": 1, "name": "Другая сделка"},
                        {"id": 777, "name": compose_name("Клиент", trace_id)},
                    ]
                }
            },
        )

    adapter = _adapter(route)
    try:
        found = adapter.find_by_external_id(trace_id)
    finally:
        adapter.close()
    assert found.kind == FOUND
    assert found.crm_id == "777"


def test_search_without_trace_marker_is_missing() -> None:
    def route(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"_embedded": {"leads": [{"id": 1, "name": "Другая"}]}})

    adapter = _adapter(route)
    try:
        result = adapter.find_by_external_id(uuid.uuid4().hex)
    finally:
        adapter.close()
    assert result.kind == MISSING


def test_empty_search_is_missing() -> None:
    def route(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(204)

    adapter = _adapter(route)
    try:
        result = adapter.find_by_external_id(uuid.uuid4().hex)
    finally:
        adapter.close()
    assert result.kind == MISSING


@pytest.mark.parametrize(
    ("status", "expected_kind"),
    [(401, AUTH), (403, "forbidden"), (400, REJECTED), (422, REJECTED)],
)
def test_error_status_mapping(status: int, expected_kind: str) -> None:
    def route(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={"detail": "nope"})

    adapter = _adapter(route)
    try:
        result = adapter.create_lead(_payload(), uuid.uuid4().hex)
    finally:
        adapter.close()
    assert result.kind == expected_kind
    assert "nope" in json.dumps(result.safe_response, ensure_ascii=False)


def test_rate_limit_carries_retry_after() -> None:
    def route(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"Retry-After": "7"})

    adapter = _adapter(route)
    try:
        result = adapter.create_lead(_payload(), uuid.uuid4().hex)
    finally:
        adapter.close()
    assert result.kind == RATE_LIMITED
    assert result.retry_after == 7
    assert result.retryable is True


def test_server_error_is_ambiguous() -> None:
    def route(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(502)

    adapter = _adapter(route)
    try:
        result = adapter.create_lead(_payload(), uuid.uuid4().hex)
    finally:
        adapter.close()
    assert result.kind == SERVER_ERROR
    assert result.ambiguous is True


def test_timeout_is_ambiguous() -> None:
    def route(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("slow")

    adapter = _adapter(route)
    try:
        result = adapter.create_lead(_payload(), uuid.uuid4().hex)
    finally:
        adapter.close()
    assert result.kind == TIMEOUT
    assert result.ambiguous is True


def test_create_response_without_id_is_malformed() -> None:
    def route(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"ok": True})

    adapter = _adapter(route)
    try:
        result = adapter.create_lead(_payload(), uuid.uuid4().hex)
    finally:
        adapter.close()
    assert result.kind == MALFORMED
    assert result.ambiguous is True


def test_non_numeric_amount_is_rejected_without_request() -> None:
    calls = []

    def route(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(500)

    adapter = _adapter(route)
    payload = {**_payload(), "amount": "сто рублей"}
    try:
        result = adapter.create_lead(payload, uuid.uuid4().hex)
    finally:
        adapter.close()
    assert result.kind == REJECTED
    assert calls == []


def test_name_mismatch_is_detected() -> None:
    trace_id = uuid.uuid4().hex

    def route(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "POST" and path == "/api/v4/leads":
            return httpx.Response(200, json={"_embedded": {"leads": [{"id": 42}]}})
        if request.method == "POST" and path.endswith("/notes"):
            return httpx.Response(200, json={"ok": True})
        if path == "/api/v4/leads/42":
            return httpx.Response(200, json={"id": 42, "name": "Другое имя", "price": 1500})
        return httpx.Response(418)

    adapter = _adapter(route)
    try:
        adapter.create_lead(_payload(), trace_id)
        result = adapter.verify_delivery(trace_id, _payload())
    finally:
        adapter.close()
    assert result.kind == MISMATCH
    assert result.safe_response["mismatched_field"] == "name"


def test_missing_note_text_is_mismatch() -> None:
    trace_id = uuid.uuid4().hex

    def route(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "POST" and path == "/api/v4/leads":
            return httpx.Response(200, json={"_embedded": {"leads": [{"id": 42}]}})
        if request.method == "POST" and path.endswith("/notes"):
            return httpx.Response(200, json={"ok": True})
        if path == "/api/v4/leads/42":
            return httpx.Response(
                200,
                json={"id": 42, "name": compose_name("Иван Тестов", trace_id), "price": 1500},
            )
        if path == "/api/v4/leads/42/notes":
            return httpx.Response(200, json={"_embedded": {"notes": [{"params": {"text": "без данных"}}]}})
        return httpx.Response(418)

    adapter = _adapter(route)
    try:
        adapter.create_lead(_payload(), trace_id)
        result = adapter.verify_delivery(trace_id, _payload())
    finally:
        adapter.close()
    assert result.kind == MISMATCH
    assert result.safe_response["mismatched_field"] == "note.phone"


def test_unreadable_note_is_unavailable_not_mismatch() -> None:
    trace_id = uuid.uuid4().hex

    def route(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "POST" and path == "/api/v4/leads":
            return httpx.Response(200, json={"_embedded": {"leads": [{"id": 42}]}})
        if request.method == "POST" and path.endswith("/notes"):
            return httpx.Response(200, json={"ok": True})
        if path == "/api/v4/leads/42":
            return httpx.Response(200, json={"id": 42, "name": compose_name("Иван Тестов", trace_id)})
        if path == "/api/v4/leads/42/notes":
            return httpx.Response(200, json={"_embedded": {"notes": []}})
        return httpx.Response(418)

    adapter = _adapter(route)
    try:
        adapter.create_lead(_payload(), trace_id)
        result = adapter.verify_delivery(trace_id, _payload())
    finally:
        adapter.close()
    assert result.kind not in {VERIFIED, MISMATCH}
    assert result.ambiguous is True


def test_check_connection_uses_account_endpoint() -> None:
    def route(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v4/account"
        return httpx.Response(200, json={"id": 1})

    adapter = _adapter(route)
    try:
        result = adapter.check_connection()
    finally:
        adapter.close()
    assert result.kind == VERIFIED


def test_compose_name_is_bounded() -> None:
    trace_id = "a" * 32
    name = compose_name("Ж" * 500, trace_id)
    assert len(name) <= 200
    assert name.endswith(trace_marker(trace_id))


# -- factory ---------------------------------------------------------------


def _settings(**overrides):
    base = {
        "crm_amocrm_base_url": BASE,
        "crm_amocrm_access_token": TOKEN,
        "crm_amocrm_pipeline_id": 0,
        "crm_amocrm_status_id": 0,
        "delivery_http_timeout_seconds": 3.0,
        "is_production": False,
        "emulator_enabled": False,
        "crm_emulator_url": "http://127.0.0.1:8100",
        "crm_emulator_control_token": "",
    }
    base.update(overrides)
    return SimpleNamespace(**base)


def _integration(**config) -> object:
    from app.db.models import Integration

    return Integration(
        company_id=uuid.uuid4(),
        source_id=uuid.uuid4(),
        name="amoCRM",
        crm_type="amocrm",
        mapping={"name": "name", "amount": "amount"},
        config=config,
        status="ACTIVE",
    )


def test_factory_builds_amocrm_adapter_from_env_token(monkeypatch) -> None:
    monkeypatch.setattr("app.adapters.crm.factory.get_settings", lambda: _settings())
    adapter = build_adapter(_integration(pipeline_id=11555110, status_id=1))
    try:
        assert isinstance(adapter, AmoCRMAdapter)
        assert adapter.pipeline_id == 11555110
        assert adapter.status_id == 1
        assert adapter.base_url == BASE
    finally:
        adapter.close()


def test_factory_rejects_foreign_host(monkeypatch) -> None:
    monkeypatch.setattr(
        "app.adapters.crm.factory.get_settings",
        lambda: _settings(crm_amocrm_base_url="https://evil.example.com"),
    )
    with pytest.raises(ConfigurationError):
        build_adapter(_integration())


def test_factory_rejects_plain_http(monkeypatch) -> None:
    monkeypatch.setattr(
        "app.adapters.crm.factory.get_settings",
        lambda: _settings(crm_amocrm_base_url="http://example.amocrm.ru"),
    )
    with pytest.raises(ConfigurationError):
        build_adapter(_integration())


def test_factory_requires_token(monkeypatch) -> None:
    monkeypatch.setattr(
        "app.adapters.crm.factory.get_settings", lambda: _settings(crm_amocrm_access_token="")
    )
    with pytest.raises(ConfigurationError):
        build_adapter(_integration())


def test_factory_uses_secret_ref_when_present(monkeypatch) -> None:
    monkeypatch.setattr(
        "app.adapters.crm.factory.get_settings", lambda: _settings(crm_amocrm_access_token="")
    )
    monkeypatch.setattr(
        "app.adapters.crm.factory.get_secret_store",
        lambda: SimpleNamespace(resolve=lambda ref: "env-token" if ref == "env:AMO" else ""),
    )
    integration = _integration()
    integration.secret_ref = "env:AMO"
    adapter = build_adapter(integration)
    try:
        assert isinstance(adapter, AmoCRMAdapter)
    finally:
        adapter.close()