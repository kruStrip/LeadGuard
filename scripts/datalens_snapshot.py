#!/usr/bin/env python3
"""Export a DataLens-ready CSV snapshot of the LeadGuard BI numbers.

DataLens cannot reach the production database directly: PostgreSQL and the API
listen on loopback only (see docs/security.md), and only the free individual
DataLens seat is available. The supported path is therefore a CSV snapshot that
an analyst uploads to DataLens as a dataset.

This script logs in as a read-only operator, pulls the same aggregates the
analytics API and UI render, and writes them as flat CSV files plus a manifest
with row counts and SHA-256 checksums. It never prints credentials or the CSRF
token and it never writes ingestion traffic. The security block needs
``audit.read``, which the owner role does not hold by design, so a separate
``--security-login`` identity is used only for ``security.csv``.

Usage:
    scripts/datalens_snapshot.py --password "$LEADGUARD_PASSWORD" \
        --base-url https://leadguard.kotelnikova-ek.ru --days 30

The password may also come from the LEADGUARD_PASSWORD environment variable so
it does not land in shell history.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import http.cookiejar
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any


def _request(
    opener: urllib.request.OpenerDirector,
    base_url: str,
    path: str,
    *,
    csrf: str | None = None,
) -> bytes:
    request = urllib.request.Request(f"{base_url}{path}", headers={"Accept": "application/json"})
    if csrf:
        request.add_header("x-csrf-token", csrf)
    with opener.open(request, timeout=30) as response:
        return response.read()


def _flatten(prefix: str, value: Any, out: list[tuple[str, Any]]) -> None:
    if isinstance(value, dict):
        for key, nested in value.items():
            _flatten(f"{prefix}.{key}" if prefix else str(key), nested, out)
    elif isinstance(value, list):
        out.append((prefix, json.dumps(value, ensure_ascii=False, sort_keys=True)))
    else:
        out.append((prefix, value))


def _write_rows(path: Path, fieldnames: list[str], rows: list[dict[str, Any]]) -> int:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({name: row.get(name, "") for name in fieldnames})
    return len(rows)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _login(base_url: str, login: str, password: str) -> tuple[urllib.request.OpenerDirector, str]:
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    body = json.dumps({"login": login, "password": password}).encode("utf-8")
    login_request = urllib.request.Request(
        f"{base_url}/api/v1/auth/login",
        data=body,
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    with opener.open(login_request, timeout=30) as response:
        payload = json.loads(response.read())
    return opener, payload["user"]["csrf_token"]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--login", default="owner")
    parser.add_argument("--password", default=os.environ.get("LEADGUARD_PASSWORD", ""))
    parser.add_argument(
        "--security-login",
        default="security",
        help="identity with audit.read used only for security.csv",
    )
    parser.add_argument(
        "--security-password",
        default=os.environ.get("LEADGUARD_SECURITY_PASSWORD", ""),
        help="password for --security-login; defaults to --password",
    )
    parser.add_argument("--days", type=int, default=30, choices=range(1, 91))
    parser.add_argument("--out", default="")
    args = parser.parse_args()

    if not args.password:
        parser.error("--password or LEADGUARD_PASSWORD is required")
    args.security_password = args.security_password or args.password
    base_url = args.base_url.rstrip("/")

    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    out_dir = Path(args.out) if args.out else Path("datalens-snapshot") / stamp
    out_dir.mkdir(parents=True, exist_ok=True)

    try:
        opener, csrf = _login(base_url, args.login, args.password)
    except urllib.error.HTTPError as exc:
        print(f"login failed: HTTP {exc.code}", file=sys.stderr)
        return 1
    except urllib.error.URLError as exc:
        print(f"login failed: {exc.reason}", file=sys.stderr)
        return 1

    skipped: dict[str, str] = {}

    def fetch(name: str, *, opener=opener, csrf=csrf) -> dict[str, Any]:
        path = f"/api/v1/analytics/{name}?days={args.days}"
        try:
            return json.loads(_request(opener, base_url, path, csrf=csrf))
        except urllib.error.HTTPError as exc:
            skipped[name] = f"HTTP {exc.code}"
            return {}

    summary = fetch("summary")
    series = fetch("series")
    quality = fetch("quality")
    security = fetch("security")
    security_login: str | None = None
    if security:
        security_login = args.login
    else:
        # The owner role has no audit.read by design; a security-role identity
        # may be supplied separately so security.csv stays honest and populated.
        try:
            sec_opener, sec_csrf = _login(
                base_url, args.security_login, args.security_password
            )
        except (urllib.error.HTTPError, urllib.error.URLError) as exc:
            code = getattr(exc, "code", None)
            skipped["security"] = f"security login failed: HTTP {code}" if code else "security login failed"
        else:
            security = fetch("security", opener=sec_opener, csrf=sec_csrf)
            if security:
                security_login = args.security_login
                skipped.pop("security", None)

    files: list[Path] = []
    counts: dict[str, int] = {}

    flat: list[tuple[str, Any]] = []
    _flatten("", summary, flat)
    summary_rows = [{"metric": name, "value": value} for name, value in flat]
    summary_path = out_dir / "summary.csv"
    counts["summary.csv"] = _write_rows(summary_path, ["metric", "value"], summary_rows)
    files.append(summary_path)

    daily_rows = list(series.get("series") or [])
    daily_path = out_dir / "daily_series.csv"
    counts["daily_series.csv"] = _write_rows(
        daily_path, ["date", "total", "delivered", "problem"], daily_rows
    )
    files.append(daily_path)

    error_rows = list(series.get("errors") or [])
    errors_path = out_dir / "errors.csv"
    counts["errors.csv"] = _write_rows(errors_path, ["code", "outcome", "count"], error_rows)
    files.append(errors_path)

    source_rows = list(series.get("sources") or [])
    sources_path = out_dir / "sources.csv"
    counts["sources.csv"] = _write_rows(
        sources_path, ["source_id", "name", "total", "delivered", "problem"], source_rows
    )
    files.append(sources_path)

    if quality:
        flat = []
        _flatten("", quality, flat)
        rows = [{"metric": key, "value": value} for key, value in flat]
        path = out_dir / "quality.csv"
        counts["quality.csv"] = _write_rows(path, ["metric", "value"], rows)
        files.append(path)

    if security:
        security_rows: list[dict[str, Any]] = [
            {"metric": f"actions.{item['action']}.{item['result']}", "value": item["count"]}
            for item in security.get("actions") or []
        ]
        security_rows.append(
            {"metric": "denied_or_error", "value": security.get("denied_or_error", 0)}
        )
        path = out_dir / "security.csv"
        counts["security.csv"] = _write_rows(path, ["metric", "value"], security_rows)
        files.append(path)

    leads_csv = _request(
        opener,
        base_url,
        "/api/v1/leads/export.csv?date_from="
        f"{(datetime.now(UTC) - timedelta(days=args.days)).date().isoformat()}",
        csrf=csrf,
    )
    leads_path = out_dir / "leads.csv"
    leads_path.write_bytes(leads_csv)
    with leads_path.open("r", encoding="utf-8", newline="") as handle:
        counts["leads.csv"] = max(sum(1 for _ in csv.reader(handle)) - 1, 0)
    files.append(leads_path)

    manifest = {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "base_url": base_url,
        "login": args.login,
        "security_login": security_login,
        "days": args.days,
        "row_counts": counts,
        "skipped": skipped,
        "files": {path.name: {"bytes": path.stat().st_size, "sha256": _sha256(path)} for path in files},
        "note": "Synthetic training contour. Upload the CSVs to DataLens as CSV datasets; "
        "no database connection is used because PostgreSQL stays loopback-only.",
    }
    manifest_path = out_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    print(f"snapshot: {out_dir}")
    for name, row_count in counts.items():
        print(f"  {name}: {row_count} rows")
    for name, reason in skipped.items():
        print(f"  skipped {name}: {reason}")
    print(f"  manifest.json: {out_dir / 'manifest.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
