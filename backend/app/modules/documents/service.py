"""Document quarantine, structural validation, versioning and access.

Structural checks (size, extension, magic bytes, SHA-256) reduce risk but are
not an antivirus.  A commercial deployment must add a dedicated scanner; this
module never claims that a structural check proves a file is malware-free.
"""

from __future__ import annotations

import hashlib
import re
import uuid
from dataclasses import dataclass
from pathlib import PurePosixPath

import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.adapters.storage import Storage, StorageError, get_storage
from app.core.config import get_settings
from app.core.errors import NotFound, PreconditionFailed, ValidationFailed
from app.db.models import Document
from app.modules.audit.service import audit
from app.modules.events.service import record_event

# Active/executable formats are rejected outright, regardless of extension.
BLOCKED_EXTENSIONS = {
    "exe",
    "dll",
    "so",
    "bat",
    "cmd",
    "com",
    "msi",
    "ps1",
    "sh",
    "bash",
    "py",
    "js",
    "mjs",
    "vbs",
    "jar",
    "php",
    "pl",
    "rb",
    "html",
    "htm",
    "svg",
    "xml",
    "hta",
    "scr",
    "lnk",
}
ALLOWED: dict[str, tuple[str, ...]] = {
    "pdf": ("application/pdf",),
    "docx": (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "application/zip",
        "application/octet-stream",
    ),
    "xlsx": (
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "application/zip",
        "application/octet-stream",
    ),
    "csv": ("text/csv", "text/plain", "application/csv", "application/octet-stream"),
    "txt": ("text/plain", "application/octet-stream"),
    "png": ("image/png",),
    "jpeg": ("image/jpeg",),
    "jpg": ("image/jpeg",),
}
SAFE_NAME = re.compile(r"[^0-9A-Za-zÀ-ÿА-яЁё ._()\[\]-]+")


@dataclass
class ScanResult:
    ok: bool
    reason: str
    detected_type: str


def sanitize_filename(name: str) -> str:
    base = PurePosixPath(name.replace("\\", "/")).name.strip()
    base = SAFE_NAME.sub("_", base).strip(". ")
    if not base:
        raise ValidationFailed("Имя файла недопустимо")
    if len(base) > 200:
        stem = PurePosixPath(base).stem[:180]
        suffix = PurePosixPath(base).suffix[:20]
        base = f"{stem}{suffix}"
    return base


def _extension(name: str) -> str:
    return PurePosixPath(name).suffix.lower().lstrip(".")


def detect_type(data: bytes) -> str:
    if data.startswith(b"%PDF-"):
        return "pdf"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if data.startswith(b"PK\x03\x04"):
        # OOXML containers are ZIP archives; distinguish by member names.
        text = data[:8192]
        if b"word/" in text:
            return "docx"
        if b"xl/" in text:
            return "xlsx"
        return "zip"
    try:
        sample = data[:4096]
        if b"\x00" not in sample:
            sample.decode("utf-8")
            return "text"
    except UnicodeDecodeError:
        pass
    return "unknown"


def structural_scan(filename: str, declared_type: str, data: bytes) -> ScanResult:
    ext = _extension(filename)
    if ext in BLOCKED_EXTENSIONS:
        return ScanResult(False, f"Формат .{ext} запрещён политикой", ext)
    if ext not in ALLOWED:
        return ScanResult(False, f"Недопустимый формат файла: .{ext or 'без расширения'}", ext)
    max_bytes = get_settings().storage_max_bytes
    if len(data) == 0:
        return ScanResult(False, "Пустой файл", ext)
    if len(data) > max_bytes:
        return ScanResult(False, f"Размер превышает {max_bytes // 1024 // 1024} МБ", ext)
    detected = detect_type(data)
    if detected == "unknown":
        return ScanResult(False, "Содержимое не распознано", "unknown")
    if detected == "zip":
        return ScanResult(False, "ZIP-архивы не принимаются", "zip")
    if detected == "text" and ext not in {"csv", "txt"}:
        return ScanResult(False, "Текстовое содержимое не соответствует расширению", detected)
    if ext in {"pdf", "png", "docx", "xlsx"} and detected != ext:
        return ScanResult(False, "Фактический тип файла не совпадает с расширением", detected)
    if ext in {"jpeg", "jpg"} and detected != "jpeg":
        return ScanResult(False, "Фактический тип файла не совпадает с расширением", detected)
    if declared_type and declared_type not in ALLOWED[ext] and not (
        declared_type.startswith("text/") and ext in {"csv", "txt"}
    ):
        return ScanResult(False, "Заявленный MIME-тип не соответствует расширению", detected)
    return ScanResult(True, "Структурная проверка пройдена", detected)


