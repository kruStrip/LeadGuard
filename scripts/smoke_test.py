#!/usr/bin/env python3
"""Authenticated smoke test for a running LeadGuard instance.

Checks health, login, a read-only API endpoint and the web UI. It never sends
ingestion traffic and never prints secrets.
"""

from __future__ import annotations

import argparse
import sys

import httpx


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--login", default="admin")
    parser.add_argument("--password", required=True)
    parser.add_argument("--metrics-token", default="")
    parser.add_argument(
        "--metrics-base-url",
        default="",
        help="where /metrics is reachable; defaults to --base-url. Use the "
        "loopback URL when --base-url points at the public site, which "
        "deliberately returns 404 for /metrics.",
    )
    args = parser.parse_args()

    failures: list[str] = []
    with httpx.Client(base_url=args.base_url, timeout=10, follow_redirects=False) as client:
        live = client.get("/health/live")
        print(f"health/live: {live.status_code}")
        if live.status_code != 200:
            failures.append("health/live")

        ready = client.get("/health/ready")
        print(f"health/ready: {ready.status_code}")
        if ready.status_code != 200:
            failures.append("health/ready")

        login = client.post(
            "/api/v1/auth/login", json={"login": args.login, "password": args.password}
        )
        print(f"login: {login.status_code}")
        if login.status_code != 200:
            failures.append("login")
        else:
            headers = {"x-csrf-token": login.json()["user"]["csrf_token"]}
            leads = client.get("/api/v1/leads?limit=1", headers=headers)
            print(f"api/leads: {leads.status_code}")
            if leads.status_code != 200:
                failures.append("api/leads")
            page = client.get("/app")
            print(f"web/app: {page.status_code}")
            if page.status_code != 200:
                failures.append("web/app")

        if args.metrics_token:
            metrics_base = (args.metrics_base_url or args.base_url).rstrip("/")
            metrics = httpx.get(
                f"{metrics_base}/metrics",
                headers={"authorization": f"Bearer {args.metrics_token}"},
                timeout=10,
            )
            print(f"metrics: {metrics.status_code}")
            if metrics.status_code != 200:
                failures.append("metrics")

    if failures:
        print("SMOKE TEST FAILED: " + ", ".join(failures), file=sys.stderr)
        return 1
    print("SMOKE TEST PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
