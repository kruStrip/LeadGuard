"""PostgreSQL engine and session management.

The application never uses SQLite: tenant constraints, row locking and JSONB
behaviour are tested against real PostgreSQL as required by the project plan.
"""

from __future__ import annotations

from collections.abc import Generator, Iterator
from contextlib import contextmanager

import sqlalchemy as sa
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings

_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None


def create_app_engine(url: str | None = None, *, echo: bool | None = None) -> Engine:
    settings = get_settings()
    dsn = url or settings.database_url
    if not dsn.startswith("postgresql"):
        raise ValueError("LeadGuard requires a PostgreSQL DSN")
    return create_engine(
        dsn,
        pool_pre_ping=True,
        pool_size=settings.database_pool_size if url is None else 5,
        max_overflow=10,
        pool_recycle=1800,
        echo=settings.database_echo if echo is None else echo,
        future=True,
    )


def get_engine() -> Engine:
    global _engine, _session_factory
    if _engine is None:
        _engine = create_app_engine()
        _session_factory = sessionmaker(bind=_engine, expire_on_commit=False, autoflush=False)
    return _engine


def get_session_factory() -> sessionmaker[Session]:
    get_engine()
    assert _session_factory is not None
    return _session_factory


def get_db() -> Generator[Session, None, None]:
    factory = get_session_factory()
    db = factory()
    try:
        yield db
    finally:
        db.close()


@contextmanager
def session_scope() -> Iterator[Session]:
    factory = get_session_factory()
    db = factory()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def ping() -> dict[str, object]:
    """Readiness probe for PostgreSQL."""
    try:
        with get_engine().connect() as conn:
            conn.execute(sa.text("SELECT 1"))
            version = conn.scalar(sa.text("SHOW server_version"))
        return {"ok": True, "server_version": version}
    except Exception as exc:
        return {"ok": False, "error": type(exc).__name__}


def reset_engine() -> None:
    """Used by tests after overriding DATABASE_URL."""
    global _engine, _session_factory
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _session_factory = None
