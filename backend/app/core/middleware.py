"""Request context, security headers and metrics middleware."""

from __future__ import annotations

import time
import uuid

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from app.core.logging import get_logger, request_id_var, trace_id_var
from app.core.metrics import HTTP_LATENCY, HTTP_REQUESTS

log = get_logger("leadguard.http")


def _route_template(request: Request) -> str:
    route = request.scope.get("route")
    path = getattr(route, "path", None)
    if path:
        return str(path)
    # Avoid high cardinality: collapse IDs.
    parts = [p for p in request.url.path.split("/") if p]
    return "/" + "/".join("<id>" if _looks_like_id(p) else p for p in parts[:6])


def _looks_like_id(value: str) -> bool:
    return value.isdigit() or (len(value) == 36 and value.count("-") == 4)


class RequestContextMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):  # type: ignore[no-untyped-def]
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex
        trace_id = request.headers.get("x-trace-id")
        request_id_var.set(request_id[:64])
        trace_id_var.set(trace_id[:64] if trace_id else None)
        request.state.request_id = request_id
        started = time.perf_counter()
        status = 500
        response: Response | None = None
        try:
            response = await call_next(request)
            status = response.status_code
            return response
        finally:
            duration = time.perf_counter() - started
            route = _route_template(request)
            method = request.method
            try:
                HTTP_REQUESTS.labels(method=method, route=route, status=str(status)).inc()
                HTTP_LATENCY.labels(method=method, route=route).observe(duration)
            except Exception:  # pragma: no cover - metrics must never break requests
                pass
            if response is not None:
                response.headers["X-Request-ID"] = request_id
            if duration > 2.0:
                log.warning(
                    "slow request",
                    extra={"path": request.url.path, "method": method, "duration_ms": int(duration * 1000)},
                )


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):  # type: ignore[no-untyped-def]
        response: Response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
            "font-src 'self'; connect-src 'self'; frame-ancestors 'none'; "
            "base-uri 'self'; form-action 'self'",
        )
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        response.headers.setdefault("Cross-Origin-Resource-Policy", "same-origin")
        response.headers.setdefault("Cross-Origin-Embedder-Policy", "require-corp")
        # Authenticated HTML must not be stored by shared caches or the browser
        # back/forward cache. Static assets keep their own cache policy.
        if response.headers.get("content-type", "").startswith("text/html"):
            response.headers.setdefault("Cache-Control", "no-store")
        if request.url.scheme == "https":
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
            )
        return response
