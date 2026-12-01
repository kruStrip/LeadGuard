"""Password hashing, tokens, CSRF, HMAC and data masking."""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import string
from datetime import UTC, datetime, timedelta
from typing import Any

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

_hasher = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=2)

SENSITIVE_KEYS = {
    "password",
    "password_hash",
    "secret",
    "secret_ref",
    "token",
    "access_token",
    "refresh_token",
    "authorization",
    "api_key",
    "csrf",
    "csrf_token",
    "signature",
    "session",
    "cookie",
}
SENSITIVE_SUFFIXES = ("_secret", "_token", "_password", "_key", "_signature")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    try:
        return _hasher.check_needs_rehash(password_hash)
    except InvalidHashError:
        return True


def generate_token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


def generate_password(length: int = 20) -> str:
    alphabet = string.ascii_letters + string.digits + "!@#$%^&*"
    return "".join(secrets.choice(alphabet) for _ in range(length))


def sha256_hex(value: str | bytes) -> str:
    data = value.encode() if isinstance(value, str) else value
    return hashlib.sha256(data).hexdigest()


def hash_session_token(token: str, secret: str) -> str:
    return hmac.new(secret.encode(), token.encode(), hashlib.sha256).hexdigest()


def canonical_json(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


def payload_hash(payload: Any) -> str:
    return sha256_hex(canonical_json(payload))


def safe_compare(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode(), b.encode())


def sign_ingest(secret: str, timestamp: str, body: bytes) -> str:
    message = timestamp.encode() + b"\n" + body
    return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


def verify_ingest_signature(
    *,
    secret: str,
    timestamp: str,
    body: bytes,
    signature: str,
    now: datetime | None = None,
    skew_seconds: int = 300,
) -> tuple[bool, str]:
    """Return (ok, reason). Reason is safe to log."""
    try:
        ts = int(timestamp)
    except (TypeError, ValueError):
        return False, "invalid_timestamp"
    now = now or datetime.now(UTC)
    if abs(now.timestamp() - ts) > skew_seconds:
        return False, "timestamp_out_of_window"
    expected = sign_ingest(secret, timestamp, body)
    provided = signature.removeprefix("sha256=")
    if not safe_compare(expected, provided):
        return False, "signature_mismatch"
    return True, "ok"


def csrf_token() -> str:
    return secrets.token_urlsafe(32)


def mask_secret(value: str | None, keep: int = 4) -> str:
    if not value:
        return ""
    if len(value) <= keep * 2:
        return "*" * len(value)
    return f"{value[:keep]}...{value[-keep:]}"


def mask_email(email: str | None) -> str:
    if not email or "@" not in email:
        return ""
    local, domain = email.split("@", 1)
    return f"{local[:1]}***@{domain}"


def _is_sensitive_key(key: str) -> bool:
    lowered = key.lower()
    return lowered in SENSITIVE_KEYS or lowered.endswith(SENSITIVE_SUFFIXES)


def scrub(data: Any, *, max_len: int = 500) -> Any:
    """Recursively remove secrets and truncate untrusted strings for logs/events."""
    if isinstance(data, dict):
        return {
            k: ("***" if _is_sensitive_key(str(k)) else scrub(v, max_len=max_len))
            for k, v in data.items()
        }
    if isinstance(data, (list, tuple)):
        return [scrub(v, max_len=max_len) for v in data[:50]]
    if isinstance(data, str):
        return data[:max_len]
    if isinstance(data, (int, float, bool)) or data is None:
        return data
    return str(data)[:max_len]


def safe_headers(headers: dict[str, str]) -> dict[str, str]:
    return {
        k: ("***" if _is_sensitive_key(k) else v[:200])
        for k, v in headers.items()
        if k.lower() in {"content-type", "user-agent", "x-request-id", "retry-after"}
    }


def utc_iso(value: datetime | None = None) -> str:
    return (value or datetime.now(UTC)).isoformat().replace("+00:00", "Z")


def iso_in(seconds: int, *, now: datetime | None = None) -> str:
    return utc_iso((now or datetime.now(UTC)) + timedelta(seconds=seconds))
