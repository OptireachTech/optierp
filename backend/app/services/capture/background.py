"""Running extraction off the request.

Same shape as ``app/services/migration/background.py``: the task owns its session and arms the
tenant itself (RLS is not something a background task skips), progress lives in the database, and
a task that died with its process is retired by :func:`reap_stale_captures` so the upload never
sits in ``processing`` for ever and the person can retry or type it in.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.core.database import async_session_factory, set_company_context
from app.core.logging import get_logger
from app.models.capture import DocumentCapture
from app.models.core import Company

logger = get_logger(__name__)

STALE_AFTER = timedelta(minutes=10)
_running: set[asyncio.Task] = set()


async def _execute(capture_id: uuid.UUID, company_id: uuid.UUID, user_id: uuid.UUID | None) -> None:
    from app.services.capture import service  # noqa: PLC0415 - service imports this module

    try:
        async with async_session_factory() as db:
            await set_company_context(db, company_id)
            await service.process_capture(db, capture_id, company_id, user_id)
    except Exception:  # noqa: BLE001 - nothing above us can report this
        logger.exception("capture_run_crashed", capture_id=str(capture_id))
        await _mark_failed(capture_id, company_id, "Reading this file stopped unexpectedly. Retry, or enter it by hand.")


async def _mark_failed(capture_id: uuid.UUID, company_id: uuid.UUID, message: str) -> None:
    try:
        async with async_session_factory() as db:
            await set_company_context(db, company_id)
            cap = await db.get(DocumentCapture, capture_id)
            if cap is not None and cap.status in ("uploaded", "processing"):
                cap.status, cap.error, cap.finished_at = "failed", message, datetime.now(timezone.utc)
                await db.commit()
    except Exception:  # noqa: BLE001 - the reaper is the next line of defence
        logger.exception("capture_mark_failed_failed", capture_id=str(capture_id))


def start(capture_id: uuid.UUID, company_id: uuid.UUID, user_id: uuid.UUID | None) -> None:
    """Schedule extraction; returns as soon as the task exists."""
    task = asyncio.create_task(_execute(capture_id, company_id, user_id), name=f"capture-{capture_id}")
    _running.add(task)
    task.add_done_callback(_running.discard)


async def drain() -> None:
    """Wait for in-flight extractions (tests, graceful shutdown)."""
    while _running:
        await asyncio.gather(*list(_running), return_exceptions=True)


async def reap_stale_captures(*, stale_after: timedelta = STALE_AFTER) -> int:
    """Fail captures whose task stopped beating. Returns how many were retired."""
    cutoff = datetime.now(timezone.utc) - stale_after
    retired = 0
    async with async_session_factory() as db:
        for company_id in (await db.execute(select(Company.id))).scalars().all():
            await set_company_context(db, company_id)
            stuck = (await db.execute(select(DocumentCapture).where(
                DocumentCapture.company_id == company_id,
                DocumentCapture.status.in_(("uploaded", "processing")),
                DocumentCapture.heartbeat_at.is_(None) & (DocumentCapture.creation < cutoff)
                | (DocumentCapture.heartbeat_at < cutoff),
            ))).scalars().all()
            for cap in stuck:
                cap.status, cap.finished_at = "failed", datetime.now(timezone.utc)
                cap.error = "Reading this file stopped responding, usually because the server restarted. Retry it."
                retired += 1
            if stuck:
                await db.commit()
    if retired:
        logger.warning("captures_reaped", count=retired)
    return retired
