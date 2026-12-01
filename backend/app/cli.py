"""LeadGuard command line entry point.

Examples::

    python -m app.cli migrate
    python -m app.cli seed --force
    python -m app.cli worker all
    python -m app.cli serve --port 8080
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import uuid
from pathlib import Path

from app.core.config import get_settings


def command_migrate(_args: argparse.Namespace) -> int:
    from alembic import command
    from alembic.config import Config

    root = Path(__file__).resolve().parents[2]
    cfg = Config(str(root / "alembic.ini"))
    cfg.set_main_option("script_location", str(root / "migrations"))
    if os.environ.get("ALEMBIC_DATABASE_URL"):
        cfg.set_main_option("sqlalchemy.url", os.environ["ALEMBIC_DATABASE_URL"])
    command.upgrade(cfg, "head")
    print("migrations applied")
    return 0


def command_seed(args: argparse.Namespace) -> int:
    from app.seed import seed

    summary = seed(force=args.force, leads_per_company=args.leads)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


def command_worker(args: argparse.Namespace) -> int:
    from app.workers.runner import run, run_all

    if args.name == "all":
        run_all(once=args.once)
    else:
        run(args.name, once=args.once)
    return 0


def command_serve(args: argparse.Namespace) -> int:
    import uvicorn

    uvicorn.run(
        "app.main:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
        proxy_headers=True,
        forwarded_allow_ips="127.0.0.1",
    )
    return 0


def command_source_secret(args: argparse.Namespace) -> int:
    """Print a resolved source secret for the local source simulator.

    This command is intentionally development-only and refuses to run in
    production; it exists so an operator does not copy secrets into files.
    """
    settings = get_settings()
    if settings.is_production:
        print("refusing to reveal source secrets in production", file=sys.stderr)
        return 2
    import sqlalchemy as sa

    from app.adapters.secrets import get_secret_store
    from app.db.db import session_scope
    from app.db.models import Source

    source_id = uuid.UUID(args.source_id)
    with session_scope() as db:
        source = db.scalar(sa.select(Source).where(Source.id == source_id))
        if source is None:
            print("source not found", file=sys.stderr)
            return 1
        print(get_secret_store().resolve(source.secret_ref))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="leadguard", description="LeadGuard operations")
    sub = parser.add_subparsers(dest="command", required=True)

    migrate = sub.add_parser("migrate", help="apply Alembic migrations")
    migrate.set_defaults(func=command_migrate)

    seed = sub.add_parser("seed", help="create synthetic demo data")
    seed.add_argument("--force", action="store_true", help="delete and rebuild seed companies")
    seed.add_argument("--leads", type=int, default=200, help="leads per source (5 sources by default)")
    seed.set_defaults(func=command_seed)

    worker = sub.add_parser("worker", help="run background workers")
    worker.add_argument("name", choices=["publisher", "delivery", "checks", "reconcile", "all"])
    worker.add_argument("--once", action="store_true", help="run a single iteration (tests/ops)")
    worker.set_defaults(func=command_worker)

    serve = sub.add_parser("serve", help="run the web application")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8080)
    serve.add_argument("--reload", action="store_true")
    serve.set_defaults(func=command_serve)

    secret = sub.add_parser("source-secret", help="print a source secret (development only)")
    secret.add_argument("source_id")
    secret.set_defaults(func=command_source_secret)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    settings = get_settings()
    settings.validate_runtime()
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
