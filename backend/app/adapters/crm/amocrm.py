"""amoCRM API v4 adapter for an external integration with a long-lived token.

The adapter never guesses endpoints: it uses the documented ``/api/v4/leads``
and ``/api/v4/leads/{id}/notes`` resources. Because amoCRM leads have no
external identifier, every lead carries a deterministic marker in its name
(``[LG<trace_id>]``) and the same trace in a plain note. Verification reads the
lead back by id and, when contact fields are mapped, checks the note text.

Secrets are never stored here: the bearer token is provided by the factory from
the secret store or the process environment.
"""

from __future__ import annotations

import time
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

import httpx

from app.adapters.crm.base import (
    AUTH,
    CONNECTION_ERROR,
    CREATED,
    FORBIDDEN,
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

TRACE_PREFIX = "LG"
NAME_LIMIT = 200
NOTE_LIMIT = 5000
NOTE_FIELDS = (("phone", "Телефон"), ("email", "Email"), ("comment", "Комментарий"), ("source", "Источник"))


def compose_name(base_name: str, external_id: str) -> str:
    """Build a lead name that is searchable and keeps the trace visible."""
    marker = f"[{TRACE_PREFIX}{external_id}]"
    room = max(1, NAME_LIMIT - len(marker) - 1)
    base = (base_name or "LeadGuard lead").strip()[:room]
    return f"{base} {marker}"


def trace_marker(external_id: str) -> str:
    return f"[{TRACE_PREFIX}{external_id}]"


def coerce_price(value: Any) -> int | None:
    """amoCRM stores ``price`` as an integer; round half-up and reject garbage."""
    if value in (None, ""):
        return None
    try:
        return int(Decimal(str(value)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    except (InvalidOperation, ValueError):
        return None


class AmoCRMAdapter:
    capabilities = {
        "external_id": False,
        "search": True,
        "atomic_idempotency": False,
        "search_consistency": "eventual",
        "verified": True,
        "trace_marker": TRACE_PREFIX,
    }

    def __init__(
        self,
        *,
        base_url: str,
        access_token: str,
        mapping: dict[str, Any] | None = None,
        timeout: float = 5.0,
        pipeline_id: int | None = None,
        status_id: int | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.mapping = mapping or {}
        self.timeout = timeout
        self.pipeline_id = pipeline_id
        self.status_id = status_id
        self._recent: dict[str, str] = {}
        self._client = httpx.Client(
            base_url=self.base_url,
            timeout=timeout,
            transport=transport,
            follow_redirects=False,
            headers={
                "Authorization": f"Bearer {access_token}",
                "User-Agent": "LeadGuard/0.1",
                "Accept": "application/json",
            },
        )

    def close(self) -> None:
        self._client.close()

    # -- response mapping -------------------------------------------------

    def _safe_error(self, response: httpx.Response) -> dict[str, Any]:
        try:
            data = response.json()
        except ValueError:
            return {}
        if not isinstance(data, dict):
            return {}
        return scrub(
            {
                key: data.get(key)
                for key in ("title", "detail", "status", "type", "code", "message")
                if data.get(key) is not None
            }
        )

    def _error_result(self, response: httpx.Response, *, default_detail: str = "") -> CRMResult:
        code = response.status_code
        safe = self._safe_error(response)
        if code in (401, 403):
            kind = AUTH if code == 401 else FORBIDDEN
            return CRMResult(
                kind=kind, http_code=code, detail="amoCRM denied authorization", safe_response=safe
            )
        if code in (400, 422):
            return CRMResult(
                kind=REJECTED,
                http_code=code,
                detail=default_detail or "amoCRM rejected the payload",
                safe_response=safe,
            )
        if code == 404:
            return CRMResult(kind=MISSING, http_code=code, detail="no such entity", safe_response=safe)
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
                detail="amoCRM rate limit response",
                retryable=True,
                retry_after=retry_after,
                safe_response=safe,
            )
        if code >= 500:
            return CRMResult(
                kind=SERVER_ERROR,
                http_code=code,
                detail="amoCRM server error",
                retryable=True,
                ambiguous=True,
                safe_response=safe,
            )
        return CRMResult(
            kind=UNAVAILABLE, http_code=code, detail="unexpected amoCRM response", safe_response=safe
        )

    def _malformed(self, response: httpx.Response, what: str) -> CRMResult:
        return CRMResult(
            kind=MALFORMED,
            http_code=response.status_code,
            detail=f"malformed amoCRM {what}",
            ambiguous=True,
        )

    def _transport_failure(self, exc: httpx.HTTPError, *, phase: str) -> CRMResult:
        started_detail = f"amoCRM {phase}"
        if isinstance(exc, httpx.TimeoutException):
            return CRMResult(
                kind=TIMEOUT, detail=f"{started_detail} timed out; outcome unknown", ambiguous=True
            )
        return CRMResult(
            kind=CONNECTION_ERROR,
            detail=f"{started_detail} connection error: {type(exc).__name__}",
            retryable=True,
            ambiguous=True,
        )

    # -- payload construction ---------------------------------------------

    def _lead_body(self, payload: dict[str, Any], external_id: str) -> tuple[dict[str, Any] | None, str]:
        fields = mapped_fields(payload, self.mapping)
        body: dict[str, Any] = {"name": compose_name(str(fields.get("name") or ""), external_id)}
        amount = fields.get("amount")
        if amount not in (None, ""):
            price = coerce_price(amount)
            if price is None:
                return None, "amount is not numeric"
            body["price"] = price
        if self.pipeline_id:
            body["pipeline_id"] = self.pipeline_id
        if self.status_id:
            body["status_id"] = self.status_id
        return body, ""

    def _note_text(self, payload: dict[str, Any], external_id: str) -> str:
        fields = mapped_fields(payload, self.mapping)
        lines = [f"LeadGuard trace: {external_id}"]
        for key, label in NOTE_FIELDS:
            value = fields.get(key)
            if value not in (None, ""):
                lines.append(f"{label}: {str(value)[:1000]}")
        if len(lines) == 1:
            return ""
        return "\n".join(lines)[:NOTE_LIMIT]

    # -- API calls --------------------------------------------------------

    def check_connection(self) -> CRMResult:
        try:
            response = self._client.get("/api/v4/account")
        except httpx.HTTPError as exc:
            return self._transport_failure(exc, phase="health check")
        if 200 <= response.status_code < 300:
            return CRMResult(kind=VERIFIED, http_code=response.status_code, detail="connection ok")
        return self._error_result(response, default_detail="amoCRM health check failed")

    def create_lead(self, payload: dict[str, Any], external_id: str) -> CRMResult:
        body, problem = self._lead_body(payload, external_id)
        if body is None:
            return CRMResult(kind=REJECTED, detail=problem, evidence={"phase": "create", "problem": "amount"})
        started = time.perf_counter()
        try:
            response = self._client.post("/api/v4/leads", json=[body])
        except httpx.HTTPError as exc:
            result = self._transport_failure(exc, phase="lead create")
            result.evidence = {
                "phase": "create",
                "duration_ms": int((time.perf_counter() - started) * 1000),
            }
            return result
        if not 200 <= response.status_code < 300:
            return self._error_result(response, default_detail="amoCRM rejected the lead")

        crm_id: str | None = None
        request_id: str | None = None
        try:
            data = response.json()
        except ValueError:
            data = None
        embedded = data.get("_embedded") if isinstance(data, dict) else None
        created = embedded.get("leads") if isinstance(embedded, dict) else None
        if isinstance(created, list) and created and isinstance(created[0], dict):
            raw_id = created[0].get("id")
            if raw_id is not None:
                crm_id = str(raw_id)
            request_id = created[0].get("request_id")
        if not crm_id:
            return CRMResult(
                kind=MALFORMED,
                http_code=response.status_code,
                detail="amoCRM create response has no lead id",
                ambiguous=True,
                safe_response=self._safe_error(response),
            )

        self._recent[external_id] = crm_id
        if len(self._recent) > 64:
            self._recent.pop(next(iter(self._recent)))
        note_created, note_code = self._create_note(crm_id, payload, external_id)
        return CRMResult(
            kind=CREATED,
            http_code=response.status_code,
            crm_id=crm_id,
            safe_response=scrub({"lead_id": crm_id, "request_id": request_id}),
            evidence={
                "phase": "create",
                "duration_ms": int((time.perf_counter() - started) * 1000),
                "note_created": note_created,
                "note_http_code": note_code,
            },
        )

    def _create_note(self, crm_id: str, payload: dict[str, Any], external_id: str) -> tuple[bool, int | None]:
        text = self._note_text(payload, external_id)
        if not text:
            return True, None
        try:
            response = self._client.post(
                f"/api/v4/leads/{crm_id}/notes",
                json=[{"note_type": "common", "params": {"text": text}}],
            )
        except httpx.HTTPError:
            return False, None
        return (200 <= response.status_code < 300), response.status_code

    def find_by_external_id(self, external_id: str) -> CRMResult:
        cached = self._recent.get(external_id)
        if cached:
            return CRMResult(kind=FOUND, crm_id=cached, detail="lead id from the create response")
        try:
            response = self._client.get(
                "/api/v4/leads", params={"query": f"{TRACE_PREFIX}{external_id}", "limit": 50}
            )
        except httpx.HTTPError as exc:
            return self._transport_failure(exc, phase="lead search")
        if response.status_code == 204:
            return CRMResult(kind=MISSING, http_code=204, detail="amoCRM returned no leads")
        if not 200 <= response.status_code < 300:
            return self._error_result(response, default_detail="amoCRM search failed")
        try:
            data = response.json()
        except ValueError:
            return self._malformed(response, "search response")
        leads = data.get("_embedded", {}).get("leads") if isinstance(data, dict) else None
        if not leads:
            return CRMResult(
                kind=MISSING, http_code=response.status_code, detail="lead not found by trace"
            )
        marker = trace_marker(external_id)
        for lead in leads:
            if isinstance(lead, dict) and marker in str(lead.get("name") or ""):
                return CRMResult(
                    kind=FOUND,
                    http_code=response.status_code,
                    crm_id=str(lead.get("id")),
                    safe_response=scrub({"lead_id": lead.get("id")}),
                )
        return CRMResult(
            kind=MISSING, http_code=response.status_code, detail="trace marker absent from results"
        )

    def _get_lead(self, crm_id: str) -> tuple[dict[str, Any] | None, CRMResult | None]:
        try:
            response = self._client.get(f"/api/v4/leads/{crm_id}")
        except httpx.HTTPError as exc:
            return None, self._transport_failure(exc, phase="lead read")
        if not 200 <= response.status_code < 300:
            return None, self._error_result(response, default_detail="amoCRM lead read failed")
        try:
            data = response.json()
        except ValueError:
            return None, self._malformed(response, "lead response")
        if not isinstance(data, dict):
            return None, self._malformed(response, "lead payload")
        return data, None

    def _note_texts(self, crm_id: str) -> tuple[str | None, CRMResult | None]:
        try:
            response = self._client.get(f"/api/v4/leads/{crm_id}/notes", params={"limit": 50})
        except httpx.HTTPError as exc:
            return None, self._transport_failure(exc, phase="note read")
        if response.status_code == 204:
            return "", None
        if not 200 <= response.status_code < 300:
            return None, self._error_result(response, default_detail="amoCRM note read failed")
        try:
            data = response.json()
        except ValueError:
            return None, self._malformed(response, "note response")
        notes = data.get("_embedded", {}).get("notes") if isinstance(data, dict) else None
        if not notes:
            return "", None
        parts = []
        for note in notes:
            if not isinstance(note, dict):
                continue
            params = note.get("params") or {}
            if isinstance(params, dict) and params.get("text"):
                parts.append(str(params["text"]))
        return "\n".join(parts), None

    def verify_delivery(self, external_id: str, expected: dict[str, Any] | None = None) -> CRMResult:
        found = self.find_by_external_id(external_id)
        if found.kind != FOUND:
            return found
        crm_id = found.crm_id or ""
        lead, error = self._get_lead(crm_id)
        if error is not None:
            return error
        assert lead is not None

        expected = expected or {}
        actual_name = str(lead.get("name") or "")
        if "name" in expected and expected.get("name") not in (None, ""):
            if actual_name != compose_name(str(expected["name"]), external_id):
                return CRMResult(
                    kind=MISMATCH,
                    http_code=200,
                    crm_id=crm_id,
                    detail="field mismatch: name",
                    safe_response={"mismatched_field": "name"},
                )
        elif trace_marker(external_id) not in actual_name:
            return CRMResult(kind=MISMATCH, http_code=200, crm_id=crm_id, detail="trace marker mismatch")

        if expected.get("amount") not in (None, ""):
            wanted = coerce_price(expected["amount"])
            if wanted is not None and lead.get("price") is not None and int(lead["price"]) != wanted:
                return CRMResult(
                    kind=MISMATCH,
                    http_code=200,
                    crm_id=crm_id,
                    detail="field mismatch: price",
                    safe_response={"mismatched_field": "price"},
                )

        if (
            self.pipeline_id
            and lead.get("pipeline_id") is not None
            and int(lead["pipeline_id"]) != self.pipeline_id
        ):
            return CRMResult(
                kind=MISMATCH,
                http_code=200,
                crm_id=crm_id,
                detail="field mismatch: pipeline_id",
                safe_response={"mismatched_field": "pipeline_id"},
            )
        if self.status_id and lead.get("status_id") is not None and int(lead["status_id"]) != self.status_id:
            return CRMResult(
                kind=MISMATCH,
                http_code=200,
                crm_id=crm_id,
                detail="field mismatch: status_id",
                safe_response={"mismatched_field": "status_id"},
            )

        note_keys = [key for key, _label in NOTE_FIELDS if expected.get(key) not in (None, "")]
        if note_keys:
            texts, note_error = self._note_texts(crm_id)
            if note_error is not None:
                return note_error
            if not texts:
                return CRMResult(
                    kind=UNAVAILABLE,
                    http_code=200,
                    crm_id=crm_id,
                    detail="lead note is not visible yet",
                    ambiguous=True,
                )
            for key in note_keys:
                if str(expected[key])[:1000] not in texts:
                    return CRMResult(
                        kind=MISMATCH,
                        http_code=200,
                        crm_id=crm_id,
                        detail=f"field mismatch: note.{key}",
                        safe_response={"mismatched_field": f"note.{key}"},
                    )

        return CRMResult(
            kind=VERIFIED,
            http_code=200,
            crm_id=crm_id,
            detail="lead, trace marker and mapped fields verified",
        )