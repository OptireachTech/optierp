"""Attachments — Privacy Phase 2 (generalized off Module 13's secretarial-file service).

New uploads always land in object storage (``storage_backend="s3"``); rows
from before this phase keep their bytes in Postgres (``storage_backend="db"``)
and are still served correctly — see ``app/models/attachments.py``'s
docstring for why nothing bulk-migrates them.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError, ValidationError
from app.core.security import CurrentUser
from app.models.attachments import Attachment
from app.schemas.attachments import AttachmentUploadIn
from app.services import storage
from app.services.audit import log_audit
from app.services.pagination import paginate

MAX_UPLOAD_BYTES = 20 * 1024 * 1024  # 20 MB — a scanned minute book, not a video

_DOCTYPE = "Attachment"

# Evidence formats an attachment legitimately takes. Anything executable is
# refused outright rather than stored and hoped about.
ALLOWED_CONTENT_TYPES = {
    "application/pdf",
    "image/jpeg",
    "image/png",
    "image/webp",
    "image/tiff",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/msword",
    "application/vnd.ms-excel",
    "text/csv",
    "text/plain",
    "application/zip",
    "application/octet-stream",
}


def _decode(payload: AttachmentUploadIn) -> bytes:
    # base64 inflates by ~4/3, so cap the encoded string before decoding it.
    if len(payload.content_base64) > MAX_UPLOAD_BYTES * 4 // 3 + 1024:
        raise ValidationError(
            f"File exceeds the {MAX_UPLOAD_BYTES // (1024 * 1024)} MB limit",
            field="content_base64",
        )
    try:
        raw = base64.b64decode(payload.content_base64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValidationError("File content is not valid base64", field="content_base64") from exc
    if not raw:
        raise ValidationError("File is empty", field="content_base64")
    if len(raw) > MAX_UPLOAD_BYTES:
        raise ValidationError(
            f"File exceeds the {MAX_UPLOAD_BYTES // (1024 * 1024)} MB limit",
            field="content_base64",
        )
    return raw


async def upload(db: AsyncSession, payload: AttachmentUploadIn, user: CurrentUser) -> Attachment:
    assert user.company_id is not None
    if payload.content_type not in ALLOWED_CONTENT_TYPES:
        raise ValidationError(
            f"'{payload.content_type}' is not an accepted evidence format",
            field="content_type",
        )

    raw = _decode(payload)
    attachment_id = uuid.uuid4()
    key = storage.attachment_key(user.company_id, attachment_id, payload.file_name)
    await storage.put_object(key, raw, payload.content_type)

    row = Attachment(
        id=attachment_id,
        company_id=user.company_id,
        file_name=payload.file_name,
        content_type=payload.content_type,
        file_size=len(raw),
        sha256=hashlib.sha256(raw).hexdigest(),
        storage_backend="s3",
        storage_ref=key,
        reference_doctype=payload.reference_doctype,
        reference_id=payload.reference_id,
        category=payload.category,
        description=payload.description,
        owner=user.id,
        modified_by=user.id,
    )
    db.add(row)
    await db.flush()

    await log_audit(
        db,
        doctype=_DOCTYPE,
        document_id=row.id,
        action="INSERT",
        user_id=user.id,
        company_id=user.company_id,
        data_after={"file_name": row.file_name, "file_size": row.file_size, "sha256": row.sha256},
    )
    await db.commit()
    return row


async def get_attachment(db: AsyncSession, attachment_id: uuid.UUID, company_id: uuid.UUID) -> Attachment:
    row = await db.get(Attachment, attachment_id)
    if row is None or row.company_id != company_id:
        raise NotFoundError("Attachment not found")
    return row


async def list_attachments(
    db: AsyncSession,
    company_id: uuid.UUID,
    *,
    reference_doctype: str | None = None,
    reference_id: uuid.UUID | None = None,
    category: str | None = None,
    page: int = 1,
    page_size: int = 50,
) -> tuple[list[Attachment], int]:
    stmt = select(Attachment).where(Attachment.company_id == company_id)
    if reference_doctype:
        stmt = stmt.where(Attachment.reference_doctype == reference_doctype)
    if reference_id:
        stmt = stmt.where(Attachment.reference_id == reference_id)
    if category:
        stmt = stmt.where(Attachment.category == category)
    return await paginate(db, stmt.order_by(Attachment.creation.desc()), page, page_size)


async def delete_attachment(db: AsyncSession, attachment_id: uuid.UUID, user: CurrentUser) -> None:
    assert user.company_id is not None
    row = await get_attachment(db, attachment_id, user.company_id)
    await log_audit(
        db,
        doctype=_DOCTYPE,
        document_id=row.id,
        action="DELETE",
        user_id=user.id,
        company_id=user.company_id,
        data_before={"file_name": row.file_name, "sha256": row.sha256},
    )
    if row.storage_backend == "s3" and row.storage_ref:
        await storage.delete_object(row.storage_ref)
    await db.delete(row)
    await db.commit()
