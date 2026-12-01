"""Secret references. Values never live in the database or Git.

Resolution order:
- ``env:NAME`` -> environment variable
- ``lockbox:NAME`` -> environment variable injected from Lockbox at deploy time (planned integration)
- ``local:NAME`` -> local development secrets file (0600), never used in production
"""

from __future__ import annotations

import json
import os
import stat
import threading
from pathlib import Path

from app.core.config import get_settings
from app.core.errors import ConfigurationError
from app.core.security import generate_token

_lock = threading.Lock()


class SecretStore:
    def __init__(self, path: str | None = None) -> None:
        settings = get_settings()
        self.env = settings.app_env
        self.path = Path(path or os.environ.get("SECRET_STORE_PATH", "var/secrets.json"))
        if self.env == "production" and os.environ.get("ALLOW_LOCAL_SECRET_STORE") != "1":
            self.local_enabled = False
        else:
            self.local_enabled = True

    def _read_local(self) -> dict[str, str]:
        if not self.path.exists():
            return {}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _write_local(self, data: dict[str, str]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")
        os.chmod(tmp, stat.S_IRUSR | stat.S_IWUSR)
        tmp.replace(self.path)

    def create(self, secret: str | None = None, *, hint: str = "secret") -> str:
        if not self.local_enabled:
            raise ConfigurationError(
                "local secret creation is disabled in production; "
                "provision a Lockbox secret and use lockbox: refs",
                code="secret_store_readonly",
            )
        value = secret or generate_token(32)
        name = f"{hint}-{generate_token(8)}"
        with _lock:
            data = self._read_local()
            data[name] = value
            self._write_local(data)
        return f"local:{name}"

    def resolve(self, ref: str | None) -> str:
        if not ref:
            raise ConfigurationError("secret reference is missing", code="secret_missing")
        if ref.startswith("env:"):
            name = ref[4:]
            value = os.environ.get(name)
            if not value:
                raise ConfigurationError(f"environment secret {name} is not set", code="secret_unavailable")
            return value
        if ref.startswith("lockbox:"):
            name = "LOCKBOX_SECRET_" + ref[8:].upper().replace("-", "_")
            value = os.environ.get(name)
            if not value:
                raise ConfigurationError(
                    f"Lockbox secret {ref[8:]} was not materialized into the environment; "
                    "verify deployment secret injection",
                    code="secret_unavailable",
                )
            return value
        if ref.startswith("local:"):
            if not self.local_enabled:
                raise ConfigurationError("local secret store is disabled", code="secret_store_disabled")
            name = ref[6:]
            with _lock:
                data = self._read_local()
            if name not in data:
                raise ConfigurationError("local secret is missing", code="secret_unavailable")
            return data[name]
        raise ConfigurationError("unsupported secret reference scheme", code="secret_scheme")


_store: SecretStore | None = None


def get_secret_store() -> SecretStore:
    global _store
    if _store is None:
        _store = SecretStore()
    return _store


def reset_secret_store() -> None:
    global _store
    _store = None
