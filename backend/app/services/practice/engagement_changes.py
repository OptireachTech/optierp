"""Changing a live engagement (docs/CA_CS_ADVISOR_CONSENT_PLAN.md §6.7, Phase 3).

| Change | Who | Consent | Practice accepts? |
|---|---|---|---|
| Remove a service, turn bank statements off | Owner | none: access only shrinks | no; the practice is told |
| Set, move or remove the end date | Owner | none: the owner's own choice | no; the practice is told |
| Add a service | Owner | a new consent letter (``appointments`` with ``amends_engagement_id``) | yes |
| Resign | Practice partner | none: access only shrinks | n/a; the business is told |
| The end date passes | Daily job | none | n/a; both are told |

Removing access never needs anyone's consent (principle 5 of the plan). Widening always needs
the owner's: here that is enforced by refusing any service the grant does not already carry.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import async_session_factory, set_company_context
from app.core.exceptions import NotFoundError, ValidationError
from app.core.logging import get_logger
from app.core.security import CurrentUser
from app.models.core import Company, User
from app.models.practice import AdvisorConsent
from app.models.secretarial import Engagement
from app.schemas.advisor import AdvisorChangeIn
from app.schemas.secretarial import EngagementUpdate
from app.services.audit import log_audit, serialize_document
from app.services.practice import access_requests as shared
from app.services.practice import advisor_emails as emails
from app.services.practice import advisor_text as words
from app.services.secretarial import engagement as engagement_service

logger = get_logger(__name__)

RENEWAL_NOTICE_DAYS = 30
_RUNG = {"none": 0, "derived_only": 1, "reports_read": 2, "ledger_read": 3, "ledger_write": 4}


def current_services(grant: Engagement) -> list[str]:
    """What a grant covers. Grants made by connection code never recorded services; their
    scope stands in for them."""
    from app.services.practice.connections import _SERVICES_FOR_SCOPE  # noqa: PLC0415

    return list(grant.services or _SERVICES_FOR_SCOPE.get(grant.scope, []))


async def _people(db: AsyncSession, user_ids: list[uuid.UUID]) -> list[str]:
    users = (await db.scalars(select(User).where(User.id.in_(user_ids)))).all()
    return sorted(" ".join(p for p in (u.first_name, u.last_name) if p) or u.email for u in users)


async def _tell_practice(db: AsyncSession, grant: Engagement, subject: str, html: str, text: str) -> None:
    from app.services.practice.appointments import owners  # noqa: PLC0415

    for partner in await owners(db, grant.firm_company_id):
        await shared._send_as(db, grant.firm_company_id, to=[partner.email], subject=subject, body=html, html=True,
                              text_body=text, reference_doctype="Engagement", reference_id=grant.id)


async def _tell_business(db: AsyncSession, grant: Engagement, subject: str, html: str, text: str) -> None:
    from app.services.practice.appointments import owners  # noqa: PLC0415

    for owner in await owners(db, grant.client_company_id):
        await shared._send_as(db, grant.client_company_id, to=[owner.email], subject=subject, body=html, html=True,
                              text_body=text, reference_doctype="Engagement", reference_id=grant.id)


async def _stamp_consent(db: AsyncSession, grant: Engagement, reason: str) -> None:
    """Session scoped to the client. The one change a consent record allows."""
    if grant.consent_id is None:
        return
    consent = await db.get(AdvisorConsent, grant.consent_id)
    if consent is not None and consent.withdrawn_at is None:
        consent.withdrawn_at = datetime.now(UTC)
        consent.withdrawn_reason = reason


# --- the owner narrows, or sets an end date ------------------------------------------------


async def change_access(
    db: AsyncSession, engagement_id: uuid.UUID, payload: AdvisorChangeIn, fields: set[str], user: CurrentUser
) -> None:
    """``db`` is the business's tenant session; the route has already checked for an owner."""
    grant = await db.get(Engagement, engagement_id)
    if grant is None or grant.client_company_id != user.company_id:
        raise NotFoundError("Advisor not found")
    if grant.status != "active":
        raise ValidationError("Only live access can be changed")

    current = current_services(grant)
    chosen = words.ordered(payload.services)
    added = [s for s in chosen if s not in current]
    if added:
        raise ValidationError(
            f"To add {', '.join(words.SERVICE_LABELS[s] for s in added)}, use Add services: the practice has to "
            "accept new work, and an owner consents to it by email.", field="services")
    banking = bool(payload.include_banking and grant.include_banking and "books" in chosen)
    terms = words.terms_for(chosen, banking)
    # Never raise the rung. A grant made before Phase 3 may sit on ledger_write for services
    # that now need only read; narrowing may lower it, never lift it.
    if _RUNG[terms["financial_access"]] > _RUNG.get(grant.financial_access, 0):
        terms["financial_access"] = grant.financial_access
    if "ends_on" in fields and payload.ends_on is not None and payload.ends_on <= datetime.now(UTC).date():
        raise ValidationError("Choose an end date after today", field="ends_on")

    unchanged = (
        chosen == words.ordered(current)
        and terms["include_banking"] == grant.include_banking
        and ("ends_on" not in fields or payload.ends_on == grant.ends_on)
    )
    if unchanged:
        return

    update: dict = {"scope": terms["scope"], "financial_access": terms["financial_access"],
                    "include_banking": terms["include_banking"]}
    if "ends_on" in fields:
        update["ends_on"] = payload.ends_on
        grant.renewal_notified_at = None
    grant.services = chosen
    await engagement_service.update_engagement(db, grant.id, EngagementUpdate(**update), user)
    subject, html, text = emails.access_changed(
        firm_name=grant.firm_name or "Your practice", client_name=grant.client_name or "The business",
        services=chosen, include_banking=terms["include_banking"], ends_on=grant.ends_on)
    await _tell_practice(db, grant, subject, html, text)
    await db.commit()


