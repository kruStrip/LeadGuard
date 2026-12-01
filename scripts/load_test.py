#!/usr/bin/env python3
"""Read-only search load test with a fixed, documented configuration.

It logs in through the JSON API, reuses the session cookie and measures the
latency of ``GET /api/v1/leads``. It is deliberately small so it can run on the
education VM without flooding it.

Example:
    scripts/load_test.py --base-url http://127.0.0.1:8080 \
        --login admin --password '...' --requests 200 --concurrency 10
"""

from __future__ import annotations

import argparse
import asyncio
import statistics
import time

import httpx


async def worker(
    client: httpx.AsyncClient, latencies: list[float], errors: list[str]
) -> None:
    started = time.perf_counter()
    try:
        response = await client.get("/api/v1/leads", params={"limit": 20, "query": "Тест"})
        elapsed = time.perf_counter() - started
        if response.status_code == 200:
            latencies.append(elapsed)
        else:
            errors.append(f"HTTP {response.status_code}")
    except Exception as exc:
        errors.append(type(exc).__name__)


def percentile(values: list[float], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, round(fraction * (len(ordered) - 1)))
    return ordered[index]


async def run(args: argparse.Namespace) -> int:
    timeout = httpx.Timeout(20.0)
    async with httpx.AsyncClient(base_url=args.base_url, timeout=timeout) as client:
        login = await client.post(
            "/api/v1/auth/login", json={"login": args.login, "password": args.password}
        )
        if login.status_code != 200:
            print(f"login failed: HTTP {login.status_code}")
            return 1
        csrf = login.json()["user"]["csrf_token"]
        client.headers["x-csrf-token"] = csrf

        latencies: list[float] = []
        errors: list[str] = []
        tasks = [worker(client, latencies, errors) for _ in range(args.requests)]
        started = time.perf_counter()
        for offset in range(0, len(tasks), args.concurrency):
            await asyncio.gather(*tasks[offset : offset + args.concurrency])
        wall = time.perf_counter() - started

    if not latencies:
        print(f"no successful requests; errors={errors[:5]}")
        return 1

    print(f"requests: {len(latencies)} ok, {len(errors)} failed")
    print(f"wall_seconds: {wall:.2f}")
    print(f"throughput_rps: {len(latencies) / wall:.2f}")
    print(f"p50_ms: {percentile(latencies, 0.50) * 1000:.1f}")
    print(f"p95_ms: {percentile(latencies, 0.95) * 1000:.1f}")
    print(f"p99_ms: {percentile(latencies, 0.99) * 1000:.1f}")
    print(f"mean_ms: {statistics.mean(latencies) * 1000:.1f}")
    return 0 if not errors else 1


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8080")
    parser.add_argument("--login", default="admin")
    parser.add_argument("--password", required=True)
    parser.add_argument("--requests", type=int, default=200)
    parser.add_argument("--concurrency", type=int, default=10)
    args = parser.parse_args()
    if args.requests < 1 or args.concurrency < 1:
        parser.error("requests and concurrency must be positive")
    return asyncio.run(run(args))


if __name__ == "__main__":
    raise SystemExit(main())
