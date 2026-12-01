#!/usr/bin/env python
"""Copy documents from the legacy local directory into S3-compatible storage.

Safe to re-run: existing objects are detected with ``exists`` and skipped.  Each
upload is read back and re-hashed; a mismatch aborts without touching the row.

Usage (on the VM, as leadguard):
    .venv/bin/python scripts/migrate_documents_to_s3.py
"""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

import sqlalchemy as sa

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))

from app.adapters.storage import LocalStorage, StorageError, get_storage  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.db.db import get_session_factory  # noqa: E402
from app.db.models import Document  # noqa: E402


def main() -> int:
    settings = get_settings()
    if settings.storage_backend != "s3":
        print("skip: STORAGE_BACKEND is not s3")
        return 1
    local = LocalStorage(settings.storage_local_path)
    remote = get_storage()
    copied = skipped = missing = failed = 0
    with get_session_factory()() as db:
        for doc in db.scalars(sa.select(Document)).all():
            if remote.exists(doc.object_key, doc.version_id):
                skipped += 1
                continue
            try:
                data = local.get(doc.object_key, doc.version_id)
            except StorageError:
                missing += 1
                continue
            if hashlib.sha256(data).hexdigest() != doc.sha256:
                print(f"abort: local object for {doc.id} does not match its recorded sha256")
                return 1
            remote.put(doc.object_key, doc.version_id, data, doc.content_type)
            if hashlib.sha256(remote.get(doc.object_key, doc.version_id)).hexdigest() != doc.sha256:
                print(f"abort: S3 object for {doc.id} failed verification")
                failed += 1
                return 1
            copied += 1
    print(f"migrated={copied} already_present={skipped} missing_local={missing} failed={failed}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())