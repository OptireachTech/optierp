""""I was not expecting this request": abuse reports and pausing a practice (Phase 4).

docs/CA_CS_ADVISOR_CONSENT_PLAN.md §10, "a practice spamming businesses". Every consent
letter a practice sends carries a report link. It opens the consent page, which needs no
sign-in to report: the person may have no account at all. A report:

* refuses the request if it is still open. The practice is told only that it was declined,
  so a business is never exposed to a practice it reported;
* is kept for the platform admin, who can dismiss it or pause the practice. A paused
  practice is not listed or found, and cannot send requests. Its live engagements stay as
  they are: each business ends its own access;
* pauses sending by itself at ``AUTO_PAUSE`` reports in 30 days, until the admin looks.

Reports live in ``advisor_abuse_reports``, readable only on an unscoped session. Only
practice-started requests can be reported. A business-started request comes from the
business's own team, and its owner declines it instead.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from fastapi import Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import async_session_factory
from app.core.exceptions import NotFoundError, PermissionDeniedError, ValidationError
from app.core.security import CurrentUser
from app.models.practice import AdvisorAbuseReport
from app.schemas.advisor import AbuseReportOut, AdminPracticeOut
from app.services import email_tokens
from app.services.audit import log_audit, serialize_document
from app.services.practice import access_requests as shared
from app.services.practice import advisor_text as words
from app.services.practice import profiles

REPORT_WINDOW = timedelta(days=30)
AUTO_PAUSE = 3


def _now() -> datetime:
    return datetime.now(UTC)


async def report(db: AsyncSession, raw: str, reason: str | None, request: Request | None = None) -> str:
    """Record a report from a consent link. ``db`` is unscoped. Returns the request's state
    afterwards. Reporting the same link twice records it once."""
    token, inv = await shared._load(db, raw, lock=True)
    if inv.flow != "practice_request" or token.creation < _now() - REPORT_WINDOW:
        raise email_tokens.EmailLinkInvalid("This link can no longer be used to report the request.")
    existing = await db.scalar(select(AdvisorAbuseReport.id).where(AdvisorAbuseReport.token_id == token.id))
    if existing is None:
        db.add(AdvisorAbuseReport(
            invitation_id=inv.id, token_id=token.id, firm_company_id=inv.issued_by_company_id,
            firm_name=inv.issued_by_name or "A practice", reporter_email=token.recipient_email,
            reason=(reason or "").strip() or None,
            ip_address=(request.client.host if request and request.client else None),
            user_agent=(request.headers.get("user-agent", "")[:300] if request else None),
        ))
        await email_tokens.record(db, token, "reported", request=request)
    closed_now = False
    if inv.status == "pending" and inv.expires_at > _now():
        before = serialize_document(inv)
        inv.status = "refused"
        inv.decided_at = _now()
        inv.decided_reason = None  # the practice is told it was declined, not that it was reported
        await shared.close_consent_tokens(db, inv.id)
        await log_audit(db, doctype="Engagement Invitation", document_id=inv.id, action="CANCEL", user_id=None,
                        company_id=inv.issued_by_company_id, data_before=before, data_after=serialize_document(inv))
        closed_now = True
    await db.commit()
    if closed_now:
        await shared._notify_refused(db, inv)
    return "refused" if inv.status == "refused" else inv.status


async def recent_reports(firm_company_id: uuid.UUID) -> int:
    """Reports against a practice in the last 30 days, not dismissed. Its own unscoped session:
    the caller is the practice's tenant session, which can never read the reports."""
    async with async_session_factory() as session:
        return int(await session.scalar(
            select(func.count(AdvisorAbuseReport.id)).where(
                AdvisorAbuseReport.firm_company_id == firm_company_id,
                AdvisorAbuseReport.creation > _now() - REPORT_WINDOW,
                func.coalesce(AdvisorAbuseReport.resolution, "") != "dismissed",
            )
        ) or 0)


async def require_can_send(db: AsyncSession, firm_company_id: uuid.UUID) -> None:
    """Before a practice emails a business: not paused by the admin, and not paused by reports."""
    profile = await profiles.ensure_profile(db, firm_company_id, None)
    if profile.suspended_at is not None:
        raise PermissionDeniedError(
            "Your practice cannot send requests at the moment. Contact support to find out why.",
            code="ERR_PRACTICE_SUSPENDED")
    if await recent_reports(firm_company_id) >= AUTO_PAUSE:
        raise PermissionDeniedError(
            "Requests from your practice are paused while we review reports from recipients. Contact support.",
            code="ERR_PRACTICE_PAUSED")


# --- platform admin (unscoped session) ---------------------------------------------------


def _out(r: AdvisorAbuseReport) -> AbuseReportOut:
    return AbuseReportOut(
        id=r.id, created=r.creation, firm_company_id=r.firm_company_id, firm_name=r.firm_name,
        reporter=words.mask_email(r.reporter_email), reason=r.reason,
        request_reference=words.request_reference(r.invitation_id) if r.invitation_id else None,
        resolution=r.resolution, resolution_note=r.resolution_note, resolved_at=r.resolved_at,
    )


async def list_reports(db: AsyncSession, user: CurrentUser) -> list[AbuseReportOut]:
    await profiles._require_platform_admin(db, user)
    rows = (await db.scalars(select(AdvisorAbuseReport).order_by(
        AdvisorAbuseReport.resolved_at.is_not(None), AdvisorAbuseReport.creation.desc()).limit(200))).all()
    return [_out(r) for r in rows]


async def open_counts(db: AsyncSession) -> dict[uuid.UUID, int]:
    rows = (await db.execute(
        select(AdvisorAbuseReport.firm_company_id, func.count())
        .where(AdvisorAbuseReport.resolved_at.is_(None))
        .group_by(AdvisorAbuseReport.firm_company_id))).all()
    return {cid: n for cid, n in rows}


async def resolve(
    db: AsyncSession, report_id: uuid.UUID, action: str, note: str | None, user: CurrentUser
) -> AbuseReportOut:
    """Dismiss a report, or pause the practice. Pausing resolves every open report against it."""
    await profiles._require_platform_admin(db, user)
    target = await db.get(AdvisorAbuseReport, report_id)
    if target is None:
        raise NotFoundError("Report not found")
    if target.resolved_at is not None:
        raise ValidationError("This report has already been dealt with")
    resolution = "suspended" if action == "suspend" else "dismissed"
    rows = [target]
    if resolution == "suspended":
        rows = (await db.scalars(select(AdvisorAbuseReport).where(
            AdvisorAbuseReport.firm_company_id == target.firm_company_id,
            AdvisorAbuseReport.resolved_at.is_(None)))).all()
    for r in rows:
        r.resolved_at = _now()
        r.resolved_by = user.id
        r.resolution = resolution
        r.resolution_note = (note or "").strip() or None
    await db.flush()
    if resolution == "suspended":
        await profiles.admin_suspend(db, target.firm_company_id, True,
                                     (note or "").strip() or "Reported by businesses as unexpected requests", user)
    await db.commit()
    return _out(target)


async def admin_list(db: AsyncSession, user: CurrentUser) -> list[AdminPracticeOut]:
    rows = await profiles.admin_list(db, user)
    counts = await open_counts(db)
    for row in rows:
        row.open_reports = counts.get(row.company_id, 0)
    return rows
