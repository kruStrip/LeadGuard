"""Documents: quarantine, structural checks, versioning and integrity."""

from __future__ import annotations

import hashlib
import uuid

import pytest
import sqlalchemy as sa

from app.adapters.storage import get_storage
from app.core.errors import NotFound, PreconditionFailed, ValidationFailed
from app.db.models import AuditLog, Document
from app.modules.documents import service as documents

PDF = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\n%%EOF\n"


def _upload(
    db,
    seeded,
    *,
    data: bytes = PDF,
    name: str = "policy.pdf",
    content_type: str = "application/pdf",
    **kwargs,
):
    return documents.upload_and_scan(
        db,
        company_id=seeded.company_a.id,
        user_id=seeded.users["owner"].id,
        filename=name,
        content_type=content_type,
        data=data,
        **kwargs,
    )


def test_upload_quarantine_and_accept(db, seeded) -> None:
    doc, created = _upload(db, seeded)
    db.commit()
    assert created is True
    assert doc.status == "ACCEPTED"
    assert doc.version_id
    assert doc.sha256
    assert doc.size_bytes == len(PDF)
    assert get_storage().exists(doc.object_key, doc.version_id)
    assert documents.version_label(doc).startswith("v-")


def test_identical_upload_is_idempotent(db, seeded) -> None:
    first, created_first = _upload(db, seeded, object_key="documents/fixed/policy")
    db.commit()
    second, created_second = _upload(db, seeded, object_key="documents/fixed/policy")
    db.commit()
    assert created_first is True
    assert created_second is False
    assert first.id == second.id
    assert db.scalar(sa.select(sa.func.count(Document.id))) == 1


def test_download_verifies_hash_and_is_audited(db, seeded) -> None:
    doc, _ = _upload(db, seeded)
    db.commit()
    returned, data = documents.download_document(
        db,
        company_id=seeded.company_a.id,
        document_id=doc.id,
        actor_id=seeded.users["owner"].id,
        ip="127.0.0.1",
    )
    db.commit()
    assert data == PDF
    assert returned.id == doc.id
    log = db.scalar(sa.select(AuditLog).where(AuditLog.action == "document.downloaded"))
    assert log is not None
    assert log.safe_details["size_bytes"] == len(PDF)


def test_blocked_and_mismatched_formats_are_rejected(db, seeded) -> None:
    with pytest.raises(ValidationFailed):
        _upload(db, seeded, data=b"alert(1)", name="payload.js", content_type="text/plain")

    # A text payload renamed to .pdf is refused before it reaches quarantine.
    with pytest.raises(ValidationFailed) as exc:
        _upload(db, seeded, data=b"plain text pretending to be pdf", name="fake.pdf")
    assert "содержимое" in exc.value.message.lower()
    assert db.scalar(sa.select(sa.func.count(Document.id))) == 0


def test_quarantined_document_can_be_rejected_by_a_person(db, seeded) -> None:
    doc, _ = documents.upload_document(
        db,
        company_id=seeded.company_a.id,
        user_id=seeded.users["owner"].id,
        filename="contract.pdf",
        content_type="application/pdf",
        data=PDF + b"unique-" + uuid.uuid4().hex.encode(),
    )
    db.commit()
    assert doc.status == "QUARANTINED"
    rejected = documents.reject_document(
        db,
        company_id=seeded.company_a.id,
        document_id=doc.id,
        actor_id=seeded.users["security"].id,
        reason="Сомнительный источник",
    )
    db.commit()
    assert rejected.status == "REJECTED"
    assert rejected.rejection_reason == "Сомнительный источник"
    with pytest.raises(PreconditionFailed):
        documents.download_document(
            db, company_id=seeded.company_a.id, document_id=doc.id, actor_id=None
        )


def test_missing_object_is_rejected_not_crashed(db, seeded) -> None:
    doc, _ = documents.upload_document(
        db,
        company_id=seeded.company_a.id,
        user_id=seeded.users["owner"].id,
        filename="lost.pdf",
        content_type="application/pdf",
        data=PDF + b"lost-" + uuid.uuid4().hex.encode(),
    )
    db.flush()
    get_storage().delete(doc.object_key, doc.version_id)
    documents.scan_document(db, doc)
    db.commit()
    assert doc.status == "REJECTED"
    assert "missing" in (doc.rejection_reason or "")


def test_restored_version_downloads_with_matching_hash(db, seeded) -> None:
    doc, _ = _upload(db, seeded, data=PDF + b"restore-" + uuid.uuid4().hex.encode())
    db.commit()
    original = get_storage().get(doc.object_key, doc.version_id)
    get_storage().delete(doc.object_key, doc.version_id)
    with pytest.raises(PreconditionFailed):
        documents.download_document(
            db, company_id=seeded.company_a.id, document_id=doc.id, actor_id=None
        )
    get_storage().put(doc.object_key, doc.version_id, original, doc.content_type)
    _, restored = documents.download_document(
        db, company_id=seeded.company_a.id, document_id=doc.id, actor_id=None
    )
    assert restored == original
    assert hashlib.sha256(restored).hexdigest() == doc.sha256


def test_tampered_object_is_not_downloaded(db, seeded) -> None:
    doc, _ = _upload(db, seeded, data=PDF + b"tamper-" + uuid.uuid4().hex.encode())
    db.commit()
    get_storage().put(doc.object_key, doc.version_id, b"%PDF-1.4 tampered", doc.content_type)
    with pytest.raises(PreconditionFailed) as exc:
        documents.download_document(
            db, company_id=seeded.company_a.id, document_id=doc.id, actor_id=None
        )
    assert "целостность" in exc.value.message.lower()


