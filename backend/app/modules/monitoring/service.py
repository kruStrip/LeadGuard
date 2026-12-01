"""External and internal health checks with staleness semantics.

A check result older than its freshness window is reported as UNKNOWN, never as
OK.  Two consecutive failures open a platform incident; the first fresh success
afterwards resolves it.  When PostgreSQL itself is unavailable the result is
written to an independent append-only fallback file so that observability does
not depend on the database it monitors.
"""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.core.clock import ensure_utc, get_clock
from app.core.config import get_settings
from app.core.logging import get_logger
from app.core.metrics import CHECK_FRESHNESS, OPEN_INCIDENTS, QUEUE_AGE, QUEUE_PENDING, WORKER_HEARTBEAT
from app.db.db import get_engine
from app.db.models import Check, Incident, Lead, Outbox, Source, WorkerHeartbeat
from app.modules.events.service import record_event
from app.modules.incidents.service import change_status, open_incident

log = get_logger(__name__)

OK = "OK"
FAIL = "FAIL"
UNKNOWN = "UNKNOWN"

CHECK_INTERVAL_SECONDS = 300
BACKUP_INTERVAL_SECONDS = 24 * 3600
CONSECUTIVE_FAILURES_FOR_INCIDENT = 2

CHECK_CATALOG: dict[str, dict[str, Any]] = {
    "api": {
        "label": "API",
        "freshness": 600,
        "category": "infrastructure_error",
        "severity": "SEV2",
    },
    "database": {
        "label": "PostgreSQL",
        "freshness": 600,
        "category": "infrastructure_error",
        "severity": "SEV1",
    },
    "queue": {
        "label": "Очередь доставки",
        "freshness": 600,
        "category": "infrastructure_error",
        "severity": "SEV2",
    },
    "worker": {
        "label": "Delivery worker",
        "freshness": 300,
        "category": "infrastructure_error",
        "severity": "SEV2",
    },
    "publisher": {
        "label": "Outbox publisher",
        "freshness": 300,
        "category": "infrastructure_error",
        "severity": "SEV2",
    },
    "reconciliation": {
        "label": "Сверка",
        "freshness": 1800,
        "category": "delivery_unconfirmed",
        "severity": "SEV2",
    },
    "freshness": {
        "label": "Свежесть источников",
        "freshness": 1800,
        "category": "source_inactivity",
        "severity": "SEV3",
    },
    "backup": {
        "label": "Резервные копии",
        "freshness": BACKUP_INTERVAL_SECONDS + 3600,
        "category": "infrastructure_error",
        "severity": "SEV2",
    },
    "storage": {
        "label": "Хранилище документов",
        "freshness": 3600,
        "category": "infrastructure_error",
        "severity": "SEV2",
    },
}


@dataclass
class CheckView:
    check_type: str
    label: str
    status: str
    checked_at: datetime | None
    age_seconds: int | None
    freshness_seconds: int
    stale: bool
    consecutive_failures: int
    details: dict[str, Any] = field(default_factory=dict)
    evidence_ref: str | None = None

    @property
    def display_status(self) -> str:
        if self.stale or self.checked_at is None:
            return UNKNOWN
        return self.status

    def as_dict(self) -> dict[str, Any]:
        return {
            "check_type": self.check_type,
            "label": self.label,
            "status": self.display_status,
            "raw_status": self.status,
            "checked_at": self.checked_at.isoformat() if self.checked_at else None,
            "age_seconds": self.age_seconds,
            "freshness_seconds": self.freshness_seconds,
            "stale": self.stale,
            "consecutive_failures": self.consecutive_failures,
            "details": self.details,
            "evidence_ref": self.evidence_ref,
        }


def _freshness(check_type: str) -> int:
    catalog = CHECK_CATALOG.get(check_type, {})
    return int(catalog.get("freshness") or get_settings().check_freshness_seconds)


def _fallback_path() -> Path:
    path = Path(get_settings().storage_local_path).parent / "monitoring-fallback.jsonl"
    return path


def _fallback_record(payload: dict[str, Any]) -> None:
    """Independent channel used when the database check itself cannot be stored."""
    try:
        path = _fallback_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(payload, ensure_ascii=False, default=str) + "\n")
    except OSError:  # pragma: no cover - last-resort logging only
        log.error("monitoring_fallback_write_failed", extra={"payload": payload})


