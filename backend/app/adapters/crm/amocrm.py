"""amoCRM adapter placeholder — intentionally BLOCKED for the educational core.

The official amoCRM API/OAuth flow and the availability of an allowed test
account were not verified in this environment. Per the project rules we do not
invent endpoints. The adapter fails closed with a clear, safe error instead of
pretending to deliver. Real implementation is tracked as P2/blocked in docs.
"""

from __future__ import annotations

from typing import Any

from app.adapters.crm.base import NOT_CONFIGURED, CRMResult


class AmoCRMAdapter:
    capabilities = {
        "external_id": False,
        "search": False,
        "atomic_idempotency": False,
        "search_consistency": "unknown",
        "verified": False,
    }

    def __init__(self, **_: Any) -> None:
        pass

    def _blocked(self) -> CRMResult:
        return CRMResult(
            kind=NOT_CONFIGURED,
            detail=(
                "amoCRM adapter is not configured: verified API documentation, "
                "OAuth client and an allowed test account are required"
            ),
        )

    def check_connection(self) -> CRMResult:
        return self._blocked()

    def create_lead(self, payload: dict[str, Any], external_id: str) -> CRMResult:
        return self._blocked()

    def find_by_external_id(self, external_id: str) -> CRMResult:
        return self._blocked()

    def verify_delivery(self, external_id: str, expected: dict[str, Any] | None = None) -> CRMResult:
        return self._blocked()

    def close(self) -> None:
        return None
