"""LeadGuard FastAPI application factory and operational endpoints."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from app.api.routers import auth_router, leads_router, ops_api
from app.api.routers.ingestion import router as ingestion_router
from app.core.config import get_settings
from app.core.db_metrics import ensure_registered as ensure_db_metrics
from app.core.errors import AppError
from app.core.logging import configure_logging, get_logger
from app.core.middleware import RequestContextMiddleware, SecurityHeadersMiddleware
from app.db.db import ping
from app.web.deps import WebLoginRequired
from app.web.rendering import STATIC_DIR, render_error_response
from app.web.router import router as web_router

log = get_logger("leadguard.app")


def _error_payload(request: Request, *, code: str, message: str, details: Any = None) -> dict:
    payload: dict[str, Any] = {
        "error": {"code": code, "message": message},
        "request_id": getattr(request.state, "request_id", None),
    }
    if details is not None:
        payload["error"]["details"] = details
    return payload


def create_app() -> FastAPI:
    settings = get_settings()
    settings.validate_runtime()
    configure_logging("INFO" if not settings.is_production else "WARNING")
    ensure_db_metrics()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        log.info(
            "application starting",
            extra={
                "env": settings.app_env,
                "version": settings.app_version,
                "queue_backend": settings.queue_backend,
                "storage_backend": settings.storage_backend,
            },
        )
        yield
        log.info("application stopping")

    app = FastAPI(
        title="LeadGuard",
        version=settings.app_version,
        description="Надёжность передачи заявок из источников в CRM",
        docs_url="/docs" if settings.app_enable_docs else None,
        redoc_url="/redoc" if settings.app_enable_docs else None,
        openapi_url="/openapi.json" if settings.app_enable_docs else None,
        lifespan=lifespan,
    )
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(RequestContextMiddleware)

    @app.exception_handler(AppError)
    async def app_error_handler(request: Request, exc: AppError):
        if request.url.path.startswith("/app"):
            if exc.http_status >= 500:
                log.error(
                    "application error",
                    extra={"code": exc.code, "path": request.url.path},
                    exc_info=exc,
                )
            return render_error_response(request, exc)
        if exc.http_status >= 500:
            log.error(
                "application error",
                extra={"code": exc.code, "path": request.url.path},
                exc_info=exc,
            )
        return JSONResponse(
            status_code=exc.http_status,
            content=_error_payload(request, code=exc.code, message=exc.message, details=exc.details),
        )

    @app.exception_handler(WebLoginRequired)
    async def web_login_required_handler(request: Request, exc: WebLoginRequired) -> RedirectResponse:
        return RedirectResponse("/app/login", status_code=303)

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(request: Request, exc: RequestValidationError):
        fields = [
            {"loc": list(error.get("loc", [])), "msg": error.get("msg", "invalid value")}
            for error in exc.errors()[:20]
        ]
        if request.url.path.startswith("/app"):
            class _FormError(AppError):
                http_status = 422
                code = "validation_failed"

            return render_error_response(
                request,
                _FormError("Некорректные данные формы. Проверьте обязательные поля."),
            )
        return JSONResponse(
            status_code=422,
            content=_error_payload(
                request,
                code="validation_failed",
                message="Некорректные входные данные",
                details={"fields": fields},
            ),
        )

    @app.exception_handler(Exception)
    async def unexpected_error_handler(request: Request, exc: Exception):
        log.error("unhandled error", extra={"path": request.url.path}, exc_info=exc)
        if request.url.path.startswith("/app"):
            class _InternalError(AppError):
                http_status = 500
                code = "internal_error"

            return render_error_response(
                request,
                _InternalError("Внутренняя ошибка; обратитесь к администратору"),
            )
        return JSONResponse(
            status_code=500,
            content=_error_payload(
                request,
                code="internal_error",
                message="Внутренняя ошибка; обратитесь к администратору",
            ),
        )

    @app.get("/health/live", tags=["health"], include_in_schema=False)
    def health_live() -> dict:
        return {"ok": True, "status": "live"}

    @app.get("/health/ready", tags=["health"], include_in_schema=False)
    def health_ready() -> JSONResponse:
        database = ping()
        payload = {
            "ok": bool(database.get("ok")),
            "status": "ready" if database.get("ok") else "not_ready",
            "database": database,
            "version": settings.app_version,
            "env": settings.app_env,
        }
        return JSONResponse(status_code=200 if payload["ok"] else 503, content=payload)

    @app.get("/metrics", include_in_schema=False)
    def metrics(request: Request) -> PlainTextResponse:
        expected = settings.metrics_token
        supplied = request.headers.get("x-metrics-token") or request.query_params.get("token")
        authorization = request.headers.get("authorization", "")
        if authorization.lower().startswith("bearer "):
            supplied = authorization[7:].strip()
        # Metrics are always available inside the trusted loopback in development.
        loopback = request.client is not None and request.client.host in {"127.0.0.1", "::1"}
        if settings.is_production and supplied != expected:
            return PlainTextResponse("forbidden\n", status_code=403)
        if not settings.is_production and supplied != expected and not loopback:
            return PlainTextResponse("forbidden\n", status_code=403)
        return PlainTextResponse(generate_latest().decode("utf-8"), media_type=CONTENT_TYPE_LATEST)

    @app.get("/", include_in_schema=False)
    def root() -> RedirectResponse:
        return RedirectResponse("/app", status_code=307)

    app.include_router(auth_router)
    app.include_router(leads_router)
    app.include_router(ingestion_router)
    app.include_router(ops_api)
    app.include_router(web_router)
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    return app


app = create_app()
