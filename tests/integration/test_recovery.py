"""Failure recovery: ambiguous outcomes, verification and safe retries.

Acceptance scenarios #7, #8, #9, #10, #12 and #13 from docs/acceptance.md.
External calls never produce a blind second create.
"""

from __future__ import annotations

import uuid
from datetime import timedelta

import sqlalchemy as sa
from tests.helpers import lead_document, post_lead

from app.adapters.crm.base import MALFORMED, CRMResult
from app.adapters.crm.emulator import EmulatorCRMAdapter
from app.core.clock import get_clock
from app.db.models import DeliveryAttempt, Incident, Lead, Outbox
from app.modules.delivery.service import check_integration, process_due
from app.modules.outbox.service import claim_job, publish_due, recover_stale
from app.modules.reconciliation.service import reconcile


def _ingest(client, seeded) -> uuid.UUID:
    response = post_lead(client, seeded.source.id, lead_document())
    assert response.status_code == 201, response.text
    return uuid.UUID(response.json()["lead_id"])


def _trace(db, lead_id: uuid.UUID) -> str:
    db.rollback()
    return db.get(Lead, lead_id).trace_id


def _fast_timeout_factory(integration):
    """A client timeout much shorter than the emulator's delayed response."""
    return EmulatorCRMAdapter(
        base_url=integration.config["base_url"],
        mapping=integration.mapping,
        timeout=0.05,
    )


def _state(db, lead_id: uuid.UUID) -> tuple[Lead, Outbox]:
    db.rollback()
    db.expire_all()
    lead = db.get(Lead, lead_id)
    outbox = db.scalar(sa.select(Outbox).where(Outbox.lead_id == lead_id))
    return lead, outbox


def test_timeout_after_create_is_resolved_without_duplicate(client, seeded, db, emulator) -> None:
    emulator.reset()
    lead_id = _ingest(client, seeded)
    trace_id = _trace(db, lead_id)
    emulator.fault("timeout_after_create", external_id=trace_id)

    report = process_due(10, adapter_factory=_fast_timeout_factory)
    assert report.processed == 1
    assert report.unknown == 1

    lead, outbox = _state(db, lead_id)
    assert lead.status == "UNKNOWN"
    assert lead.failure_code == "timeout"
    assert lead.verification_status == "pending"
    assert outbox.status == "DONE"
    assert emulator.lead_count() == 1

    emulator.fault("ok", external_id=trace_id)
    result = reconcile(db)
    assert result.checked == 1
    assert result.confirmed == 1

    lead, outbox = _state(db, lead_id)
    assert lead.status == "DELIVERED"
    assert lead.verification_status == "confirmed"
    assert lead.crm_id
    assert emulator.lead_count() == 1, "reconciliation must not create a duplicate"

    attempts = list(
        db.scalars(
            sa.select(DeliveryAttempt)
            .where(DeliveryAttempt.lead_id == lead_id)
            .order_by(DeliveryAttempt.attempt_no)
        )
    )
    assert [a.outcome for a in attempts] == ["unknown"]
    assert attempts[0].error_code == "timeout"


def test_worker_died_after_external_create_is_reconciled(client, seeded, db, emulator) -> None:
    emulator.reset()
    lead_id = _ingest(client, seeded)
    db.rollback()
    lead = db.get(Lead, lead_id)
    trace = lead.trace_id
    payload = dict(lead.payload)

    now = get_clock().now()
    publish_due(db, now)
    db.flush()
    job = claim_job(db, now)
    assert job is not None
    db.commit()

    # The worker called the CRM, then died before persisting the result.
    adapter = EmulatorCRMAdapter(
        base_url=seeded.integration.config["base_url"], mapping=seeded.integration.mapping
    )
    try:
        created = adapter.create_lead(payload, trace)
    finally:
        adapter.close()
    assert created.kind == "created"
    assert emulator.lead_count() == 1

    from app.core.config import get_settings

    recovered_at = now + timedelta(seconds=get_settings().worker_lease_seconds + 1)
    assert recover_stale(db, recovered_at) == 1
    db.commit()

    lead, outbox = _state(db, lead_id)
    assert lead.status == "UNKNOWN"
    assert lead.failure_code == "worker_lease_expired"
    assert outbox.status == "DONE"

    result = reconcile(db)
    assert result.confirmed == 1
    lead, _ = _state(db, lead_id)
    assert lead.status == "DELIVERED"
    assert lead.crm_id == created.crm_id
    assert emulator.lead_count() == 1


