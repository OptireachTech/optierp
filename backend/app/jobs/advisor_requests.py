"""Daily: remind people about open advisor requests, and expire the ones nobody answered.

docs/CA_CS_ADVISOR_CONSENT_PLAN.md §6.8. Every request gets one reminder per stage, after 3
days, with a fresh link (earlier links keep working until they expire). After 14 days without
an answer it expires, its links are revoked, and whoever asked is told.

* A practice's request (``practice_request``): the owner it was emailed to is reminded; the
  practice is told when it expires.
* A business's request (``business_request`` / ``email_invite``): while waiting for consent,
  the business's owners are reminded. While waiting for the practice (the 14 days restart at
  consent), the practice's partners or the invited address are reminded. The business is told
  when it expires, and the consent is stamped as withdrawn.

Runs on an unscoped session: the invitation and token policies let an unscoped session read
and update rows (the same allowance the redeem path relies on). Every email is logged under
its own company (``access_requests._send_as``). Idempotent: ``reminded_at`` and the status
change mean a second run on the same day sends nothing.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.core.database import async_session_factory, set_company_context
from app.core.logging import get_logger
from app.models.practice import AdvisorConsent
from app.models.secretarial import EngagementInvitation
from app.models.secretarial.engagement import BUSINESS_FLOWS
from app.services import email_tokens
from app.services.practice import access_requests, appointments
from app.services.practice import advisor_emails as emails
from app.services.practice import advisor_text as words

logger = get_logger(__name__)

_FLOWS = ("practice_request", *BUSINESS_FLOWS)
_PURPOSES = (access_requests.PURPOSE, appointments.INVITE)


async def _expire(db, inv: EngagementInvitation, now: datetime) -> None:
    waiting_for = "the practice" if inv.stage == "awaiting_firm" else "an owner"
    inv.status = "expired"
    inv.stage = None
    inv.decided_at = now
    for purpose in _PURPOSES:
        await email_tokens.close_subject(db, inv.id, purpose, used=False)
    await db.commit()
    if inv.flow == "practice_request":
        await access_requests.notify_expired(db, inv)
        await db.commit()
        return
    await set_company_context(db, inv.issued_by_company_id)
    try:
        consent = await db.get(AdvisorConsent, inv.consent_id) if inv.consent_id else None
        if consent is not None and consent.withdrawn_at is None:
            consent.withdrawn_at = now
            consent.withdrawn_reason = "Expired: the practice did not accept within 14 days"
        await db.commit()
    finally:
        await set_company_context(db, None)
    subject, html, text = emails.appointment_expired(
        firm_name=appointments._firm_name(inv), business_name=inv.issued_by_name or "",
        reference=words.request_reference(inv.id), waiting_for=waiting_for)
    for to in await appointments._business_recipients(db, inv):
        await access_requests._send_as(db, inv.issued_by_company_id, to=[to], subject=subject, body=html, html=True,
                                       text_body=text, reference_doctype="Engagement Invitation", reference_id=inv.id)
    await db.commit()


async def _remind(db, inv: EngagementInvitation, now: datetime) -> None:
    inv.reminded_at = now
    if inv.flow == "practice_request":
        await access_requests.send_letter(db, inv, created_by=None, reminder=True)
    elif inv.stage == "awaiting_consent":
        await appointments.send_owner_letters(db, inv, created_by=None, reminder=True)
    else:
        await set_company_context(db, inv.issued_by_company_id)
        try:
            consent = await db.get(AdvisorConsent, inv.consent_id) if inv.consent_id else None
        finally:
            await set_company_context(db, None)
        await appointments.notify_practice(db, inv, consent.consented_by_name if consent else "An owner",
                                           reminder=True)
    await db.commit()


async def run_daily() -> dict[str, int]:
    now = datetime.now(UTC)
    expired = reminded = 0
    async with async_session_factory() as db:
        stale = (
            await db.scalars(
                select(EngagementInvitation).where(
                    EngagementInvitation.flow.in_(_FLOWS),
                    EngagementInvitation.status == "pending",
                    EngagementInvitation.expires_at <= now,
                )
            )
        ).all()
        for inv in stale:
            await _expire(db, inv, now)
            expired += 1

        open_rows = (
            await db.scalars(
                select(EngagementInvitation).where(
                    EngagementInvitation.flow.in_(_FLOWS),
                    EngagementInvitation.status == "pending",
                    EngagementInvitation.reminded_at.is_(None),
                    EngagementInvitation.expires_at > now,
                )
            )
        ).all()
        for inv in open_rows:
            # The stage started when the request was made, or (waiting for the practice) when
            # the owner consented, which is when the 14 days restarted.
            started = (inv.expires_at - timedelta(days=appointments.REQUEST_TTL_DAYS)
                       if inv.stage == "awaiting_firm" else inv.creation)
            if started <= now - timedelta(days=access_requests.REMIND_AFTER_DAYS):
                await _remind(db, inv, now)
                reminded += 1

    logger.info("advisor_requests_daily", expired=expired, reminded=reminded)
    return {"expired": expired, "reminded": reminded}