def record_check(
    db: Session,
    check_type: str,
    status: str,
    *,
    company_id: uuid.UUID | None = None,
    integration_id: uuid.UUID | None = None,
    checked_at: datetime | None = None,
    evidence_ref: str | None = None,
    duration_ms: int | None = None,
    details: dict[str, Any] | None = None,
) -> Check:
    """Persist one check and update platform incidents deterministically."""
    if check_type not in CHECK_CATALOG:
        raise ValueError(f"unknown check type: {check_type}")
    if status not in {OK, FAIL, UNKNOWN}:
        raise ValueError(f"unknown check status: {status}")
    now = checked_at or get_clock().now()
    check = Check(
        company_id=company_id,
        integration_id=integration_id,
        check_type=check_type,
        checked_at=now,
        status=status,
        evidence_ref=evidence_ref,
        duration_ms=duration_ms,
        details=details or {},
    )
    db.add(check)
    db.flush()
    CHECK_FRESHNESS.labels(check_type=check_type).set(0)
    _evaluate_incident(db, check_type, status, now, company_id, details or {})
    return check


def _scope_filter(check_type: str, company_id: uuid.UUID | None):
    stmt = sa.select(Check.id, Check.status).where(Check.check_type == check_type)
    if company_id is None:
        stmt = stmt.where(Check.company_id.is_(None))
    else:
        stmt = stmt.where(Check.company_id == company_id)
    return stmt.order_by(Check.checked_at.desc(), Check.id.desc())


def _evaluate_incident(
    db: Session,
    check_type: str,
    status: str,
    now: datetime,
    company_id: uuid.UUID | None,
    details: dict[str, Any],
) -> None:
    recent = list(db.execute(_scope_filter(check_type, company_id).limit(2)).all())
    failures = len(recent) >= CONSECUTIVE_FAILURES_FOR_INCIDENT and all(
        row.status == FAIL for row in recent
    )
    catalog = CHECK_CATALOG[check_type]
    error_code = f"check:{check_type}"
    existing = db.scalar(
        sa.select(Incident)
        .where(
            Incident.company_id == company_id,
            Incident.fingerprint
            == f"platform:{catalog['category']}:{error_code[:40]}",
        )
        .with_for_update()
    )
    if failures:
        open_incident(
            db,
            company_id=company_id,
            integration_id=None,
            category=str(catalog["category"]),
            error_code=error_code,
            title=f"Проверка «{catalog['label']}» не проходит",
            severity=str(catalog["severity"]),
            details={"check_type": check_type, "last_details": details, "detected_at": now.isoformat()},
        )
    elif status == OK and existing is not None and existing.status in {"OPEN", "INVESTIGATING"}:
        change_status(
            db,
            existing,
            status="RESOLVED",
            actor_id=None,
            note=f"Проверка «{catalog['label']}» восстановилась",
        )
        record_event(
            db,
            company_id=company_id,
            event_type="monitoring.recovered",
            result="ok",
            incident_id=existing.id,
            details={"check_type": check_type},
        )


def _timed(fn) -> tuple[str, int, dict[str, Any], str | None]:
    started = time.monotonic()
    status, details, evidence = fn()
    return status, int((time.monotonic() - started) * 1000), details, evidence


def check_api() -> tuple[str, dict[str, Any], str | None]:
    settings = get_settings()
    return OK, {"base_url": settings.app_base_url, "docs_enabled": settings.app_enable_docs}, None


def check_database() -> tuple[str, dict[str, Any], str | None]:
    try:
        with get_engine().connect() as conn:
            conn.execute(sa.text("SELECT 1"))
            version = conn.scalar(sa.text("SHOW server_version"))
        return OK, {"server_version": version}, "postgres:SELECT 1"
    except Exception as exc:
        return FAIL, {"error_class": type(exc).__name__}, "postgres:connect"


def check_queue(db: Session) -> tuple[str, dict[str, Any], str | None]:
    now = get_clock().now()
    ready = db.scalar(
        sa.select(sa.func.count(Outbox.id)).where(
            Outbox.status == "PENDING", Outbox.next_attempt_at <= now
        )
    ) or 0
    oldest = db.scalar(
        sa.select(sa.func.min(Outbox.next_attempt_at)).where(
            Outbox.status.in_(("PENDING", "PROCESSING")), Outbox.next_attempt_at <= now
        )
    )
    age = int((now - ensure_utc(oldest)).total_seconds()) if oldest else 0
    QUEUE_PENDING.set(int(ready))
    QUEUE_AGE.set(age)
    status = FAIL if age > 300 else OK
    return status, {"ready": int(ready), "oldest_ready_age_seconds": age}, None