# --- the practice resigns -----------------------------------------------------------------------


async def resign(db: AsyncSession, client_id: uuid.UUID, reason: str, user: CurrentUser) -> None:
    """A partner ends the practice's own access to a connected client. ``db`` is the
    practice's session. The grant's rows belong to the business, so the work happens in a
    session scoped to it."""
    from app.services.practice import clients as client_service  # noqa: PLC0415

    await shared._require_partner(db, user)
    client = await client_service.get_client(db, client_id, user)
    if client.relationship != "connected" or client.engagement_id is None:
        raise ValidationError("You can resign only from a business connected to you on OptiERP")
    grant = await db.get(Engagement, client.engagement_id)
    if grant is None or grant.status == "ended":
        raise ValidationError("This access has already ended")
    business_id = grant.client_company_id

    async with async_session_factory() as cdb:
        await set_company_context(cdb, business_id)
        grant = await cdb.get(Engagement, client.engagement_id)
        assert grant is not None
        before = serialize_document(grant)
        await engagement_service._clear_roles(cdb, grant)
        grant.status = "ended"
        grant.ended_at = datetime.now(UTC)
        grant.ended_reason = f"The practice resigned: {reason}"
        grant.projected_roles = []
        grant.modified_by = user.id
        await _stamp_consent(cdb, grant, "The practice resigned")
        await cdb.flush()
        await log_audit(cdb, doctype="Engagement", document_id=grant.id, action="CANCEL", user_id=user.id,
                        company_id=business_id, data_before=before, data_after=serialize_document(grant))
        await cdb.commit()
        subject, html, text = emails.practice_resigned(
            firm_name=grant.firm_name or "Your practice", client_name=grant.client_name or "your business",
            reason=reason)
        await _tell_business(cdb, grant, subject, html, text)
        await cdb.commit()

    client.status = "archived"
    client.modified_by = user.id
    await db.commit()


# --- the business is told who the practice added ----------------------------------------


async def notify_new_people(db: AsyncSession, grant: Engagement, added: list[uuid.UUID]) -> None:
    """``db`` is scoped to the business."""
    people = await _people(db, added)
    if not people:
        return
    subject, html, text = emails.new_firm_people(firm_name=grant.firm_name or "Your practice",
                                                 client_name=grant.client_name or "your business", people=people)
    await _tell_business(db, grant, subject, html, text)
    await db.commit()


# --- the end date (daily job) ------------------------------------------------------------


async def run_terms() -> dict[str, int]:
    """End grants whose end date has passed; send the 30-day notice once. Access lasts
    through the end date and stops the day after.

    ``engagements`` is visible only to its two parties, so this walks the companies (which
    carry no row-level security) and reads each one's grants in its own context."""
    now = datetime.now(UTC)
    today: date = now.date()
    ended = notified = 0
    async with async_session_factory() as db:
        for company_id in (await db.scalars(select(Company.id))).all():
            await set_company_context(db, company_id)
            grants = (await db.scalars(select(Engagement).where(
                Engagement.client_company_id == company_id, Engagement.status == "active",
                Engagement.ends_on.is_not(None)))).all()
            for grant in grants:
                assert grant.ends_on is not None
                if grant.ends_on < today:
                    await engagement_service._clear_roles(db, grant)
                    grant.status = "ended"
                    grant.ended_at = now
                    grant.ended_reason = "The access period ended"
                    grant.projected_roles = []
                    await _stamp_consent(db, grant, "The access period ended")
                    await log_audit(db, doctype="Engagement", document_id=grant.id, action="CANCEL", user_id=None,
                                    company_id=company_id, data_after={"ended_reason": grant.ended_reason})
                    await db.commit()
                    subject, html, text = emails.access_period_ended(
                        firm_name=grant.firm_name or "The practice", client_name=grant.client_name or "")
                    await _tell_business(db, grant, subject, html, text)
                    await _tell_practice(db, grant, subject, html, text)
                    await db.commit()
                    ended += 1
                elif grant.ends_on <= today + timedelta(days=RENEWAL_NOTICE_DAYS) and grant.renewal_notified_at is None:
                    grant.renewal_notified_at = now
                    await db.commit()
                    subject, html, text = emails.renewal_notice(
                        firm_name=grant.firm_name or "The practice", client_name=grant.client_name or "",
                        ends_on=grant.ends_on)
                    await _tell_business(db, grant, subject, html, text)
                    await db.commit()
                    notified += 1
        await set_company_context(db, None)
    logger.info("advisor_terms_daily", ended=ended, notified=notified)
    return {"ended": ended, "notified": notified}
