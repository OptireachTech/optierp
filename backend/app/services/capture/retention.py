"""Privacy: remove what a capture nobody saved still holds.

A capture that is ``ready``, ``failed`` or ``rejected`` for longer than ``CAPTURE_UNSAVED_RETENTION_DAYS``
loses its stored images and everything read from them, and ends as ``rejected``. A saved card or bill is
not touched: its image now belongs to the contact or invoice. 0 days (the default) keeps everything.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.database import async_session_factory, set_company_context
from app.core.logging import get_logger
from app.models.attachments import Attachment
from app.models.capture import DocumentCapture
from app.models.core import Company
from app.services import storage
from app.services.audit import log_audit

logger = get_logger(__name__)
UNSAVED = ("ready", "failed", "rejected")
DOCTYPE = "Document Capture"


async def _purge(db: AsyncSession, cap: DocumentCapture, days: int) -> None:
    ids = [i for i in [cap.attachment_id, *(uuid.UUID(x) for x in cap.extra_attachment_ids or [])] if i]
    for att_id in ids:
        att = await db.get(Attachment, att_id)
        if att is None:
            continue
        if att.storage_backend == "s3" and att.storage_ref:
            await storage.delete_object(att.storage_ref)
        await db.delete(att)
    cap.attachment_id, cap.extra_attachment_ids = None, []
    cap.extracted, cap.validation, cap.attempts = {"fields": {}, "lines": [], "warnings": []}, None, []
    cap.file_sha256, cap.status = None, "rejected"
    cap.error = f"Removed after {days} days without being saved."
    await log_audit(db, doctype=DOCTYPE, document_id=cap.id, action="DELETE", user_id=None, company_id=cap.company_id,
                    data_after={"reason": "retention", "days": days, "files": len(ids)})


async def purge_unsaved_captures(*, settings: Settings | None = None) -> int:
    """Returns how many captures were emptied."""
    days = (settings or get_settings()).capture_unsaved_retention_days
    if days <= 0:
        return 0
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    purged = 0
    async with async_session_factory() as db:
        for company_id in (await db.execute(select(Company.id))).scalars().all():
            await set_company_context(db, company_id)
            old = (await db.execute(select(DocumentCapture).where(
                DocumentCapture.company_id == company_id, DocumentCapture.status.in_(UNSAVED),
                DocumentCapture.creation < cutoff,
                (DocumentCapture.attachment_id.is_not(None)) | (DocumentCapture.extracted != {}),
            ))).scalars().all()
            for cap in old:
                await _purge(db, cap, days)
                purged += 1
            if old:
                await db.commit()
    if purged:
        logger.info("captures_purged", count=purged, days=days)
    return purged
