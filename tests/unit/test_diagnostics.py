"""Diagnostics must state facts, hypotheses, unknowns and a safe action."""

from __future__ import annotations

import pytest

from app.modules.diagnostics.rules import diagnose


@pytest.mark.parametrize(
    ("kwargs", "category"),
    [
        ({"http_code": 401}, "auth_error"),
        ({"http_code": 403}, "access_denied"),
        ({"http_code": 422}, "data_mismatch"),
        ({"http_code": 429}, "rate_limited"),
        ({"http_code": 500}, "infrastructure_error"),
        ({"error_code": "timeout", "ambiguous": True}, "timeout_unknown"),
        ({"error_code": "mismatch"}, "data_mismatch"),
        ({"verification_status": "missing_observed"}, "missing_observed"),
        ({"verification_status": "confirmed"}, "delivered"),
    ],
)
def test_every_diagnosis_is_explicit(kwargs: dict, category: str) -> None:
    diagnosis = diagnose(**kwargs)
    assert diagnosis.category == category
    assert diagnosis.facts, diagnosis
    assert diagnosis.recommendation
    assert diagnosis.confidence in {"confirmed", "hypothesis", "unknown"}


def test_auth_error_does_not_claim_expired_token_as_fact() -> None:
    diagnosis = diagnose(http_code=401)
    assert "Токен мог быть отозван или заменён." in diagnosis.hypotheses
    assert all("токен истёк" not in fact.lower() for fact in diagnosis.facts)
    assert diagnosis.unknowns


def test_unknown_root_cause_is_honest() -> None:
    diagnosis = diagnose(error_code="mystery")
    assert diagnosis.category == "unknown_root_cause"
    assert diagnosis.confidence == "unknown"
    assert diagnosis.unknowns


def test_retry_exhaustion() -> None:
    diagnosis = diagnose(attempts=5, max_attempts=5)
    assert diagnosis.category == "unknown_root_cause"
    assert "Исчерпан лимит попыток (5)." in diagnosis.facts
