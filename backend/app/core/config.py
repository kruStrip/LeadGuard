"""Application configuration with environment validation."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

EnvName = Literal["development", "testing", "education", "production"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: EnvName = "development"
    app_name: str = "LeadGuard"
    app_version: str = "0.1.0"
    app_secret_key: str = "dev-only-change-me-0123456789abcdef0123456789abcdef"
    app_base_url: str = "http://127.0.0.1:8080"
    app_timezone: str = "Europe/Moscow"
    app_enable_docs: bool = True
    app_cookie_secure: bool = False
    session_ttl_minutes: int = 720
    login_max_attempts: int = 5
    login_window_minutes: int = 15
    trusted_proxy_ips: str = "127.0.0.1"

    database_url: str = "postgresql+psycopg://leadguard:leadguard@127.0.0.1:55432/leadguard"
    database_pool_size: int = 5
    database_echo: bool = False

    queue_backend: str = "postgres"
    queue_visibility_seconds: int = 120
    worker_lease_seconds: int = 90
    worker_poll_seconds: float = 1.0
    worker_batch: int = 10

    delivery_http_timeout_seconds: float = 5.0
    crm_verify_visibility_seconds: int = 5
    retry_base_seconds: int = 60
    retry_max_attempts: int = 5
    retry_schedule_seconds: str = "60,300,900,3600"
    ingest_clock_skew_seconds: int = 300
    ingest_max_body_bytes: int = 65536
    ingest_rate_limit_per_minute: int = 600

    crm_emulator_url: str = "http://127.0.0.1:8100"
    crm_emulator_control_token: str = "emulator-control-dev-token"
    crm_emulator_enabled: bool = True
    crm_amocrm_base_url: str = "https://meowk.amocrm.ru"
    crm_amocrm_access_token: str = ""
    crm_amocrm_pipeline_id: int = 0
    crm_amocrm_status_id: int = 0
    crm_amocrm_client_id: str = ""
    crm_amocrm_client_secret: str = ""
    crm_amocrm_redirect_uri: str = ""

    storage_backend: Literal["local", "s3"] = "local"
    storage_local_path: str = "var/storage"
    storage_max_bytes: int = 10 * 1024 * 1024
    s3_endpoint_url: str = ""
    s3_bucket: str = ""
    s3_region: str = "ru-central1"
    s3_access_key_id: str = ""
    s3_secret_access_key: str = ""

    metrics_token: str = "dev-metrics-token"
    check_freshness_seconds: int = 600
    reconciliation_interval_seconds: int = 300
    worker_heartbeat_seconds: int = 30
    notifications_enabled: bool = True

    ai_backend: Literal["deterministic", "openai_compatible", "gigachat"] = "deterministic"
    ai_base_url: str = ""
    ai_api_key: str = ""
    ai_model: str = ""
    ai_timeout_seconds: int = 30
    ai_max_tool_calls: int = 8

    # GigaChat (Sber). The authorization key is a base64 client id/secret pair;
    # it is read from the environment or a root-owned runtime file, never Git.
    gigachat_oauth_url: str = "https://ngw.devices.sberbank.ru:9443/api/v2/oauth"
    gigachat_base_url: str = "https://api.giga.chat/v1"
    gigachat_auth_key: str = ""
    gigachat_scope: str = "GIGACHAT_API_PERS"
    gigachat_ca_bundle: str = ""
    gigachat_model: str = "GigaChat-2"

    demo_lab_enabled: bool = True
    source_simulator_url: str = "http://127.0.0.1:8200"

    @field_validator("retry_schedule_seconds")
    @classmethod
    def _validate_schedule(cls, value: str) -> str:
        try:
            parts = [int(x) for x in value.split(",") if x.strip()]
        except ValueError as exc:
            raise ValueError("retry schedule must be comma-separated integers") from exc
        if not parts or any(p <= 0 for p in parts):
            raise ValueError("retry schedule must contain positive integers")
        return ",".join(str(p) for p in parts)

    @property
    def retry_schedule(self) -> list[int]:
        return [int(x) for x in self.retry_schedule_seconds.split(",")]

    @property
    def trusted_proxies(self) -> set[str]:
        return {x.strip() for x in self.trusted_proxy_ips.split(",") if x.strip()}

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def is_testing(self) -> bool:
        return self.app_env == "testing"

    @property
    def demo_enabled(self) -> bool:
        return self.demo_lab_enabled and self.app_env in {"development", "testing", "education"}

    @property
    def emulator_enabled(self) -> bool:
        return self.crm_emulator_enabled and self.app_env in {"development", "testing", "education"}

    def validate_runtime(self) -> None:
        """Fail fast on unsafe or incomplete configuration."""
        if self.database_url.startswith("sqlite"):
            raise ValueError("SQLite is not supported: LeadGuard requires PostgreSQL")
        if not self.database_url.startswith("postgresql"):
            raise ValueError("DATABASE_URL must be a PostgreSQL DSN")
        if self.is_production:
            problems: list[str] = []
            if len(self.app_secret_key) < 32 or "dev-only" in self.app_secret_key:
                problems.append("APP_SECRET_KEY must be a strong non-default secret")
            if not self.app_cookie_secure:
                problems.append("APP_COOKIE_SECURE must be true in production")
            if self.app_enable_docs:
                problems.append("APP_ENABLE_DOCS must be false in production")
            if self.demo_lab_enabled:
                problems.append("DEMO_LAB_ENABLED must be false in production")
            if self.crm_emulator_enabled:
                problems.append("CRM_EMULATOR_ENABLED must be false in production")
            if self.metrics_token in {"", "dev-metrics-token"}:
                problems.append("METRICS_TOKEN must not be the development default")
            if self.storage_backend != "s3":
                problems.append("STORAGE_BACKEND must be s3 in production")
            if not (self.s3_endpoint_url and self.s3_bucket):
                problems.append("S3_ENDPOINT_URL and S3_BUCKET are required in production")
            if not (self.s3_access_key_id and self.s3_secret_access_key):
                problems.append(
                    "S3 credentials are missing: check that leadguard-secrets.service ran"
                )
            if problems:
                raise ValueError("unsafe production configuration: " + "; ".join(problems))
        if self.ai_backend == "openai_compatible" and not (
            self.ai_base_url and self.ai_api_key and self.ai_model
        ):
            raise ValueError("AI_BASE_URL, AI_API_KEY and AI_MODEL are required for openai_compatible AI")
        if self.ai_backend == "gigachat" and not self.gigachat_auth_key:
            raise ValueError("GIGACHAT_AUTH_KEY is required for the GigaChat backend")
        safe_environments = {"development", "testing", "education"}
        assert self.app_env in safe_environments or self.is_production


@lru_cache
def get_settings() -> Settings:
    return Settings()


def reset_settings_cache() -> None:
    get_settings.cache_clear()


SettingsDep = Settings


def field_defaults() -> dict[str, object]:
    """Introspection helper used by diagnostics and tests."""
    return {name: f.default for name, f in Settings.model_fields.items()}
