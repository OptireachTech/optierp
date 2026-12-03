"""Daily: remind owners about open access requests, and expire the ones nobody answered.

docs/CA_CS_ADVISOR_CONSENT_PLAN.md §6.8 (Phase 1 part). A request stays open for 14 days.
After 3 days without an answer the owner gets one reminder, with a fresh link (earlier
links keep working until they expire). When the 14 days pass, the request expires, its
links are revoked and the practice is told.

Runs on an unscoped session: the invitation and token policies let an unscoped session
read and update rows (the same allowance the redeem path relies on), and email logs carry
no row-level security. Idempotent: ``reminded_at`` and the status change mean a second run
on the same day sends nothing.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.core.database import async_session_factory
from app.core.logging import get_logger
from app.models.secretarial import EngagementInvitation
from app.services import email_tokens
from app.services.practice import access_requests

logger = get_logger(__name__)


async def run_daily() -> dict[str, int]:
    now = datetime.now(UTC)
    expired = reminded = 0
    async with async_session_factory() as db:
        stale = (
            await db.scalars(
                select(EngagementInvitation).where(
                    EngagementInvitation.flow == "practice_request",
                    EngagementInvitation.status == "pending",
                    EngagementInvitation.expires_at <= now,
                )
            )
        ).all()
        for inv in stale:
            inv.status = "expired"
            inv.decided_at = now
            await email_tokens.close_subject(db, inv.id, access_requests.PURPOSE, used=False)
            await db.commit()
            await access_requests.notify_expired(db, inv)
            await db.commit()
            expired += 1

        due = (
            await db.scalars(
                select(EngagementInvitation).where(
                    EngagementInvitation.flow == "practice_request",
                    EngagementInvitation.status == "pending",
                    EngagementInvitation.reminded_at.is_(None),
                    EngagementInvitation.creation <= now - timedelta(days=access_requests.REMIND_AFTER_DAYS),
                    EngagementInvitation.expires_at > now,
                )
            )
        ).all()
        for inv in due:
            inv.reminded_at = now
            await access_requests.send_letter(db, inv, created_by=None, reminder=True)
            await db.commit()
            reminded += 1

    logger.info("advisor_requests_daily", expired=expired, reminded=reminded)
    return {"expired": expired, "reminded": reminded}