def test_document_delete_removes_row_object_and_audits(db, seeded) -> None:
    doc, _ = _upload(db, seeded, data=PDF + b"delete-" + uuid.uuid4().hex.encode())
    db.commit()
    name = doc.original_name
    assert get_storage().exists(doc.object_key, doc.version_id)
    removed = documents.delete_document(
        db,
        company_id=seeded.company_a.id,
        document_id=doc.id,
        actor_id=seeded.users["owner"].id,
    )
    db.commit()
    assert removed.id == doc.id
    assert db.get(Document, doc.id) is None
    assert not get_storage().exists(doc.object_key, doc.version_id)
    entry = db.scalar(sa.select(AuditLog).where(AuditLog.action == "document.deleted"))
    assert entry is not None
    assert entry.target_id == str(doc.id)
    assert entry.safe_details["original_name"] == name


def test_delete_document_api_requires_delete_permission(client, login, db, seeded) -> None:
    from tests.helpers import auth_headers

    doc, _ = _upload(db, seeded, data=PDF + b"api-" + uuid.uuid4().hex.encode())
    db.commit()

    support = login("support")
    denied = client.delete(f"/api/v1/documents/{doc.id}", headers=auth_headers(support))
    assert denied.status_code == 403

    owner = login("owner")
    ok = client.delete(f"/api/v1/documents/{doc.id}", headers=auth_headers(owner))
    assert ok.status_code == 200
    assert ok.json()["deleted"] is True
    db.expunge_all()
    assert db.scalar(sa.select(sa.func.count(Document.id)).where(Document.id == doc.id)) == 0


def test_document_delete_is_tenant_scoped(db, seeded) -> None:
    doc, _ = _upload(db, seeded)
    db.commit()
    with pytest.raises(NotFound):
        documents.delete_document(
            db, company_id=seeded.company_b.id, document_id=doc.id, actor_id=None
        )
    assert get_storage().exists(doc.object_key, doc.version_id)
    assert db.get(Document, doc.id) is not None


def test_document_delete_fails_closed_when_storage_rejects(db, seeded, monkeypatch) -> None:
    from app.adapters.storage import StorageError

    doc, _ = _upload(db, seeded, data=PDF + b"keep-" + uuid.uuid4().hex.encode())
    db.commit()

    class BrokenStorage:
        def delete(self, object_key: str, version_id: str) -> None:
            raise StorageError("denied")

    monkeypatch.setattr(documents, "get_storage", lambda: BrokenStorage())
    with pytest.raises(PreconditionFailed):
        documents.delete_document(
            db,
            company_id=seeded.company_a.id,
            document_id=doc.id,
            actor_id=seeded.users["owner"].id,
        )
    db.rollback()
    assert db.get(Document, doc.id) is not None
    assert get_storage().exists(doc.object_key, doc.version_id)


def test_documents_are_tenant_scoped(db, seeded) -> None:
    doc, _ = _upload(db, seeded)
    db.commit()
    with pytest.raises(NotFound):
        documents.get_document(db, seeded.company_b.id, doc.id)
    with pytest.raises(NotFound):
        documents.download_document(
            db, company_id=seeded.company_b.id, document_id=doc.id, actor_id=None
        )
    assert documents.stats(db, seeded.company_b.id) == {}


def test_documents_round_trip_through_s3_adapter(db, seeded) -> None:
    """Exercise the production adapter contract without network or credentials."""
    from app.adapters.storage import S3Storage, set_storage

    class FakeS3:
        def __init__(self) -> None:
            self.objects: dict[str, bytes] = {}

        def put_object(self, *, Bucket: str, Key: str, Body: bytes, ContentType: str) -> dict:
            self.objects[Key] = bytes(Body)
            return {"ETag": f'"{hashlib.md5(Body).hexdigest()}"'}

        def get_object(self, *, Bucket: str, Key: str) -> dict:
            if Key not in self.objects:
                from botocore.exceptions import ClientError

                raise ClientError(
                    {"Error": {"Code": "NoSuchKey"}, "ResponseMetadata": {"HTTPStatusCode": 404}},
                    "GetObject",
                )
            data = self.objects[Key]

            class Body:
                def read(self) -> bytes:
                    return data

                def close(self) -> None:
                    return None

            return {"Body": Body(), "ContentLength": len(data)}

        def head_object(self, *, Bucket: str, Key: str) -> dict:
            if Key not in self.objects:
                from botocore.exceptions import ClientError

                raise ClientError(
                    {"Error": {"Code": "NoSuchKey"}, "ResponseMetadata": {"HTTPStatusCode": 404}},
                    "HeadObject",
                )
            return {"ContentLength": len(self.objects[Key])}

        def delete_object(self, *, Bucket: str, Key: str) -> dict:
            self.objects.pop(Key, None)
            return {}

    client = FakeS3()
    store = S3Storage(client=client, bucket="test-documents")
    set_storage(store)
    try:
        payload = PDF + b"storage-" + uuid.uuid4().hex.encode()
        doc, created = _upload(db, seeded, data=payload)
        db.commit()
        assert created is True
        assert doc.status == "ACCEPTED"
        assert payload == client.objects[doc.object_key + "/" + doc.version_id]
        assert store.exists(doc.object_key, doc.version_id)
        _, downloaded = documents.download_document(
            db, company_id=seeded.company_a.id, document_id=doc.id, actor_id=None
        )
        assert downloaded == payload
        assert hashlib.sha256(downloaded).hexdigest() == doc.sha256
    finally:
        set_storage(None)
