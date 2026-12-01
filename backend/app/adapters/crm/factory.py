"""Build a CRM adapter for an integration without accepting user-supplied URLs."""

from __future__ import annotations

from ipaddress import ip_address
from urllib.parse import urlparse

from app.adapters.crm.amocrm import AmoCRMAdapter
from app.adapters.crm.base import CRMAdapter
from app.adapters.crm.emulator import EmulatorCRMAdapter
from app.core.config import get_settings
from app.core.errors import ConfigurationError, ValidationFailed
from app.db.models import Integration

_BLOCKED_HOSTS = {"169.254.169.254", "metadata.google.internal"}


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


def build_adapter(integration: Integration) -> CRMAdapter:
    settings = get_settings()
    if integration.crm_type == "amocrm":
        return AmoCRMAdapter()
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
