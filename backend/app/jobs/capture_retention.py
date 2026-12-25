"""Scheduled job: delete the stored images of captures nobody saved (CAPTURE_UNSAVED_RETENTION_DAYS)."""

from app.services.capture.retention import purge_unsaved_captures


async def run_retention() -> int:
    return await purge_unsaved_captures()
