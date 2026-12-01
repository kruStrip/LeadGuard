"""Centralized application errors safe for clients."""

from __future__ import annotations

from typing import Any


class AppError(Exception):
    http_status = 400
    code = "bad_request"

    def __init__(self, message: str = "Request failed", *, details: Any = None, code: str | None = None):
        super().__init__(message)
        self.message = message
        self.details = details
        if code:
            self.code = code


class ValidationFailed(AppError):
    http_status = 422
    code = "validation_failed"


class AuthenticationRequired(AppError):
    http_status = 401
    code = "authentication_required"


class Forbidden(AppError):
    http_status = 403
    code = "forbidden"


class NotFound(AppError):
    http_status = 404
    code = "not_found"


class Conflict(AppError):
    http_status = 409
    code = "conflict"


class PreconditionFailed(AppError):
    http_status = 412
    code = "precondition_failed"


class RateLimited(AppError):
    http_status = 429
    code = "rate_limited"


class ServiceUnavailable(AppError):
    http_status = 503
    code = "service_unavailable"


class ConfigurationError(AppError):
    http_status = 500
    code = "configuration_error"


def not_found(entity: str) -> NotFound:
    return NotFound(f"{entity} not found")
