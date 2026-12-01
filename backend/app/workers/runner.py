"""Background worker loops: publisher, delivery, checks and reconciliation.

Each loop runs in its own process (or thread for the ``all`` demo mode) and
writes an independent heartbeat. Workers never call an external CRM inside a
database transaction; the delivery service owns that boundary.
"""

from __future__ import annotations

import contextlib
import signal
import threading
import time
from collections.abc import Callable

from app.core.clock import get_clock
from app.core.config import get_settings
from app.core.logging import configure_logging, get_logger, set_component
from app.db.db import session_scope
from app.modules.delivery.service import process_due
from app.modules.monitoring.service import record_worker_heartbeat, run_platform_checks
from app.modules.outbox.service import publish_due
from app.modules.reconciliation.service import reconcile

log = get_logger("leadguard.worker")

_stop = threading.Event()


def _beat(component: str, details: dict | None = None) -> None:
    try:
        with session_scope() as db:
            record_worker_heartbeat(db, component, details)
    except Exception:  # pragma: no cover - heartbeat must not kill the worker
        log.warning("heartbeat failed", extra={"component": component})


def publisher_step() -> int:
    with session_scope() as db:
        published = publish_due(db, get_clock().now())
    return published


def delivery_step() -> int:
    report = process_due(get_settings().worker_batch)
    return report.processed


def checks_step() -> int:
    with session_scope() as db:
        checks = run_platform_checks(db)
    return len(checks)


def reconcile_step() -> int:
    with session_scope() as db:
        report = reconcile(db, limit=50)
    return report.checked


STEPS: dict[str, Callable[[], int]] = {
    "publisher": publisher_step,
    "delivery": delivery_step,
    "checks": checks_step,
    "reconcile": reconcile_step,
}

INTERVALS = {
    "publisher": lambda: 1.0,
    "delivery": lambda: 1.0,
    "checks": lambda: 60.0,
    "reconcile": lambda: float(get_settings().reconciliation_interval_seconds),
}


def run(name: str, *, once: bool = False) -> None:
    if name not in STEPS:
        raise SystemExit(f"unknown worker: {name}")
    configure_logging("INFO")
    set_component(name)
    settings = get_settings()
    step = STEPS[name]
    interval = INTERVALS[name]()
    last_beat = 0.0
    log.info("worker starting", extra={"worker": name, "once": once})
    while not _stop.is_set():
        started = time.monotonic()
        try:
            processed = step()
            if processed:
                log.info("worker step", extra={"worker": name, "processed": processed})
        except Exception as exc:
            log.error("worker step failed", extra={"worker": name}, exc_info=exc)
            interval = max(interval, 5.0)
        now = time.monotonic()
        if now - last_beat >= settings.worker_heartbeat_seconds:
            _beat(name, {"iteration_ok": True})
            last_beat = now
        if once:
            break
        # Wake up while waiting so a worker with a long interval (for example
        # reconciliation every 300 s) still records a heartbeat every
        # WORKER_HEARTBEAT_SECONDS instead of looking stale between runs.
        next_run = started + max(0.2, interval)
        while not _stop.is_set():
            remaining = next_run - time.monotonic()
            if remaining <= 0:
                break
            _stop.wait(min(1.0, remaining))
            now = time.monotonic()
            if now - last_beat >= settings.worker_heartbeat_seconds:
                _beat(name, {"iteration_ok": True})
                last_beat = now
    log.info("worker stopped", extra={"worker": name})


def run_all(*, once: bool = False) -> None:
    threads = [
        threading.Thread(target=run, args=(name,), kwargs={"once": once}, name=f"worker-{name}")
        for name in ("publisher", "delivery", "checks", "reconcile")
    ]
    for thread in threads:
        thread.start()
    try:
        for thread in threads:
            thread.join()
    except KeyboardInterrupt:  # pragma: no cover - interactive stop
        _stop.set()


def stop(*_args) -> None:  # pragma: no cover - signal wiring
    _stop.set()


for _sig in (signal.SIGINT, signal.SIGTERM):  # pragma: no cover - process level
    with contextlib.suppress(ValueError):
        signal.signal(_sig, stop)