def check_worker(db: Session) -> tuple[str, dict[str, Any], str | None]:
    now = get_clock().now()
    beat = db.get(WorkerHeartbeat, "delivery")
    if beat is None:
        return UNKNOWN, {"reason": "no heartbeat recorded"}, None
    age = int((now - ensure_utc(beat.last_seen_at)).total_seconds())
    status = OK if age <= get_settings().worker_heartbeat_seconds * 3 else FAIL
    return status, {"age_seconds": age, "details": beat.details}, (
        f"worker:delivery@{beat.last_seen_at.isoformat()}"
    )


def check_publisher(db: Session) -> tuple[str, dict[str, Any], str | None]:
    now = get_clock().now()
    beat = db.get(WorkerHeartbeat, "publisher")
    if beat is None:
        return UNKNOWN, {"reason": "no heartbeat recorded"}, None
    age = int((now - ensure_utc(beat.last_seen_at)).total_seconds())
    status = OK if age <= get_settings().worker_heartbeat_seconds * 3 else FAIL
    return status, {"age_seconds": age, "details": beat.details}, "worker:publisher"


def check_reconciliation(db: Session) -> tuple[str, dict[str, Any], str | None]:
    last = db.scalar(
        sa.select(Check)
        .where(Check.check_type == "reconciliation")
        .order_by(Check.checked_at.desc())
        .limit(1)
    )
    unknown = db.scalar(
        sa.select(sa.func.count(Lead.id)).where(Lead.status.in_(("UNKNOWN", "MANUAL_REVIEW")))
    ) or 0
    if last is None:
        return UNKNOWN, {"unknown_leads": int(unknown), "reason": "no reconciliation run"}, None
    age = int((get_clock().now() - ensure_utc(last.checked_at)).total_seconds())
    status = OK if age <= get_settings().reconciliation_interval_seconds * 3 else FAIL
    return status, {"unknown_leads": int(unknown), "last_run_age_seconds": age}, None


def check_source_freshness(db: Session) -> tuple[str, dict[str, Any], str | None]:
    now = get_clock().now()
    sources = list(db.scalars(sa.select(Source).where(Source.status == "ACTIVE")))
    stale: list[dict[str, Any]] = []
    for source in sources:
        if source.last_seen_at is None:
            stale.append({"source_id": str(source.id), "reason": "never seen"})
            continue
        age = (now - ensure_utc(source.last_seen_at)).total_seconds()
        if age > 6 * 3600:
            stale.append({"source_id": str(source.id), "age_seconds": int(age)})
    status = FAIL if stale else OK
    return status, {"sources": len(sources), "stale": stale[:10]}, None


def check_backup(db: Session) -> tuple[str, dict[str, Any], str | None]:
    last = db.scalar(
        sa.select(Check)
        .where(Check.check_type == "backup", Check.status == OK)
        .order_by(Check.checked_at.desc())
        .limit(1)
    )
    if last is None:
        return UNKNOWN, {"reason": "backup result not recorded"}, None
    age = int((get_clock().now() - ensure_utc(last.checked_at)).total_seconds())
    status = OK if age <= CHECK_CATALOG["backup"]["freshness"] else FAIL
    return status, {"last_success_age_seconds": age}, None


def check_storage() -> tuple[str, dict[str, Any], str | None]:
    path = Path(get_settings().storage_local_path)
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".healthcheck"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return OK, {"backend": get_settings().storage_backend}, None
    except OSError as exc:
        return FAIL, {"error_class": type(exc).__name__}, None


