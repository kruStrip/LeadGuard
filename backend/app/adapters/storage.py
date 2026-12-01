"""Object storage contract for documents.

Only opaque object keys are handled here; tenant authorization stays in the
service layer.  A local adapter is used for development and tests, an
S3-compatible adapter for Yandex Object Storage in production.
"""

from __future__ import annotations

import hashlib
import os
import uuid
from pathlib import Path
from typing import Protocol

from app.core.config import get_settings


class StorageError(RuntimeError):
    pass


class Storage(Protocol):
    def put(self, object_key: str, version_id: str, data: bytes, content_type: str) -> str: ...

    def get(self, object_key: str, version_id: str) -> bytes: ...

    def exists(self, object_key: str, version_id: str) -> bool: ...

    def delete(self, object_key: str, version_id: str) -> None: ...

    def healthcheck(self) -> bool: ...


def _safe_segment(value: str, label: str) -> str:
    """Reject traversal and control characters in object keys."""
    if not value or value in {".", ".."} or "/" in value or "\\" in value or "\x00" in value:
        raise StorageError(f"invalid {label}")
    return value


class LocalStorage:
    """Filesystem adapter with the same flat layout as an object store."""

    def __init__(self, root: str | Path | None = None) -> None:
        self.root = Path(root or get_settings().storage_local_path)
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, object_key: str, version_id: str) -> Path:
        parts = [p for p in object_key.split("/") if p]
        if not parts or any(p in {".", ".."} for p in parts):
            raise StorageError("invalid object key")
        version = _safe_segment(version_id, "version id")
        base = self.root.resolve()
        path = base.joinpath(*parts, f"{version}.bin").resolve()
        if base not in path.parents:
            raise StorageError("path escapes storage root")
        return path

    def put(self, object_key: str, version_id: str, data: bytes, content_type: str) -> str:
        path = self._path(object_key, version_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(f".{uuid.uuid4().hex}.tmp")
        tmp.write_bytes(data)
        os.replace(tmp, path)
        (path.parent / f"{path.stem}.meta").write_text(
            f"{content_type}\n{hashlib.sha256(data).hexdigest()}\n", encoding="utf-8"
        )
        return f"local://{object_key}/{version_id}"

    def get(self, object_key: str, version_id: str) -> bytes:
        path = self._path(object_key, version_id)
        if not path.exists():
            raise StorageError("object not found")
        return path.read_bytes()

    def exists(self, object_key: str, version_id: str) -> bool:
        try:
            return self._path(object_key, version_id).exists()
        except StorageError:
            return False

    def delete(self, object_key: str, version_id: str) -> None:
        path = self._path(object_key, version_id)
        path.unlink(missing_ok=True)
        (path.parent / f"{path.stem}.meta").unlink(missing_ok=True)

    def healthcheck(self) -> bool:
        try:
            probe = self.root / ".probe"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
            return True
        except OSError:
            return False


class S3Storage:
    """S3-compatible adapter (Yandex Object Storage).

    Requires ``boto3`` and verified bucket/IAM configuration; when those are not
    available the adapter fails closed instead of silently falling back.
    """

    def __init__(self) -> None:
        try:
            import boto3  # type: ignore[import-not-found]
        except ImportError as exc:  # pragma: no cover - dependency is optional
            raise StorageError(
                "S3 storage requires boto3; install the 's3' extra and verify Yandex Cloud access"
            ) from exc
        settings = get_settings()
        if not (settings.s3_endpoint_url and settings.s3_access_key_id and settings.s3_secret_access_key):
            raise StorageError("S3 storage is not configured")
        self.bucket = settings.s3_bucket
        self.client = boto3.client(
            "s3",
            endpoint_url=settings.s3_endpoint_url,
            region_name=settings.s3_region,
            aws_access_key_id=settings.s3_access_key_id,
            aws_secret_access_key=settings.s3_secret_access_key,
        )

    def _key(self, object_key: str, version_id: str) -> str:
        return f"{object_key}/{version_id}"

    def put(self, object_key: str, version_id: str, data: bytes, content_type: str) -> str:
        self.client.put_object(
            Bucket=self.bucket,
            Key=self._key(object_key, version_id),
            Body=data,
            ContentType=content_type,
        )
        return f"s3://{self.bucket}/{object_key}/{version_id}"

    def get(self, object_key: str, version_id: str) -> bytes:
        response = self.client.get_object(Bucket=self.bucket, Key=self._key(object_key, version_id))
        return response["Body"].read()

    def exists(self, object_key: str, version_id: str) -> bool:
        try:
            self.client.head_object(Bucket=self.bucket, Key=self._key(object_key, version_id))
            return True
        except Exception:
            return False

    def delete(self, object_key: str, version_id: str) -> None:
        self.client.delete_object(Bucket=self.bucket, Key=self._key(object_key, version_id))

    def healthcheck(self) -> bool:
        try:
            self.client.head_bucket(Bucket=self.bucket)
            return True
        except Exception:
            return False


_storage: Storage | None = None


def get_storage() -> Storage:
    global _storage
    if _storage is None:
        settings = get_settings()
        if settings.storage_backend == "s3":
            _storage = S3Storage()
        else:
            _storage = LocalStorage(settings.storage_local_path)
    return _storage


def set_storage(storage: Storage | None) -> None:
    """Test hook to isolate storage per test database."""
    global _storage
    _storage = storage
