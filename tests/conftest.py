"""Shared PostgreSQL fixtures for LeadGuard tests.

The suite runs against a dedicated PostgreSQL database; SQLite is never used.
Environment is configured before any application module is imported so that
settings, the engine and the secret store all point at test-only resources.
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

TEST_DSN = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+psycopg://leadguard:leadguard@127.0.0.1:55432/leadguard_test",
)
TMP = Path(tempfile.mkdtemp(prefix="leadguard-tests-"))
TEST_PASSWORD = "Test-pass-2026!"

os.environ.update(
    {
        "APP_ENV": "testing",
        "APP_SECRET_KEY": "test-only-secret-key-0123456789abcdef0123456789abcdef",
        "APP_COOKIE_SECURE": "false",
        "DATABASE_URL": TEST_DSN,
        "DATABASE_POOL_SIZE": "5",
        "SECRET_STORE_PATH": str(TMP / "secrets.json"),
        "STORAGE_BACKEND": "local",
        "STORAGE_LOCAL_PATH": str(TMP / "storage"),
        "CRM_EMULATOR_ENABLED": "true",
        "CRM_EMULATOR_TIMEOUT_SECONDS": "0.15",
        "DEMO_LAB_ENABLED": "true",
        "METRICS_TOKEN": "test-metrics-token",
        "NOTIFICATIONS_ENABLED": "true",
        "LG_TEST_SOURCE_SECRET": "test-source-secret",
        "SOURCE_SIMULATOR_URL": "http://127.0.0.1:8200",
    }
)


@pytest.fixture(scope="session", autouse=True)
def migrated_database() -> None:
    """Apply the real Alembic migrations to the test database once."""
    subprocess.run(
        [sys.executable, "-m", "alembic", "-c", str(ROOT / "alembic.ini"), "upgrade", "head"],
        cwd=ROOT,
        env={**os.environ, "ALEMBIC_DATABASE_URL": TEST_DSN},
        check=True,
        capture_output=True,
    )


@pytest.fixture(autouse=True)
def clean_database(migrated_database: None) -> None:
    """Truncate every business table between tests for strict isolation."""
    import sqlalchemy as sa

    from app.db.db import get_engine
    from app.db.models import Base

    tables = ", ".join(f'"{name}"' for name in Base.metadata.tables)
    with get_engine().begin() as conn:
        conn.execute(sa.text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))


@pytest.fixture()
def db():
    from app.db.db import get_session_factory

    session = get_session_factory()()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


@pytest.fixture()
def seeded(db, emulator: EmulatorHandle) -> SimpleNamespace:
    """Two tenants, five roles, users, one source and one integration."""
    from app.core.security import hash_password
    from app.db.models import Company, Integration, Membership, Role, Source, User
    from app.modules.identity.permissions import ROLE_LABELS

    roles = {}
    for code, label in ROLE_LABELS.items():
        role = Role(code=code, name=label)
        db.add(role)
        roles[code] = role
    db.flush()

    company_a = Company(name="ООО «Тест-Альфа»", company_alias="test-alpha", cpl_rub=1500)
    company_b = Company(name="ООО «Тест-Бета»", company_alias="test-beta", cpl_rub=900)
    db.add_all([company_a, company_b])
    db.flush()

    password_hash = hash_password(TEST_PASSWORD)
    users = {}

    def add_user(login: str, role: str, company, *, admin: bool = False):
        user = User(
            login=login,
            full_name=f"Тестовый {login}",
            password_hash=password_hash,
            platform_admin=admin,
        )
        db.add(user)
        db.flush()
        if company is not None:
            db.add(Membership(company_id=company.id, user_id=user.id, role_id=roles[role].id))
        users[login] = user
        return user

    add_user("owner", "owner", company_a)
    add_user("support", "support", company_a)
    add_user("analyst", "analyst", company_a)
    add_user("security", "security", company_a)
    add_user("engineer", "engineer", company_a)
    add_user("outsider", "owner", company_b)
    add_user("platform", "owner", None, admin=True)

    source = Source(
        company_id=company_a.id,
        name="Тестовая веб-форма",
        type="web_form",
        status="ACTIVE",
        config={},
        secret_ref="env:LG_TEST_SOURCE_SECRET",
    )
    db.add(source)
    db.flush()

    integration = Integration(
        company_id=company_a.id,
        source_id=source.id,
        name="Тестовый эмулятор",
        crm_type="emulator",
        status="ACTIVE",
        mapping={"name": "name", "phone": "phone", "email": "email", "comment": "comment"},
        config={"base_url": emulator.url},
    )
    db.add(integration)
    db.flush()
    db.commit()

    return SimpleNamespace(
        company_a=company_a,
        company_b=company_b,
        roles=roles,
        users=users,
        source=source,
        integration=integration,
        password=TEST_PASSWORD,
    )


@pytest.fixture()
def client(seeded):
    from fastapi.testclient import TestClient

    from app.main import create_app

    with TestClient(create_app()) as test_client:
        yield test_client


@pytest.fixture()
def login(client):
    def _login(login_name: str = "owner", password: str = TEST_PASSWORD) -> dict:
        response = client.post(
            "/api/v1/auth/login", json={"login": login_name, "password": password}
        )
        assert response.status_code == 200, response.text
        return response.json()["user"]

    return _login


@dataclass
class EmulatorHandle:
    url: str
    module: object

    def reset(self) -> None:
        state = self.module.state
        state.leads.clear()
        state.by_external.clear()
        state.faults.clear()
        state.counters.clear()

    def fault(self, mode: str, *, external_id: str = "*") -> None:
        self.module.state.faults[external_id] = mode

    def lead_count(self) -> int:
        return len(self.module.state.leads)


@pytest.fixture(scope="session")
def emulator() -> EmulatorHandle:
    import httpx
    import simulators.crm_emulator as emulator_module
    import uvicorn

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    config = uvicorn.Config(
        emulator_module.app,
        host="127.0.0.1",
        port=port,
        log_level="error",
        access_log=False,
    )
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{port}"
    deadline = time.time() + 10
    while time.time() < deadline:
        try:
            if httpx.get(f"{url}/health", timeout=0.5).status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.05)
    else:  # pragma: no cover - environment failure
        server.should_exit = True
        raise RuntimeError("CRM emulator did not start")

    handle = EmulatorHandle(url=url, module=emulator_module)
    handle.reset()
    try:
        yield handle
    finally:
        server.should_exit = True
        thread.join(timeout=5)
