"""Source simulator contract: signed traffic and explicit fault modes."""

from __future__ import annotations

import httpx
import pytest
from simulators import source_simulator


def _url(seeded) -> str:
    return f"http://testserver/api/v1/ingest/{seeded.source.id}"


def test_ok_event_is_accepted(client, seeded) -> None:
    body = source_simulator.build_body("sim-ok-1", source_simulator.build_payload(0))
    status, data = source_simulator.send(client, _url(seeded), "test-source-secret", body)
    assert status == 201
    assert data["outcome"] == "accepted"
    assert data["trace_id"]


def test_duplicate_event_is_idempotent(client, seeded) -> None:
    body = source_simulator.build_body("sim-dup-1", source_simulator.build_payload(1))
    first_status, first = source_simulator.send(client, _url(seeded), "test-source-secret", body)
    second_status, second = source_simulator.send(client, _url(seeded), "test-source-secret", body)
    assert first_status == 201
    assert second_status == 200
    assert first["lead_id"] == second["lead_id"]
    assert second["outcome"] == "duplicate"


def test_conflicting_payload_is_refused(client, seeded) -> None:
    body = source_simulator.build_body("sim-conflict-1", source_simulator.build_payload(2))
    assert source_simulator.send(client, _url(seeded), "test-source-secret", body)[0] == 201

    conflict_body = source_simulator.build_body(
        "sim-conflict-1", {**source_simulator.build_payload(2), "comment": "другая версия"}
    )
    status, data = source_simulator.send(client, _url(seeded), "test-source-secret", conflict_body)
    assert status == 409
    assert data["outcome"] == "conflict"


def test_signature_and_timestamp_faults_are_rejected(client, seeded) -> None:
    body = source_simulator.build_body("sim-bad-sig-1", source_simulator.build_payload(3))
    status, data = source_simulator.send(
        client, _url(seeded), "test-source-secret", body, fault="bad_signature"
    )
    assert status == 401
    assert data["error"]["code"] == "signature_mismatch"

    stale = source_simulator.build_body("sim-stale-1", source_simulator.build_payload(4))
    status, data = source_simulator.send(
        client, _url(seeded), "test-source-secret", stale, fault="stale_timestamp"
    )
    assert status == 401
    assert data["error"]["code"] in {"stale_timestamp", "timestamp_out_of_window"}


def test_payload_and_json_faults_are_rejected(client, seeded) -> None:
    bad_payload = source_simulator.build_body("sim-bad-payload-1", {"comment": ""})
    status, data = source_simulator.send(client, _url(seeded), "test-source-secret", bad_payload)
    assert status == 422
    assert data["error"]["code"] == "validation_failed"

    bad_json = b'{"source_event_id": "broken"'
    status, data = source_simulator.send(client, _url(seeded), "test-source-secret", bad_json)
    assert status == 422
    assert data["error"]["code"] == "validation_failed"


def test_source_keeps_event_when_leadguard_is_unreachable() -> None:
    body = source_simulator.build_body("sim-offline-1", source_simulator.build_payload(5))
    with httpx.Client(timeout=0.2) as offline, pytest.raises(httpx.HTTPError):
        source_simulator.send(offline, "http://127.0.0.1:1/api/v1/ingest/x", "secret", body)
