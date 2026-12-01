"""Platform checks: persistence, staleness, incidents and queue age."""

from __future__ import annotations

from datetime import timedelta

import sqlalchemy as sa
from tests.helpers import lead_document, post_lead

from app.core.clock import get_clock
from app.db.models import Check, Incident, Outbox, WorkerHeartbeat
from app.modules.monitoring import service as monitoring


def _ingest(client, seeded):
    response = post_lead(client, seeded.source.id, lead_document())
    assert response.status_code == 201, response.text
    return response.json()["lead_id"]


def test_run_platform_checks_persists_every_catalog_entry(seeded, db) -> None:
    results = monitoring.run_platform_checks(db)
    db.commit()

    assert len(results) == len(monitoring.CHECK_CATALOG) == 9
    assert {check.check_type for check in results} == set(monitoring.CHECK_CATALOG)
    stored = db.scalar(sa.select(sa.func.count(Check.id)))
    assert stored == 9

    api = monitoring.view(db, "api")
    assert api.display_status == monitoring.OK
    assert api.details["base_url"]
    database = monitoring.view(db, "database")
    assert database.display_status == monitoring.OK
    assert database.details["server_version"]
    storage = monitoring.view(db, "storage")
    assert storage.display_status == monitoring.OK


def test_worker_without_heartbeat_is_unknown(seeded, db) -> None:
    status, details, _ = monitoring.check_worker(db)
    assert status == monitoring.UNKNOWN
    assert details["reason"] == "no heartbeat recorded"

    monitoring.record_worker_heartbeat(db, "delivery", {"iteration_ok": True})
    db.flush()
    status, details, _ = monitoring.check_worker(db)
    assert status == monitoring.OK
    assert details["age_seconds"] == 0

    beat = db.get(WorkerHeartbeat, "delivery")
    beat.last_seen_at = get_clock().now() - timedelta(hours=1)
    db.flush()
    status, details, _ = monitoring.check_worker(db)
    assert status == monitoring.FAIL
    assert details["age_seconds"] >= 3600


def test_two_consecutive_failures_open_incident_and_success_resolves(seeded, db) -> None:
    monitoring.record_check(db, "api", monitoring.FAIL, details={"error": "probe"})
    db.commit()
    assert db.scalar(sa.select(sa.func.count(Incident.id))) == 0

    monitoring.record_check(db, "api", monitoring.FAIL, details={"error": "probe"})
    db.commit()
    incident = db.scalar(
        sa.select(Incident).where(Incident.fingerprint == "platform:infrastructure_error:check:api")
    )
    assert incident is not None
    assert incident.status == "OPEN"
    assert incident.severity == "SEV2"
    assert incident.details["check_type"] == "api"

    # A repeat failure updates the same incident instead of duplicating it.
    monitoring.record_check(db, "api", monitoring.FAIL)
    db.commit()
    assert db.scalar(sa.select(sa.func.count(Incident.id))) == 1

    monitoring.record_check(db, "api", monitoring.OK)
    db.commit()
    db.refresh(incident)
    assert incident.status == "RESOLVED"
    assert incident.closed_at is not None


def test_stale_check_is_reported_unknown_not_ok(seeded, db) -> None:
    monitoring.record_check(
        db,
        "api",
        monitoring.OK,
        checked_at=get_clock().now() - timedelta(hours=2),
    )
    db.commit()

    stale = monitoring.view(db, "api")
    assert stale.status == monitoring.OK
    assert stale.stale is True
    assert stale.display_status == monitoring.UNKNOWN
    assert stale.age_seconds >= 7200
    assert stale.as_dict()["status"] == monitoring.UNKNOWN


def test_missing_check_is_unknown(seeded, db) -> None:
    view = monitoring.view(db, "backup")
    assert view.checked_at is None
    assert view.stale is True
    assert view.display_status == monitoring.UNKNOWN


def test_queue_age_fails_when_ready_job_is_old(seeded, db, client) -> None:
    assert monitoring.check_queue(db)[0] == monitoring.OK

    lead_id = _ingest(client, seeded)
    db.expire_all()
    outbox = db.scalar(sa.select(Outbox).where(Outbox.lead_id == lead_id))
    outbox.next_attempt_at = get_clock().now() - timedelta(minutes=10)
    db.commit()

    status, details, _ = monitoring.check_queue(db)
    assert status == monitoring.FAIL
    assert details["ready"] == 1
    assert details["oldest_ready_age_seconds"] >= 600


def test_source_freshness_reports_never_seen_source(seeded, db) -> None:
    status, details, _ = monitoring.check_source_freshness(db)
    assert status == monitoring.FAIL
    assert details["sources"] == 1
    assert details["stale"][0]["reason"] == "never seen"

    source = seeded.source
    source.last_seen_at = get_clock().now()
    db.commit()
    status, details, _ = monitoring.check_source_freshness(db)
    assert status == monitoring.OK
    assert details["stale"] == []


def test_backup_check_uses_last_successful_result(seeded, db) -> None:
    assert monitoring.check_backup(db)[0] == monitoring.UNKNOWN

    monitoring.record_backup_result(db, ok=False, details={"reason": "dump failed"})
    db.commit()
    assert monitoring.check_backup(db)[0] == monitoring.UNKNOWN

    monitoring.record_backup_result(db, ok=True, details={"file": "backup.tar.gz"})
    db.commit()
    status, details, _ = monitoring.check_backup(db)
    assert status == monitoring.OK
    assert details["last_success_age_seconds"] <= 5


def test_overview_counts_and_unknown_reason(seeded, db) -> None:
    seeded.source.last_seen_at = get_clock().now()
    db.commit()
    monitoring.run_platform_checks(db)
    db.commit()

    overview = monitoring.overview(db)
    assert len(overview["checks"]) == 9
    assert sum(overview["counts"].values()) == 9
    assert overview["counts"][monitoring.OK] >= 4
    assert overview["counts"][monitoring.UNKNOWN] >= 1
    assert overview["all_ok"] is False
    assert overview["unknown_reason"] == "нет свежих результатов проверок"


def test_unknown_check_type_is_rejected(seeded, db) -> None:
    import pytest

    with pytest.raises(ValueError):
        monitoring.record_check(db, "not-a-check", monitoring.OK)
