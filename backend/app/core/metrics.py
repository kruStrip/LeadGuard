"""Prometheus metrics with bounded labels (no PII, no high cardinality)."""

from __future__ import annotations

from prometheus_client import Counter, Gauge, Histogram

HTTP_REQUESTS = Counter(
    "leadguard_http_requests_total", "HTTP requests", ["method", "route", "status"]
)
HTTP_LATENCY = Histogram(
    "leadguard_http_request_duration_seconds", "HTTP request latency", ["method", "route"]
)
INGEST_EVENTS = Counter("leadguard_ingest_events_total", "Ingested source events", ["result"])
DELIVERY_OUTCOMES = Counter("leadguard_delivery_outcomes_total", "Delivery attempt outcomes", ["outcome"])
DELIVERY_LATENCY = Histogram(
    "leadguard_delivery_latency_seconds",
    "Time from receipt to confirmed delivery",
    buckets=(1, 5, 15, 60, 300, 900, 3600, 21600),
)
QUEUE_AGE = Gauge("leadguard_queue_oldest_ready_seconds", "Age of the oldest ready queue item")
QUEUE_PENDING = Gauge("leadguard_queue_pending", "Pending outbox items")
RECONCILIATION_LAST = Gauge(
    "leadguard_reconciliation_last_run_timestamp", "Unix timestamp of the last reconciliation run"
)
CHECK_FRESHNESS = Gauge(
    "leadguard_check_freshness_seconds", "Age of the newest check", ["check_type"]
)
WORKER_HEARTBEAT = Gauge(
    "leadguard_worker_last_heartbeat_timestamp", "Unix timestamp of worker heartbeat", ["component"]
)
OPEN_INCIDENTS = Gauge("leadguard_open_incidents", "Open incidents", ["severity"])