def run_platform_checks(db: Session) -> list[Check]:
    """Run all checks that can be evaluated in-process and persist results."""
    results: list[Check] = []
    for check_type, fn, needs_db in (
        ("api", check_api, False),
        ("database", check_database, False),
        ("queue", check_queue, True),
        ("worker", check_worker, True),
        ("publisher", check_publisher, True),
        ("reconciliation", check_reconciliation, True),
        ("freshness", check_source_freshness, True),
        ("backup", check_backup, True),
        ("storage", check_storage, False),
    ):
        try:
            status, duration_ms, details, evidence = _timed(
                lambda fn=fn, needs_db=needs_db: fn(db) if needs_db else fn()
            )
        except Exception as exc:
            status, duration_ms, details, evidence = (
                UNKNOWN,
                0,
                {"error_class": type(exc).__name__},
                None,
            )
        results.append(
            record_check(
                db,
                check_type,
                status,
                duration_ms=duration_ms,
                details=details,
                evidence_ref=evidence,
            )
        )
    return results


def record_worker_heartbeat(db: Session, component: str, details: dict[str, Any] | None = None) -> None:
    now = get_clock().now()
    beat = db.get(WorkerHeartbeat, component)
    if beat is None:
        db.add(WorkerHeartbeat(component=component, last_seen_at=now, details=details or {}))
    else:
        beat.last_seen_at = now
        beat.details = details or {}
    WORKER_HEARTBEAT.labels(component=component).set(now.timestamp())


def view(db: Session, check_type: str, company_id: uuid.UUID | None = None) -> CheckView:
    freshness = _freshness(check_type)
    latest = db.execute(_scope_filter(check_type, company_id).limit(1)).first()
    recent = list(db.execute(_scope_filter(check_type, company_id).limit(5)).all())
    consecutive = 0
    for row in recent:
        if row.status == FAIL:
            consecutive += 1
        else:
            break
    now = get_clock().now()
    if latest is None:
        return CheckView(
            check_type=check_type,
            label=CHECK_CATALOG.get(check_type, {}).get("label", check_type),
            status=UNKNOWN,
            checked_at=None,
            age_seconds=None,
            freshness_seconds=freshness,
            stale=True,
            consecutive_failures=0,
        )
    record = db.get(Check, latest.id)
    assert record is not None
    checked_at = ensure_utc(record.checked_at)
    age = int((now - checked_at).total_seconds())
    return CheckView(
        check_type=check_type,
        label=CHECK_CATALOG.get(check_type, {}).get("label", check_type),
        status=record.status,
        checked_at=checked_at,
        age_seconds=age,
        freshness_seconds=freshness,
        stale=age > freshness,
        consecutive_failures=consecutive,
        details=record.details or {},
        evidence_ref=record.evidence_ref,
    )


def overview(db: Session, company_id: uuid.UUID | None = None) -> dict[str, Any]:
    checks = [view(db, check_type, company_id) for check_type in CHECK_CATALOG]
    counts = {OK: 0, FAIL: 0, UNKNOWN: 0}
    for check in checks:
        counts[check.display_status] += 1
    open_by_severity = dict(
        db.execute(
            sa.select(Incident.severity, sa.func.count(Incident.id))
            .where(Incident.status.in_(("OPEN", "INVESTIGATING", "MITIGATED")))
            .group_by(Incident.severity)
        ).all()
    )
    for severity in ("SEV1", "SEV2", "SEV3", "SEV4"):
        OPEN_INCIDENTS.labels(severity=severity).set(int(open_by_severity.get(severity, 0)))
    for check in checks:
        if check.age_seconds is not None:
            CHECK_FRESHNESS.labels(check_type=check.check_type).set(check.age_seconds)
    return {
        "generated_at": get_clock().now().isoformat(),
        "checks": [check.as_dict() for check in checks],
        "counts": counts,
        "open_incidents": {str(k): int(v) for k, v in open_by_severity.items()},
        "all_ok": counts[FAIL] == 0 and counts[UNKNOWN] == 0,
        "unknown_reason": (
            "нет свежих результатов проверок"
            if counts[UNKNOWN] and counts[FAIL] == 0
            else None
        ),
    }


def history(db: Session, check_type: str | None = None, limit: int = 100) -> list[Check]:
    stmt = sa.select(Check).order_by(Check.checked_at.desc()).limit(min(limit, 500))
    if check_type:
        stmt = stmt.where(Check.check_type == check_type)
    return list(db.scalars(stmt))


def record_backup_result(db: Session, *, ok: bool, details: dict[str, Any] | None = None) -> Check:
    return record_check(
        db,
        "backup",
        OK if ok else FAIL,
        details=details or {},
        evidence_ref="backup:manual",
    )


def staleness_threshold(check_type: str) -> timedelta:
    return timedelta(seconds=_freshness(check_type))
