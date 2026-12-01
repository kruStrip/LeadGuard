"""CRM adapter contract against the emulator, including fault mapping."""

from __future__ import annotations

import uuid

import httpx
import pytest

from app.adapters.crm.base import (
    AUTH,
    CREATED,
    FOUND,
    MALFORMED,
    MISMATCH,
    MISSING,
    RATE_LIMITED,
    SERVER_ERROR,
    TIMEOUT,
    VERIFIED,
    mapped_fields,
)
from app.adapters.crm.emulator import EmulatorCRMAdapter


def _adapter(emulator, *, timeout: float = 2.0) -> EmulatorCRMAdapter:
    return EmulatorCRMAdapter(
        base_url=emulator.url,
        mapping={"name": "name", "phone": "phone", "email": "email", "comment": "comment"},
        timeout=timeout,
        control_token="emulator-control-dev-token",
    )


def _payload() -> dict[str, str]:
    return {
        "name": "Иван Эмулятор",
        "phone": "+7 900 111-22-33",
        "email": "emulator@example.test",
        "comment": "Синтетика",
        "unknown_field": "must not be sent",
    }


def test_connection_and_create_find_verify(emulator) -> None:
    emulator.reset()
    adapter = _adapter(emulator)
    try:
        health = adapter.check_connection()
        assert health.kind == VERIFIED
        assert health.http_code == 200

        external_id = f"adapter-{uuid.uuid4().hex}"
        created = adapter.create_lead(_payload(), external_id)
        assert created.kind == CREATED
        assert created.http_code == 201
        assert created.crm_id
        assert created.safe_response["external_id"] == external_id

        found = adapter.find_by_external_id(external_id)
        assert found.kind == FOUND
        assert found.crm_id == created.crm_id

        verified = adapter.verify_delivery(external_id, mapped_fields(_payload(), adapter.mapping))
        assert verified.kind == VERIFIED
        assert verified.crm_id == created.crm_id

        missing = adapter.find_by_external_id(f"missing-{uuid.uuid4().hex}")
        assert missing.kind == MISSING
        assert missing.http_code == 404
    finally:
        adapter.close()


def test_create_is_idempotent_by_external_id(emulator) -> None:
    emulator.reset()
    adapter = _adapter(emulator)
    try:
        external_id = f"idem-{uuid.uuid4().hex}"
        first = adapter.create_lead(_payload(), external_id)
        second = adapter.create_lead({**_payload(), "comment": "другое"}, external_id)
        assert first.crm_id == second.crm_id
        assert emulator.lead_count() == 1
    finally:
        adapter.close()


@pytest.mark.parametrize(
    ("fault", "kind", "http_code", "ambiguous"),
    [
        ("auth_401", AUTH, 401, False),
        ("server_error", SERVER_ERROR, 500, True),
        ("rate_429", RATE_LIMITED, 429, False),
    ],
)
def test_fault_modes_map_to_safe_results(emulator, fault, kind, http_code, ambiguous) -> None:
    emulator.reset()
    emulator.fault(fault)
    adapter = _adapter(emulator)
    try:
        result = adapter.create_lead(_payload(), f"fault-{fault}-{uuid.uuid4().hex}")
        assert result.kind == kind
        assert result.http_code == http_code
        assert result.ambiguous is ambiguous
        if fault == "rate_429":
            assert result.retryable is True
            assert result.retry_after == 1
        assert result.safe_response["code"] == fault
    finally:
        adapter.close()


def test_timeout_after_create_is_ambiguous(emulator) -> None:
    emulator.reset()
    external_id = f"timeout-{uuid.uuid4().hex}"
    emulator.fault("timeout_after_create", external_id=external_id)
    adapter = _adapter(emulator, timeout=0.05)
    try:
        result = adapter.create_lead(_payload(), external_id)
        assert result.kind == TIMEOUT
        assert result.ambiguous is True
        assert result.retryable is False
        # The record exists even though the client saw a timeout.
        assert emulator.lead_count() == 1
    finally:
        adapter.close()


def test_verify_missing_and_mismatch(emulator) -> None:
    emulator.reset()
    adapter = _adapter(emulator)
    try:
        external_id = f"verify-{uuid.uuid4().hex}"
        assert adapter.create_lead(_payload(), external_id).kind == CREATED

        emulator.fault("verify_missing", external_id=external_id)
        missing = adapter.verify_delivery(external_id, {"name": "Иван Эмулятор"})
        assert missing.kind == MISSING

        emulator.fault("verify_mismatch", external_id=external_id)
        mismatch = adapter.verify_delivery(external_id, {"name": "Иван Эмулятор"})
        assert mismatch.kind == MISMATCH
        assert mismatch.safe_response["mismatched_field"] == "name"
    finally:
        adapter.close()


def test_success_without_identifier_is_malformed(emulator) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(201, json={"status": "created"})

    adapter = EmulatorCRMAdapter(
        base_url=emulator.url,
        mapping={},
        timeout=1.0,
        transport=httpx.MockTransport(handler),
    )
    try:
        result = adapter.create_lead({"name": "Без ID"}, f"malformed-{uuid.uuid4().hex}")
        assert result.kind == MALFORMED
        assert result.ambiguous is True
        assert result.http_code == 201
    finally:
        adapter.close()


def test_safe_response_scrubs_sensitive_fields(emulator) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            201,
            json={"id": "crm-1", "external_id": "ext-1", "token": "super-secret", "password": "x"},
        )

    adapter = EmulatorCRMAdapter(base_url=emulator.url, mapping={}, transport=httpx.MockTransport(handler))
    try:
        result = adapter.create_lead({"name": "Секрет"}, "ext-1")
        assert result.kind == CREATED
        assert "token" not in result.safe_response
        assert "password" not in result.safe_response
        assert "super-secret" not in str(result.safe_response)
    finally:
        adapter.close()


def test_unmapped_fields_are_not_forwarded(emulator) -> None:
    emulator.reset()
    adapter = _adapter(emulator)
    try:
        expected = mapped_fields(_payload(), adapter.mapping)
        assert "unknown_field" not in expected
        assert expected["name"] == "Иван Эмулятор"
    finally:
        adapter.close()
