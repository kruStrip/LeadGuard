"""Build a CRM adapter for an integration without accepting user-supplied URLs."""

from __future__ import annotations

from ipaddress import ip_address
from typing import Any
from urllib.parse import urlparse

from app.adapters.crm.amocrm import AmoCRMAdapter
from app.adapters.crm.base import CRMAdapter
from app.adapters.crm.emulator import EmulatorCRMAdapter
from app.adapters.secrets import get_secret_store
from app.core.config import get_settings
from app.core.errors import ConfigurationError, ValidationFailed
from app.db.models import Integration

_BLOCKED_HOSTS = {"169.254.169.254", "metadata.google.internal"}
_AMOCRM_SUFFIX = ".amocrm.ru"


def _validate_base_url(url: str) -> str:
    settings = get_settings()
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValidationFailed("CRM base URL must be an absolute http(s) URL")
    if settings.is_production:
        if parsed.scheme != "https":
            raise ConfigurationError("production CRM endpoints must use HTTPS", code="crm_insecure_url")
        if parsed.hostname in _BLOCKED_HOSTS:
            raise ConfigurationError("blocked CRM host", code="crm_blocked_host")
    try:
        address = ip_address(parsed.hostname)
        if address.is_link_local or address.is_multicast:
            raise ConfigurationError("blocked CRM address", code="crm_blocked_host")
    except ValueError:
        pass
    return url.rstrip("/")


def _validate_amocrm_base_url(url: str) -> str:
    """amoCRM endpoints are always HTTPS on an ``*.amocrm.ru`` host."""
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or not host:
        raise ConfigurationError("amoCRM base URL must be an https URL", code="crm_insecure_url")
    if not (host == "amocrm.ru" or host.endswith(_AMOCRM_SUFFIX)):
        raise ConfigurationError("amoCRM base URL must be an *.amocrm.ru host", code="crm_blocked_host")
    if parsed.path not in {"", "/"} or parsed.query or parsed.params:
        raise ConfigurationError("amoCRM base URL must not contain a path or query", code="crm_invalid_url")
    return f"https://{host}"


def _positive_int(value: Any) -> int | None:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def build_adapter(integration: Integration) -> CRMAdapter:
    settings = get_settings()
    if integration.crm_type == "amocrm":
        config = integration.config or {}
        token = ""
        if integration.secret_ref:
            token = get_secret_store().resolve(integration.secret_ref)
        elif settings.crm_amocrm_access_token:
            token = settings.crm_amocrm_access_token
        if not token:
            raise ConfigurationError(
                "amoCRM access token is not configured", code="crm_credentials_missing"
            )
        base_url = str(config.get("base_url") or settings.crm_amocrm_base_url)
        return AmoCRMAdapter(
            base_url=_validate_amocrm_base_url(base_url),
            access_token=token,
            mapping=integration.mapping or {},
            timeout=settings.delivery_http_timeout_seconds,
            pipeline_id=_positive_int(config.get("pipeline_id") or settings.crm_amocrm_pipeline_id),
            status_id=_positive_int(config.get("status_id") or settings.crm_amocrm_status_id),
        )
    if integration.crm_type != "emulator":
        raise ValidationFailed("unsupported CRM type")
    if not settings.emulator_enabled:
        raise ConfigurationError("CRM emulator is disabled in this environment", code="emulator_disabled")
    base_url = str(integration.config.get("base_url") or settings.crm_emulator_url)
    return EmulatorCRMAdapter(
        base_url=_validate_base_url(base_url),
        mapping=integration.mapping or {},
        timeout=settings.delivery_http_timeout_seconds,
        control_token=settings.crm_emulator_control_token,
    )