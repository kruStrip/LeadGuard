"""HTTP adapter for the mandatory local CRM emulator."""

from __future__ import annotations

import time
from typing import Any
from urllib.parse import quote

import httpx

from app.adapters.crm.base import (
    AUTH,
    CONNECTION_ERROR,
    CREATED,
    FOUND,
    MALFORMED,
    MISMATCH,
    MISSING,
    RATE_LIMITED,
    REJECTED,
    SERVER_ERROR,
    TIMEOUT,
    UNAVAILABLE,
    VERIFIED,
    CRMResult,
    mapped_fields,
)
from app.core.security import scrub


class EmulatorCRMAdapter:
    capabilities = {
        "external_id": True,
        "search": True,
        "atomic_idempotency": True,
        "search_consistency": "eventual",
        "rate_limits_documented": False,
    }

    def __init__(
        self,
        *,
        base_url: str,
        mapping: dict[str, Any] | None = None,
        timeout: float = 5.0,
        transport: httpx.BaseTransport | None = None,
        control_token: str | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.mapping = mapping or {}
        self.timeout = timeout
        self._client = httpx.Client(
            base_url=self.base_url,
            timeout=timeout,
            transport=transport,
            follow_redirects=False,
            headers={"User-Agent": "LeadGuard/0.1"},
        )
        self.control_token = control_token

    def close(self) -> None:
        self._client.close()

    def _result(self, response: httpx.Response, *, default_detail: str = "") -> CRMResult:
        code = response.status_code
        safe: dict[str, Any] = {}
        try:
            data = response.json()
            if isinstance(data, dict):
                safe = scrub(
                    {
                        k: data.get(k)
                        for k in ("id", "external_id", "status", "error", "message", "code")
                        if k in data
                    }
                )
        except ValueError:
            data = None
        if 200 <= code < 300:
            crm_id = None
            if isinstance(data, dict):
                raw_id = data.get("id") or data.get("crm_id")
                if raw_id is not None:
                    crm_id = str(raw_id)
            if not crm_id and code != 204:
                return CRMResult(
                    kind=MALFORMED,
                    http_code=code,
                    detail="CRM response has no record identifier",
                    ambiguous=True,
                    safe_response=safe,
                )
            return CRMResult(kind=CREATED, http_code=code, crm_id=crm_id, safe_response=safe)
        if code in (401,):
            return CRMResult(
                kind=AUTH, http_code=code, detail="CRM rejected authorization", safe_response=safe
            )
        if code == 403:
            return CRMResult(
                kind="forbidden", http_code=code, detail="CRM denied the operation", safe_response=safe
            )
        if code in (400, 422):
            return CRMResult(
                kind=REJECTED,
                http_code=code,
                detail=default_detail or "CRM rejected the lead payload",
                safe_response=safe,
            )
        if code == 429:
            retry_after = None
            header = response.headers.get("retry-after")
            if header:
                try:
                    retry_after = max(0, int(header))
                except ValueError:
                    retry_after = None
            return CRMResult(
                kind=RATE_LIMITED,
                http_code=code,
                detail="CRM rate limit response",
                retryable=True,
                retry_after=retry_after,
                safe_response=safe,
            )
        if code >= 500:
            return CRMResult(
                kind=SERVER_ERROR,
                http_code=code,
                detail="CRM server error",
                retryable=True,
                ambiguous=True,
                safe_response=safe,
            )
        return CRMResult(
            kind=UNAVAILABLE,
            http_code=code,
            detail="unexpected CRM response",
            safe_response=safe,
        )

    def check_connection(self) -> CRMResult:
        try:
            response = self._client.get("/health")
        except httpx.TimeoutException:
            return CRMResult(kind=TIMEOUT, detail="CRM health check timed out", retryable=True)
        except httpx.HTTPError as exc:
            return CRMResult(kind=CONNECTION_ERROR, detail=type(exc).__name__, retryable=True)
        if response.status_code == 200:
            return CRMResult(kind=VERIFIED, http_code=200, detail="connection ok")
        return self._result(response, default_detail="CRM health check failed")

    def create_lead(self, payload: dict[str, Any], external_id: str) -> CRMResult:
        body = {
            "external_id": external_id,
            "fields": mapped_fields(payload, self.mapping),
            "meta": {"source": "leadguard"},
        }
        started = time.perf_counter()
        try:
            response = self._client.post("/api/v1/leads", json=body)
        except httpx.TimeoutException:
            return CRMResult(
                kind=TIMEOUT,
                detail="CRM request timed out; outcome unknown",
                ambiguous=True,
                retryable=False,
                evidence={"phase": "create", "duration_ms": int((time.perf_counter() - started) * 1000)},
            )
        except httpx.HTTPError as exc:
            return CRMResult(
                kind=CONNECTION_ERROR,
                detail=f"CRM connection error: {type(exc).__name__}",
                ambiguous=True,
                retryable=True,
            )
        return self._result(response)

    def find_by_external_id(self, external_id: str) -> CRMResult:
        try:
            response = self._client.get(f"/api/v1/leads/by-external/{quote(external_id, safe='')}")
        except httpx.TimeoutException:
            return CRMResult(kind=TIMEOUT, detail="CRM search timed out", ambiguous=True)
        except httpx.HTTPError as exc:
            return CRMResult(kind=CONNECTION_ERROR, detail=type(exc).__name__, ambiguous=True)
        if response.status_code == 404:
            return CRMResult(kind=MISSING, http_code=404, detail="record not found")
        if response.status_code == 200:
            try:
                data = response.json()
            except ValueError:
                return CRMResult(
                    kind=MALFORMED, http_code=200, detail="malformed search response", ambiguous=True
                )
            crm_id = data.get("id") if isinstance(data, dict) else None
            if crm_id is None:
                return CRMResult(
                    kind=MALFORMED, http_code=200, detail="search response has no id", ambiguous=True
                )
            return CRMResult(
                kind=FOUND,
                http_code=200,
                crm_id=str(crm_id),
                safe_response=scrub({"id": crm_id, "external_id": data.get("external_id")}),
            )
        return self._result(response, default_detail="CRM search failed")

    def verify_delivery(self, external_id: str, expected: dict[str, Any] | None = None) -> CRMResult:
        found = self.find_by_external_id(external_id)
        if found.kind != FOUND:
            return found
        if not expected:
            return CRMResult(
                kind=VERIFIED, http_code=found.http_code, crm_id=found.crm_id, detail="record found"
            )
        try:
            response = self._client.get(f"/api/v1/leads/by-external/{quote(external_id, safe='')}")
            data = response.json()
        except (httpx.HTTPError, ValueError):
            return CRMResult(
                kind=UNAVAILABLE,
                crm_id=found.crm_id,
                detail="unable to read record fields for verification",
                ambiguous=True,
            )
        actual = data.get("fields") if isinstance(data, dict) else None
        if not isinstance(actual, dict):
            return CRMResult(
                kind=MALFORMED, crm_id=found.crm_id, detail="record fields unavailable", ambiguous=True
            )
        for key, value in expected.items():
            if value in (None, ""):
                continue
            if str(actual.get(key, "")) != str(value):
                return CRMResult(
                    kind=MISMATCH,
                    http_code=found.http_code,
                    crm_id=found.crm_id,
                    detail=f"field mismatch: {key}",
                    safe_response={"mismatched_field": key},
                )
        return CRMResult(
            kind=VERIFIED,
            http_code=found.http_code,
            crm_id=found.crm_id,
            detail="record and required fields verified",
        )
