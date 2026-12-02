"""Tenant isolation and RBAC: no cross-company reads, no implicit elevation."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy.exc import IntegrityError
from tests.helpers import auth_headers, lead_document, post_lead

from app.core.errors import NotFound
from app.db.models import Lead, Outbox
from app.modules.identity.permissions import Principal, permissions_for


def _ingest(client, seeded) -> dict:
    response = post_lead(client, seeded.source.id, lead_document("tenant-event-1"))
    assert response.status_code == 201, response.text
    return response.json()


def test_other_company_cannot_read_lead(client, login, seeded) -> None:
    lead = _ingest(client, seeded)

    owner = login("owner")
    own = client.get("/api/v1/leads", headers=auth_headers(owner))
    assert own.status_code == 200
    assert own.json()["total"] == 1

    outsider = login("outsider")
    listing = client.get("/api/v1/leads", headers=auth_headers(outsider))
    assert listing.status_code == 200
    assert listing.json()["total"] == 0

    detail = client.get(f"/api/v1/leads/{lead['lead_id']}", headers=auth_headers(outsider))
    assert detail.status_code == 404


def test_service_layer_is_company_scoped(db, seeded) -> None:
    from app.modules.leads.service import get_lead

    lead = Lead(
        company_id=seeded.company_a.id,
        integration_id=seeded.integration.id,
        source_event_id="scoped-1",
        trace_id=uuid.uuid4().hex,
        payload={"name": "A"},
        payload_hash="0" * 64,
        received_at=datetime.now(UTC),
        status="RECEIVED",
    )
    db.add(lead)
    db.commit()

    assert get_lead(db, seeded.company_a.id, lead.id).id == lead.id
    with pytest.raises(NotFound):
        get_lead(db, seeded.company_b.id, lead.id)


def test_database_rejects_cross_tenant_lead_link(db, seeded) -> None:
    lead = Lead(
        company_id=seeded.company_a.id,
        integration_id=seeded.integration.id,
        source_event_id="fk-1",
        trace_id=uuid.uuid4().hex,
        payload={"name": "A"},
        payload_hash="0" * 64,
        received_at=datetime.now(UTC),
        status="RECEIVED",
    )
    db.add(lead)
    db.commit()

    db.add(
        Outbox(
            company_id=seeded.company_b.id,
            lead_id=lead.id,
            event_key="cross-tenant-outbox",
            status="PENDING",
            attempts=0,
            next_attempt_at=datetime.now(UTC),
        )
    )
    with pytest.raises(IntegrityError):
        db.flush()
    db.rollback()


def test_analyst_cannot_read_raw_leads(client, login, seeded) -> None:
    _ingest(client, seeded)
    analyst = login("analyst")
    response = client.get("/api/v1/leads", headers=auth_headers(analyst))
    assert response.status_code == 403


def test_security_role_sees_metadata_but_not_payload(client, login, seeded) -> None:
    lead = _ingest(client, seeded)
    security = login("security")
    response = client.get(f"/api/v1/leads/{lead['lead_id']}", headers=auth_headers(security))
    assert response.status_code == 200
    body = response.json()["lead"]
    assert body["payload"] is None
    assert "name" in body["payload_fields"]


def test_permission_matrix_is_least_privilege() -> None:
    support = Principal(frozenset({"support"}), frozenset(permissions_for({"support"})))
    engineer = Principal(frozenset({"engineer"}), frozenset(permissions_for({"engineer"})))
    analyst = Principal(frozenset({"analyst"}), frozenset(permissions_for({"analyst"})))
    security = Principal(frozenset({"security"}), frozenset(permissions_for({"security"})))
    owner = Principal(frozenset({"owner"}), frozenset(permissions_for({"owner"})))

    assert support.has("leads.read") and not support.has("leads.retry")
    assert engineer.has("leads.retry") and engineer.can_view_payload
    assert analyst.has("analytics.read") and not analyst.has("audit.read")
    assert security.has("audit.read") and not security.can_view_payload
    assert owner.has("members.write") and not owner.has("platform.admin")
    assert owner.has("documents.delete")
    assert not support.has("documents.delete")
    assert not engineer.has("documents.delete")
    admin = Principal(
        frozenset({"owner"}), frozenset(permissions_for({"owner"}, platform_admin=True)), True
    )
    assert admin.has("platform.admin")


def test_duplicate_source_event_is_unique_in_database(db, seeded) -> None:
    first = Lead(
        company_id=seeded.company_a.id,
        integration_id=seeded.integration.id,
        source_event_id="unique-event",
        trace_id=uuid.uuid4().hex,
        payload={"name": "A"},
        payload_hash="a" * 64,
        received_at=datetime.now(UTC),
    )
    second = Lead(
        company_id=seeded.company_a.id,
        integration_id=seeded.integration.id,
        source_event_id="unique-event",
        trace_id=uuid.uuid4().hex,
        payload={"name": "A"},
        payload_hash="a" * 64,
        received_at=datetime.now(UTC),
    )
    db.add_all([first, second])
    with pytest.raises(IntegrityError):
        db.flush()
    db.rollback()
