"""Prometheus collector backed by PostgreSQL state.

Process-local gauges are useless for workers: the API process never executes a
reconciliation or a delivery attempt, so its copy of those gauges stays at zero.
This collector reads the shared database on every scrape instead, which gives
Prometheus the same facts the application shows on its monitoring page.
"""

from __future__ import annotations

import contextlib
from datetime import UTC, datetime
from typing import Any

import sqlalchemy as sa
from prometheus_client import REGISTRY
from prometheus_client.core import GaugeMetricFamily

from app.core.metrics import (
    CHECK_FRESHNESS,
    OPEN_INCIDENTS,
    QUEUE_AGE,
    QUEUE_PENDING,
    RECONCILIATION_LAST,
    WORKER_HEARTBEAT,
)

OPEN_STATUSES = ("OPEN", "INVESTIGATING", "MITIGATED")
_registered = False


class DatabaseCollector:
    """Yield monitoring gauges computed from current PostgreSQL rows."""

    def collect(self):  # type: ignore[no-untyped-def]
        db_up = GaugeMetricFamily(
            "leadguard_db_up",
            "1 when the monitoring queries reached PostgreSQL, 0 otherwise",
        )
        try:
            samples = self._samples()
        except Exception:
            db_up.add_metric([], 0.0)
            yield db_up
            return
        db_up.add_metric([], 1.0)
        yield db_up

        pending = GaugeMetricFamily("leadguard_queue_pending", "Ready outbox items")
        pending.add_metric([], samples["queue_pending"])
        yield pending

        queue_age = GaugeMetricFamily(
            "leadguard_queue_oldest_ready_seconds", "Age of the oldest ready queue item"
        )
        queue_age.add_metric([], samples["queue_age"])
        yield queue_age

        heartbeat = GaugeMetricFamily(
            "leadguard_worker_heartbeat_age_seconds",
            "Seconds since the worker last recorded a heartbeat",
            labels=["component"],
        )
        for component, age in samples["heartbeats"].items():
            heartbeat.add_metric([component], age)
        yield heartbeat

        reconciliation = GaugeMetricFamily(
            "leadguard_reconciliation_last_run_timestamp",
            "Unix timestamp of the last reconciliation worker heartbeat",
        )
        if samples["reconciliation_last"] is not None:
            reconciliation.add_metric([], samples["reconciliation_last"])
        yield reconciliation

        freshness = GaugeMetricFamily(
            "leadguard_check_freshness_seconds",
            "Age of the newest check",
            labels=["check_type"],
        )
        for check_type, age in samples["checks"].items():
            freshness.add_metric([check_type], age)
        yield freshness

        incidents = GaugeMetricFamily("leadguard_open_incidents", "Open incidents", labels=["severity"])
        for severity, count in samples["incidents"].items():
            incidents.add_metric([severity], count)
        yield incidents

    def _samples(self) -> dict[str, Any]:
        from app.db.db import get_session_factory
        from app.db.models import Check, Incident, Outbox, WorkerHeartbeat
        from app.modules.monitoring.service import CHECK_CATALOG

        now = datetime.now(UTC)
        with get_session_factory()() as session:
            workers = session.execute(
                sa.select(WorkerHeartbeat.component, WorkerHeartbeat.last_seen_at)
            ).all()
            checks = session.execute(
                sa.select(Check.check_type, sa.func.max(Check.checked_at)).group_by(Check.check_type)
            ).all()
            # ``integration_connection`` is written only when a human presses
            # "Проверить подключение"; it is not a periodic platform check, so it
            # must not feed the "checks are stale" alert. The catalog is the
            # single definition of the checks the workers keep fresh.
            periodic_checks = [
                (check_type, checked_at) for check_type, checked_at in checks if check_type in CHECK_CATALOG
            ]
            pending = session.scalar(sa.select(sa.func.count(Outbox.id)).where(Outbox.status == "PENDING"))
            oldest = session.scalar(
                sa.select(sa.func.min(Outbox.next_attempt_at)).where(
                    Outbox.status.in_(("PENDING", "PROCESSING"))
                )
            )
            incidents = session.execute(
                sa.select(Incident.severity, sa.func.count(Incident.id))
                .where(Incident.status.in_(OPEN_STATUSES))
                .group_by(Incident.severity)
            ).all()

        def age_seconds(value: datetime) -> float:
            if value.tzinfo is None:
                value = value.replace(tzinfo=UTC)
            return max(0.0, (now - value).total_seconds())

        heartbeats = {component: age_seconds(seen) for component, seen in workers}
        reconciliation = next(
            (now.timestamp() - age for component, age in heartbeats.items() if component == "reconcile"),
            None,
        )
        return {
            "queue_pending": float(pending or 0),
            "queue_age": age_seconds(oldest) if oldest is not None else 0.0,
            "heartbeats": heartbeats,
            "reconciliation_last": reconciliation,
            "checks": {check_type: age_seconds(seen) for check_type, seen in periodic_checks},
            "incidents": {severity: float(count) for severity, count in incidents},
        }


def ensure_registered() -> None:
    """Register the collector and drop the process-local gauges it replaces."""
    global _registered
    if _registered:
        return
    for gauge in (
        QUEUE_AGE,
        QUEUE_PENDING,
        RECONCILIATION_LAST,
        CHECK_FRESHNESS,
        WORKER_HEARTBEAT,
        OPEN_INCIDENTS,
    ):
        with contextlib.suppress(Exception):
            REGISTRY.unregister(gauge)
    REGISTRY.register(DatabaseCollector())
    _registered = True