def _object_key(sha256: str, object_key: str | None) -> str:
    if object_key:
        cleaned = object_key.strip().strip("/")
        if not cleaned or ".." in cleaned.split("/") or len(cleaned) > 240:
            raise ValidationFailed("Недопустимый ключ объекта")
        return cleaned
    return f"documents/{sha256[:2]}/{sha256}"


def upload_document(
    db: Session,
    *,
    company_id: uuid.UUID,
    user_id: uuid.UUID | None,
    filename: str,
    content_type: str,
    data: bytes,
    object_key: str | None = None,
    storage: Storage | None = None,
) -> tuple[Document, bool]:
    """Store content and a QUARANTINED metadata row.

    Returns ``(document, created)``; re-uploading identical content under the
    same key/version is idempotent and does not create a duplicate row.
    """
    safe_name = sanitize_filename(filename)
    scan = structural_scan(safe_name, content_type, data)
    if not scan.ok:
        raise ValidationFailed(scan.reason[:200])
    digest = hashlib.sha256(data).hexdigest()
    key = _object_key(digest, object_key)
    version = digest[:32]
    existing = db.scalar(
        sa.select(Document).where(
            Document.object_key == key, Document.version_id == version
        )
    )
    if existing is not None:
        if existing.company_id != company_id:
            raise PreconditionFailed("Ключ объекта уже используется")
        return existing, False
    store = storage or get_storage()
    try:
        ref = store.put(key, version, data, content_type or "application/octet-stream")
    except StorageError as exc:
        raise PreconditionFailed(f"Хранилище недоступно: {exc}") from exc
    doc = Document(
        company_id=company_id,
        object_key=key,
        version_id=version,
        original_name=safe_name,
        content_type=(content_type or "application/octet-stream")[:120],
        size_bytes=len(data),
        sha256=digest,
        status="QUARANTINED",
        uploaded_by=user_id,
    )
    db.add(doc)
    db.flush()
    record_event(
        db,
        company_id=company_id,
        event_type="document.uploaded",
        result="info",
        details={"document_id": str(doc.id), "size_bytes": len(data), "storage_ref": ref},
    )
    return doc, True


def scan_document(
    db: Session, document: Document, *, scanner_note: str = "structural-check"
) -> Document:
    """Move a quarantined document to ACCEPTED or REJECTED.

    The actual bytes are re-read from storage and re-hashed so that a corrupted
    or swapped object cannot be accepted on the basis of stale metadata.
    """
    if document.status != "QUARANTINED":
        return document
    try:
        data = get_storage().get(document.object_key, document.version_id)
    except StorageError as exc:
        document.status = "REJECTED"
        document.rejection_reason = f"object missing or unreadable in storage: {exc}"[:200]
        record_event(
            db,
            company_id=document.company_id,
            event_type="document.scanned",
            result="warning",
            details={
                "document_id": str(document.id),
                "status": document.status,
                "scanner": scanner_note,
                "antivirus": False,
            },
        )
        return document
    if hashlib.sha256(data).hexdigest() != document.sha256:
        document.status = "REJECTED"
        document.rejection_reason = "sha256 mismatch in storage"
    else:
        result = structural_scan(document.original_name, document.content_type, data)
        if result.ok:
            document.status = "ACCEPTED"
            document.rejection_reason = None
        else:
            document.status = "REJECTED"
            document.rejection_reason = result.reason[:200]
    record_event(
        db,
        company_id=document.company_id,
        event_type="document.scanned",
        result="ok" if document.status == "ACCEPTED" else "warning",
        details={
            "document_id": str(document.id),
            "status": document.status,
            "scanner": scanner_note,
            "antivirus": False,
        },
    )
    return document


