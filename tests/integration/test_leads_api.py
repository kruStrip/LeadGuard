"""Lead API: filters, pagination, tenant isolation, masking, verify/retry/export."""

from __future__ import annotations

import uuid

from tests.helpers import auth_headers, lead_document, post_lead

from app.modules.delivery.service import process_due


def _ingest(client, seeded, *, name: str) -> str:
    response = post_lead(client, seeded.source.id, lead_document(name=name))
    assert response.status_code == 201, response.text
    return response.json()["lead_id"]


def _ingest_many(client, seeded, count: int = 5) -> list[str]:
    return [_ingest(client, seeded, name=f"Клиент {index}") for index in range(count)]


def test_list_filter_pagination_and_search(client, seeded, login) -> None:
    ids = _ingest_many(client, seeded, 5)
    user = login("owner")
    headers = auth_headers(user)

    first = client.get("/api/v1/leads", params={"limit": 2}, headers=headers)
    assert first.status_code == 200, first.text
    payload = first.json()
    assert payload["total"] == 5
    assert payload["limit"] == 2
    assert payload["offset"] == 0
    assert payload["has_more"] is True
    first_ids = [item["id"] for item in payload["items"]]
    assert len(first_ids) == 2

    second = client.get("/api/v1/leads", params={"limit": 2, "offset": 2}, headers=headers)
    assert second.json()["has_more"] is True
    assert {item["id"] for item in second.json()["items"]}.isdisjoint(first_ids)

    last = client.get("/api/v1/leads", params={"limit": 2, "offset": 4}, headers=headers)
    assert last.json()["has_more"] is False
    assert len(last.json()["items"]) == 1

    by_status = client.get(
        "/api/v1/leads", params={"status": "DELIVERED"}, headers=headers
    )
    assert by_status.json()["total"] == 0

    trace = first.json()["items"][0]["trace_id"]
    search = client.get("/api/v1/leads", params={"search": trace}, headers=headers)
    assert search.json()["total"] == 1
    assert search.json()["items"][0]["trace_id"] == trace

    by_source = client.get(
        "/api/v1/leads", params={"source_id": str(seeded.source.id)}, headers=headers
    )
    assert by_source.json()["total"] == 5

    foreign_source = client.get(
        "/api/v1/leads", params={"source_id": str(uuid.uuid4())}, headers=headers
    )
    assert foreign_source.json()["total"] == 0
    assert set(ids)


def test_detail_contains_timeline_and_attempts(client, seeded, db, login, emulator) -> None:
    emulator.reset()
    lead_id = _ingest(client, seeded, name="Детальная заявка")
    process_due(10)

    user = login("owner")
    response = client.get(f"/api/v1/leads/{lead_id}", headers=auth_headers(user))
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["lead"]["id"] == lead_id
    assert payload["lead"]["status"] == "DELIVERED"
    assert payload["lead"]["payload"]["name"] == "Детальная заявка"
    assert len(payload["attempts"]) == 1
    assert payload["attempts"][0]["http_code"] == 201
    kinds = {item["kind"] for item in payload["timeline"]}
    assert kinds == {"event", "attempt"}
    events = [item for item in payload["timeline"] if item["kind"] == "event"]
    assert any(item["title"] == "ingest.accepted" for item in events)
    assert any(item["title"] == "lead.delivered" for item in events)


def test_tenant_isolation_on_list_and_detail(client, seeded, login) -> None:
    lead_id = _ingest(client, seeded, name="Чужая заявка")
    user = login("outsider")
    headers = auth_headers(user)

    listing = client.get("/api/v1/leads", headers=headers)
    assert listing.status_code == 200
    assert listing.json()["total"] == 0
    assert listing.json()["items"] == []

    detail = client.get(f"/api/v1/leads/{lead_id}", headers=headers)
    assert detail.status_code == 404
    assert detail.json()["error"]["code"] == "not_found"


def test_metadata_role_cannot_see_payload(client, seeded, login) -> None:
    _ingest(client, seeded, name="Скрытые контакты")
    user = login("security")
    response = client.get("/api/v1/leads", headers=auth_headers(user))
    assert response.status_code == 200, response.text
    item = response.json()["items"][0]
    assert item["payload"] is None
    assert "name" in item["payload_fields"]
    assert "phone" in item["payload_fields"]


def test_analyst_without_lead_permission_is_denied(client, seeded, login) -> None:
    _ingest(client, seeded, name="Заявка")
    user = login("analyst")
    response = client.get("/api/v1/leads", headers=auth_headers(user))
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden"


def test_verify_and_retry_permissions(client, seeded, login, emulator) -> None:
    emulator.reset()
    lead_id = _ingest(client, seeded, name="Проверка сверки")
    process_due(10)

    engineer = login("engineer")
    headers = auth_headers(engineer)
    verified = client.post(f"/api/v1/leads/{lead_id}/verify", headers=headers)
    assert verified.status_code == 200, verified.text
    assert verified.json()["result"] == "verified"
    assert verified.json()["ok"] is True
    assert verified.json()["lead_status"] == "DELIVERED"

    retried = client.post(f"/api/v1/leads/{lead_id}/retry", json={}, headers=headers)
    assert retried.status_code == 412
    assert retried.json()["error"]["code"] == "precondition_failed"

    support = login("support")
    denied = client.post(
        f"/api/v1/leads/{lead_id}/verify", headers=auth_headers(support)
    )
    assert denied.status_code == 403


def test_export_csv_is_audited(client, seeded, db, login) -> None:
    lead_id = _ingest(client, seeded, name="Экспорт")
    user = login("owner")
    response = client.get("/api/v1/leads/export.csv", headers=auth_headers(user))
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/csv")
    assert "attachment; filename=" in response.headers["content-disposition"]
    assert lead_id in response.text
    assert "trace_id" in response.text.splitlines()[0]

    from app.db.models import AuditLog

    db.expire_all()
    entry = db.query(AuditLog).filter(AuditLog.action == "leads.exported").one()
    assert entry.result == "success"


def test_events_endpoint_requires_existing_lead(client, seeded, login) -> None:
    user = login("owner")
    missing = client.get(
        f"/api/v1/leads/{uuid.uuid4()}/events", headers=auth_headers(user)
    )
    assert missing.status_code == 404
