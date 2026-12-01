"""Object storage contract for documents.

Only opaque object keys are handled here; tenant authorization stays in the
service layer.  A local adapter is used for development and tests, an
S3-compatible adapter for Yandex Object Storage in production.

The S3 adapter fails closed: authentication, network and permission errors are
reported as :class:`StorageError` instead of being mistaken for a missing file.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import uuid
from pathlib import Path
from typing import Any, NoReturn, Protocol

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


def _is_not_found(exc: Exception) -> bool:
    """Identify a genuine 404 without importing botocore in the caller."""
    response = getattr(exc, "response", None)
    if not isinstance(response, dict):
        return False
    error = response.get("Error")
    if isinstance(error, dict):
        code = str(error.get("Code", ""))
        if code in {"404", "NoSuchKey", "NotFound", "NoSuchBucket"}:
            return True
    metadata = response.get("ResponseMetadata")
    return bool(isinstance(metadata, dict) and metadata.get("HTTPStatusCode") == 404)


class S3Storage:
    """S3-compatible adapter for Yandex Object Storage.

    ``client`` is injectable so the adapter can be tested without network or
    credentials.  When the client is not supplied, boto3 is configured with
    path-style addressing, SigV4 and bounded timeouts.
    """

    def __init__(self, client: Any | None = None, *, bucket: str | None = None) -> None:
        settings = get_settings()
        self.bucket = (bucket or settings.s3_bucket).strip()
        if not self.bucket:
            raise StorageError("S3 bucket is not configured")
        if client is not None:
            self.client = client
            return
        try:
            import boto3
            from botocore.config import Config
        except ImportError as exc:  # pragma: no cover - dependency is required
            raise StorageError("S3 storage requires boto3") from exc
        if not (
            settings.s3_endpoint_url
            and settings.s3_access_key_id
            and settings.s3_secret_access_key
        ):
            raise StorageError("S3 storage is not configured: endpoint and credentials are required")
        self.client = boto3.client(
            "s3",
            endpoint_url=settings.s3_endpoint_url,
            region_name=settings.s3_region,
            aws_access_key_id=settings.s3_access_key_id,
            aws_secret_access_key=settings.s3_secret_access_key,
            config=Config(
                signature_version="s3v4",
                s3={"addressing_style": "path"},
                connect_timeout=5,
                read_timeout=30,
                retries={"max_attempts": 3, "mode": "standard"},
            ),
        )

    def _key(self, object_key: str, version_id: str) -> str:
        parts = [p for p in object_key.split("/") if p]
        if not parts or any(p in {".", ".."} or "\x00" in p for p in parts):
            raise StorageError("invalid object key")
        version = _safe_segment(version_id, "version id")
        return "/".join(parts) + "/" + version

    @staticmethod
    def _describe(exc: Exception) -> str:
        response = getattr(exc, "response", None)
        code = ""
        if isinstance(response, dict):
            error = response.get("Error")
            if isinstance(error, dict):
                code = str(error.get("Code", ""))[:80]
        return f"{type(exc).__name__}{f' ({code})' if code else ''}"

    def _fail(self, action: str, exc: Exception) -> NoReturn:
        raise StorageError(f"S3 {action} failed: {self._describe(exc)}") from exc

    def put(self, object_key: str, version_id: str, data: bytes, content_type: str) -> str:
        key = self._key(object_key, version_id)
        try:
            response = self.client.put_object(
                Bucket=self.bucket,
                Key=key,
                Body=data,
                ContentType=content_type,
            )
        except Exception as exc:
            self._fail("put", exc)
        etag = str(response.get("ETag", "")).strip('"')
        if etag and etag != hashlib.md5(data, usedforsecurity=False).hexdigest():
            with contextlib.suppress(Exception):
                self.client.delete_object(Bucket=self.bucket, Key=key)
            raise StorageError("S3 put failed: checksum mismatch")
        return f"s3://{self.bucket}/{key}"

    def get(self, object_key: str, version_id: str) -> bytes:
        key = self._key(object_key, version_id)
        try:
            response = self.client.get_object(Bucket=self.bucket, Key=key)
            body = response["Body"]
            data = body.read()
            body.close()
        except Exception as exc:
            if _is_not_found(exc):
                raise StorageError("object not found") from exc
            self._fail("get", exc)
        expected = response.get("ContentLength")
        if isinstance(expected, int) and expected != len(data):
            raise StorageError("S3 get failed: size mismatch")
        return data

    def exists(self, object_key: str, version_id: str) -> bool:
        key = self._key(object_key, version_id)
        try:
            self.client.head_object(Bucket=self.bucket, Key=key)
            return True
        except Exception as exc:
            if _is_not_found(exc):
                return False
            self._fail("head", exc)

    def delete(self, object_key: str, version_id: str) -> None:
        key = self._key(object_key, version_id)
        try:
            self.client.delete_object(Bucket=self.bucket, Key=key)
        except Exception as exc:
            if _is_not_found(exc):
                return
            self._fail("delete", exc)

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