def upload_and_scan(db: Session, **kwargs) -> tuple[Document, bool]:
    doc, created = upload_document(db, **kwargs)
    if created:
        scan_document(db, doc)
    return doc, created


def list_documents(
    db: Session,
    company_id: uuid.UUID,
    *,
    status: str | None = None,
    limit: int = 100,
) -> list[Document]:
    stmt = sa.select(Document).where(Document.company_id == company_id)
    if status:
        stmt = stmt.where(Document.status == status)
    return list(
        db.scalars(stmt.order_by(Document.created_at.desc(), Document.id.desc()).limit(min(limit, 200)))
    )


def get_document(db: Session, company_id: uuid.UUID, document_id: uuid.UUID) -> Document:
    doc = db.scalar(
        sa.select(Document).where(Document.company_id == company_id, Document.id == document_id)
    )
    if doc is None:
        raise NotFound("Документ не найден")
    return doc


def download_document(
    db: Session,
    *,
    company_id: uuid.UUID,
    document_id: uuid.UUID,
    actor_id: uuid.UUID | None,
    ip: str | None = None,
) -> tuple[Document, bytes]:
    doc = get_document(db, company_id, document_id)
    if doc.status != "ACCEPTED":
        raise PreconditionFailed("Документ не прошёл проверку или ещё в карантине")
    try:
        data = get_storage().get(doc.object_key, doc.version_id)
    except StorageError as exc:
        raise PreconditionFailed(f"Файл недоступен: {exc}") from exc
    if hashlib.sha256(data).hexdigest() != doc.sha256:
        raise PreconditionFailed("Целостность файла нарушена")
    audit(
        db,
        action="document.downloaded",
        company_id=company_id,
        actor_id=actor_id,
        target_type="document",
        target_id=doc.id,
        details={"size_bytes": doc.size_bytes},
        ip=ip,
    )
    return doc, data


def reject_document(
    db: Session, *, company_id: uuid.UUID, document_id: uuid.UUID, actor_id: uuid.UUID | None, reason: str
) -> Document:
    doc = get_document(db, company_id, document_id)
    if doc.status == "REJECTED":
        return doc
    doc.status = "REJECTED"
    doc.rejection_reason = reason[:200]
    audit(
        db,
        action="document.rejected",
        company_id=company_id,
        actor_id=actor_id,
        target_type="document",
        target_id=doc.id,
        details={"reason": reason[:200]},
    )
    return doc


def delete_document(
    db: Session,
    *,
    company_id: uuid.UUID,
    document_id: uuid.UUID,
    actor_id: uuid.UUID | None,
    ip: str | None = None,
) -> Document:
    """Permanently remove a document row and its stored object.

    Deletion is irreversible and fail-closed: the blob is removed first, so a
    storage error aborts the operation instead of leaving a database row that
    claims to be downloadable.  An audit entry records what was deleted.
    """
    doc = get_document(db, company_id, document_id)
    try:
        get_storage().delete(doc.object_key, doc.version_id)
    except StorageError as exc:
        raise PreconditionFailed(f"Не удалось удалить файл из хранилища: {exc}") from exc
    audit(
        db,
        action="document.deleted",
        company_id=company_id,
        actor_id=actor_id,
        target_type="document",
        target_id=doc.id,
        details={
            "original_name": doc.original_name,
            "size_bytes": doc.size_bytes,
            "sha256": doc.sha256,
            "status": doc.status,
        },
        ip=ip,
    )
    db.delete(doc)
    return doc


def stats(db: Session, company_id: uuid.UUID) -> dict[str, int]:
    rows = db.execute(
        sa.select(Document.status, sa.func.count(Document.id))
        .where(Document.company_id == company_id)
        .group_by(Document.status)
    ).all()
    return {str(status): int(count) for status, count in rows}


def version_label(document: Document) -> str:
    return f"v-{document.version_id[:8]}"
