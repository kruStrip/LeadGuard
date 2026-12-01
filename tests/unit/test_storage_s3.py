"""S3 document storage: integrity, fail-closed errors and key validation."""

from __future__ import annotations

import hashlib
from typing import Any

import pytest
from botocore.exceptions import ClientError

from app.adapters.storage import S3Storage, StorageError


def _not_found(operation: str = "GetObject") -> ClientError:
    return ClientError(
        {"Error": {"Code": "NoSuchKey"}, "ResponseMetadata": {"HTTPStatusCode": 404}},
        operation,
    )


def _forbidden(operation: str = "HeadObject") -> ClientError:
    return ClientError(
        {"Error": {"Code": "AccessDenied"}, "ResponseMetadata": {"HTTPStatusCode": 403}},
        operation,
    )


class _Body:
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.closed = False

    def read(self) -> bytes:
        return self.data

    def close(self) -> None:
        self.closed = True


class FakeS3Client:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.content_types: dict[str, str] = {}
        self.calls: list[str] = []
        self.put_error: Exception | None = None
        self.head_error: Exception | None = None
        self.get_error: Exception | None = None
        self.bucket_ok = True
        self.bad_etag = False

    def put_object(self, *, Bucket: str, Key: str, Body: bytes, ContentType: str) -> dict[str, Any]:
        self.calls.append("put")
        if self.put_error:
            raise self.put_error
        data = bytes(Body)
        self.objects[Key] = data
        self.content_types[Key] = ContentType
        etag = "0" * 32 if self.bad_etag else hashlib.md5(data).hexdigest()
        return {"ETag": f'"{etag}"'}

    def get_object(self, *, Bucket: str, Key: str) -> dict[str, Any]:
        self.calls.append("get")
        if self.get_error:
            raise self.get_error
        if Key not in self.objects:
            raise _not_found()
        data = self.objects[Key]
        return {"Body": _Body(data), "ContentLength": len(data)}

    def head_object(self, *, Bucket: str, Key: str) -> dict[str, Any]:
        self.calls.append("head")
        if self.head_error:
            raise self.head_error
        if Key not in self.objects:
            raise _not_found("HeadObject")
        return {"ContentLength": len(self.objects[Key])}

    def delete_object(self, *, Bucket: str, Key: str) -> dict[str, Any]:
        self.calls.append("delete")
        self.objects.pop(Key, None)
        return {}

    def head_bucket(self, *, Bucket: str) -> dict[str, Any]:
        self.calls.append("head_bucket")
        if not self.bucket_ok:
            raise _forbidden("HeadBucket")
        return {}


@pytest.fixture()
def storage() -> tuple[S3Storage, FakeS3Client]:
    client = FakeS3Client()
    return S3Storage(client=client, bucket="test-documents"), client


def test_round_trip_keeps_bytes_and_content_type(storage) -> None:
    store, client = storage
    data = b"%PDF-1.4\nhello\n%%EOF\n"
    ref = store.put("documents/ab/hash", "v1", data, "application/pdf")
    assert ref == "s3://test-documents/documents/ab/hash/v1"
    assert client.content_types["documents/ab/hash/v1"] == "application/pdf"
    assert store.exists("documents/ab/hash", "v1") is True
    assert store.get("documents/ab/hash", "v1") == data
    store.delete("documents/ab/hash", "v1")
    assert store.exists("documents/ab/hash", "v1") is False


def test_missing_object_is_not_an_error_for_exists(storage) -> None:
    store, _ = storage
    assert store.exists("documents/aa/missing", "v1") is False


def test_get_missing_object_raises_storage_error(storage) -> None:
    store, _ = storage
    with pytest.raises(StorageError, match="object not found"):
        store.get("documents/aa/missing", "v1")


def test_permission_error_fails_closed(storage) -> None:
    store, client = storage
    client.head_error = _forbidden()
    with pytest.raises(StorageError, match="AccessDenied"):
        store.exists("documents/aa/hash", "v1")


def test_put_failure_is_reported_without_credentials(storage) -> None:
    store, client = storage
    client.put_error = _forbidden("PutObject")
    with pytest.raises(StorageError) as error:
        store.put("documents/aa/hash", "v1", b"data", "text/plain")
    message = str(error.value)
    assert "AccessDenied" in message
    assert "secret" not in message.lower()


def test_put_checksum_mismatch_removes_object(storage) -> None:
    store, client = storage
    client.bad_etag = True
    with pytest.raises(StorageError, match="checksum mismatch"):
        store.put("documents/aa/hash", "v1", b"data", "text/plain")
    assert client.objects == {}


@pytest.mark.parametrize("key", ["../escape", "documents/../../etc", "", "documents/.."])
def test_invalid_keys_are_rejected(storage, key: str) -> None:
    store, _ = storage
    with pytest.raises(StorageError):
        store.get(key, "v1")


def test_invalid_version_is_rejected(storage) -> None:
    store, _ = storage
    for version in ("", "..", "a/b", "a\x00b"):
        with pytest.raises(StorageError):
            store.put("documents/aa/hash", version, b"data", "text/plain")


def test_healthcheck_reflects_bucket_access(storage) -> None:
    store, client = storage
    assert store.healthcheck() is True
    client.bucket_ok = False
    assert store.healthcheck() is False


def test_missing_bucket_configuration_fails_closed() -> None:
    with pytest.raises(StorageError, match="bucket is not configured"):
        S3Storage(client=FakeS3Client(), bucket="   ")