"""Scheduled job: fail captures whose background reading died with its process."""

from app.services.capture.background import reap_stale_captures


async def run_reaper() -> int:
    return await reap_stale_captures()
