"""CRM adapter contract shared by the emulator and real CRM adapters."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

# Result kinds are internal and intentionally do not claim external API semantics.
CREATED = "created"
FOUND = "found"
VERIFIED = "verified"
MISSING = "missing"
MISMATCH = "mismatch"
AUTH = "auth_error"
FORBIDDEN = "forbidden"
REJECTED = "rejected"
RATE_LIMITED = "rate_limited"
SERVER_ERROR = "server_error"
TIMEOUT = "timeout"
CONNECTION_ERROR = "connection_error"
MALFORMED = "malformed"
UNAVAILABLE = "unavailable"
NOT_CONFIGURED = "not_configured"


@dataclass
class CRMResult:
    kind: str
    http_code: int | None = None
    crm_id: str | None = None
    detail: str = ""
    retryable: bool = False
    ambiguous: bool = False
    retry_after: int | None = None
    safe_response: dict[str, Any] = field(default_factory=dict)
    evidence: dict[str, Any] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.kind in {CREATED, FOUND, VERIFIED}


class CRMAdapter(Protocol):
    capabilities: dict[str, Any]

    def check_connection(self) -> CRMResult: ...

    def create_lead(self, payload: dict[str, Any], external_id: str) -> CRMResult: ...

    def find_by_external_id(self, external_id: str) -> CRMResult: ...

    def verify_delivery(
        self, external_id: str, expected: dict[str, Any] | None = None
    ) -> CRMResult: ...

    def close(self) -> None: ...


def mapped_fields(payload: dict[str, Any], mapping: dict[str, Any]) -> dict[str, Any]:
    """Apply a trusted integration mapping; never trust field names from callers."""
    if not mapping:
        return {
            key: payload[key]
            for key in ("name", "phone", "email", "comment", "amount", "source")
            if payload.get(key) not in (None, "")
        }
    result: dict[str, Any] = {}
    for target, source in mapping.items():
        if isinstance(source, str) and source in payload and payload[source] not in (None, ""):
            result[target] = payload[source]
    return result