def test_verify_missing_is_pending_then_confirmed(client, seeded, db, emulator) -> None:
    emulator.reset()
    lead_id = _ingest(client, seeded)
    trace = _trace(db, lead_id)
    emulator.fault("verify_missing", external_id=trace)

    report = process_due(10)
    assert report.unknown == 1
    lead, outbox = _state(db, lead_id)
    assert lead.status == "VERIFYING"
    assert lead.verification_status == "pending"
    assert lead.failure_code == "missing"
    assert outbox.status == "DONE"

    emulator.fault("ok", external_id=trace)
    result = reconcile(db)
    assert result.confirmed == 1
    lead, _ = _state(db, lead_id)
    assert lead.status == "DELIVERED"
    assert lead.verification_status == "confirmed"
    assert emulator.lead_count() == 1


def test_field_mismatch_goes_to_manual_review_with_incident(client, seeded, db, emulator) -> None:
    emulator.reset()
    lead_id = _ingest(client, seeded)
    trace = _trace(db, lead_id)
    emulator.fault("verify_mismatch", external_id=trace)

    report = process_due(10)
    assert report.unknown == 1
    lead, outbox = _state(db, lead_id)
    assert lead.status == "MANUAL_REVIEW"
    assert lead.verification_status == "mismatch"
    assert lead.failure_code == "data_mismatch"
    assert outbox.status == "DONE"
    assert emulator.lead_count() == 1

    db.rollback()
    incidents = list(db.scalars(sa.select(Incident).where(Incident.category == "data_mismatch")))
    assert len(incidents) == 1
    assert incidents[0].status == "OPEN"


def test_auth_failure_is_terminal_and_audited(client, seeded, db, emulator) -> None:
    emulator.reset()
    lead_id = _ingest(client, seeded)
    trace = _trace(db, lead_id)
    emulator.fault("auth_401", external_id=trace)

    report = process_due(10)
    assert report.failed == 1
    lead, outbox = _state(db, lead_id)
    assert lead.status == "FAILED"
    assert lead.failure_code == "auth_error"
    assert outbox.status == "DEAD"
    assert outbox.attempts == 1

    attempt = db.scalar(sa.select(DeliveryAttempt).where(DeliveryAttempt.lead_id == lead_id))
    assert attempt.http_code == 401
    assert attempt.outcome == "failed"
    db.rollback()
    assert db.scalar(sa.select(sa.func.count(Incident.id))) == 1


def test_server_error_is_unknown_until_reconciled(client, seeded, db, emulator) -> None:
    emulator.reset()
    lead_id = _ingest(client, seeded)
    trace = _trace(db, lead_id)
    emulator.fault("server_error", external_id=trace)

    process_due(10)
    lead, outbox = _state(db, lead_id)
    assert lead.status == "UNKNOWN"
    assert lead.failure_code == "server_error"
    assert outbox.status == "DONE"
    assert emulator.lead_count() == 0

    emulator.fault("ok", external_id=trace)
    result = reconcile(db)
    # Nothing was created, and a first negative search cannot prove safety on
    # its own: the lead stays out of DELIVERED without a second observation.
    assert result.missing == 1
    lead, _ = _state(db, lead_id)
    assert lead.status == "UNKNOWN"


def test_2xx_without_record_is_not_marked_delivered(client, seeded, db, emulator) -> None:
    emulator.reset()
    lead_id = _ingest(client, seeded)

    class EmptyAdapter:
        capabilities = {"external_id": True, "search": True}

        def __init__(self) -> None:
            self.create_calls = 0

        def check_connection(self) -> CRMResult:
            return CRMResult(kind="verified")

        def create_lead(self, payload, external_id) -> CRMResult:
            self.create_calls += 1
            return CRMResult(kind=MALFORMED, http_code=201, detail="no record id", ambiguous=True)

        def find_by_external_id(self, external_id) -> CRMResult:
            return CRMResult(kind="missing")

        def verify_delivery(self, external_id, expected=None) -> CRMResult:
            return CRMResult(kind="missing")

        def close(self) -> None:
            pass

    adapter = EmptyAdapter()
    process_due(10, adapter_factory=lambda integration: adapter)
    lead, _ = _state(db, lead_id)
    assert lead.status == "UNKNOWN"
    assert adapter.create_calls == 1
    assert emulator.lead_count() == 0


def test_integration_check_records_fact(client, seeded, db, emulator) -> None:
    emulator.reset()
    db.rollback()
    integration = db.get(type(seeded.integration), seeded.integration.id)
    result = check_integration(db, integration)
    db.commit()
    assert result.kind == "verified"
    db.refresh(integration)
    assert integration.last_check_status == "verified"
    from app.db.models import Check

    check = db.scalar(sa.select(Check).where(Check.check_type == "integration_connection"))
    assert check is not None and check.status == "OK"
