"""Reconciliation: candidates, re-verification, missing records and outages."""

from __future__ import annotations

import uuid
from datetime import timedelta

import sqlalchemy as sa
from tests.helpers import lead_document, post_lead

from app.core.clock import get_clock
from app.core.errors import ConfigurationError
from app.db.models import Check, Incident, Lead, Outbox
from app.modules.delivery.service import process_due
from app.modules.reconciliation.service import candidates, reconcile


def _ingest(client, seeded) -> uuid.UUID:
    response = post_lead(client, seeded.source.id, lead_document())
    assert response.status_code == 201, response.text
    return uuid.UUID(response.json()["lead_id"])


def _delivered(client, seeded, db, emulator) -> tuple[uuid.UUID, str]:
    emulator.reset()
    lead_id = _ingest(client, seeded)
    process_due(10)
    db.rollback()
    db.expire_all()
    lead = db.get(Lead, lead_id)
    assert lead.status == "DELIVERED"
    return lead_id, lead.trace_id


def test_reconciliation_skips_when_no_crm_is_configured(client, seeded, db) -> None:
    def disabled(_integration):
        raise ConfigurationError("emulator disabled", code="emulator_disabled")

    report = reconcile(db, adapter_factory=disabled)
    assert report.checked == 0
    assert report.unavailable == 0


def test_candidates_select_problem_leads_only(client, seeded, db, emulator) -> None:
    lead_id, _ = _delivered(client, seeded, db, emulator)
    now = get_clock().now()
    unknown_id = _ingest(client, seeded)
    db.rollback()
    db.expire_all()
    lead = db.get(Lead, lead_id)
    lead.last_verified_at = now - timedelta(hours=25)
    unknown = db.get(Lead, unknown_id)
    unknown.status = "UNKNOWN"
    unknown.last_verified_at = now - timedelta(hours=1)
    db.commit()

    selected = candidates(db, seeded.company_a.id, now)
    assert {item.id for item in selected} == {lead_id, unknown_id}
    assert candidates(db, seeded.company_b.id, now) == []


def test_reverify_stale_delivered_lead_without_duplicate(client, seeded, db, emulator) -> None:
    lead_id, _trace = _delivered(client, seeded, db, emulator)
    db.rollback()
    db.expire_all()
    lead = db.get(Lead, lead_id)
    lead.last_verified_at = get_clock().now() - timedelta(hours=25)
    db.commit()

    report = reconcile(db)
    assert report.checked == 1
    assert report.confirmed == 1
    db.rollback()
    db.expire_all()
    lead = db.get(Lead, lead_id)
    assert lead.status == "DELIVERED"
    assert lead.verification_status == "confirmed"
    assert emulator.lead_count() == 1
    assert db.scalar(sa.select(sa.func.count(Check.id)).where(Check.check_type == "reconciliation")) == 1


def test_reconciliation_outage_does_not_claim_verified(client, seeded, db, emulator) -> None:
    lead_id = _ingest(client, seeded)
    db.rollback()
    db.expire_all()
    trace = db.get(Lead, lead_id).trace_id
    emulator.fault("server_error", external_id=trace)

    # A timeout leaves the lead UNKNOWN with an unconfirmed external effect.
    from app.adapters.crm.emulator import EmulatorCRMAdapter

    process_due(
        10,
        adapter_factory=lambda integration: EmulatorCRMAdapter(
            base_url=integration.config["base_url"],
            mapping=integration.mapping,
            timeout=0.05,
        ),
    )

    # Reconciliation itself cannot reach the CRM either.
    emulator.fault("server_error", external_id=trace)
    report = reconcile(db)
    assert report.checked == 1
    assert report.unavailable == 1
    db.rollback()
    db.expire_all()
    lead = db.get(Lead, lead_id)
    assert lead.status == "UNKNOWN"
    assert lead.verification_status == "unavailable"
    assert lead.delivered_at is None


def test_missing_after_confirmed_delivery_opens_incident(client, seeded, db, emulator) -> None:
    lead_id, trace = _delivered(client, seeded, db, emulator)
    db.rollback()
    db.expire_all()
    lead = db.get(Lead, lead_id)
    lead.last_verified_at = get_clock().now() - timedelta(hours=25)
    db.commit()
    emulator.fault("verify_missing", external_id=trace)

    report = reconcile(db)
    assert report.missing == 1
    db.rollback()
    db.expire_all()
    lead = db.get(Lead, lead_id)
    assert lead.verification_status == "missing_observed"
    assert lead.status == "DELIVERED", "a later negative check does not erase the delivery fact"
    incident = db.scalar(sa.select(Incident).where(Incident.category == "missing_observed"))
    assert incident is not None
    assert incident.status == "OPEN"
    assert emulator.lead_count() == 1


def test_safe_retry_scheduled_after_prior_verification(client, seeded, db, emulator) -> None:
    lead_id = _ingest(client, seeded)
    db.rollback()
    db.expire_all()
    lead = db.get(Lead, lead_id)
    lead.status = "UNKNOWN"
    lead.last_verified_at = get_clock().now() - timedelta(hours=1)
    lead.attempt_count = 1
    outbox = db.scalar(sa.select(Outbox).where(Outbox.lead_id == lead_id))
    outbox.status = "DONE"
    db.commit()
    emulator.fault("verify_missing", external_id=lead.trace_id)

    report = reconcile(db)
    assert report.missing == 1
    assert report.retry_scheduled == 1
    db.rollback()
    db.expire_all()
    lead = db.get(Lead, lead_id)
    outbox = db.scalar(sa.select(Outbox).where(Outbox.lead_id == lead_id))
    assert lead.status == "RETRY_SCHEDULED"
    assert outbox.status == "PENDING"
    assert outbox.next_attempt_at > get_clock().now()
