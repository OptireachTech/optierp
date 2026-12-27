"""Nightly secretarial job: roll statuses, chase deadlines, refresh practice rosters.

Runs across every tenant, so it sets the RLS company context per tenant rather than
relying on a request's JWT. That is also what lets it do the one thing an on-demand
refresh cannot: read a delegated client's counts under the *client's* context, then
write them into the *firm's* roster row.

Idempotent by construction — a reminder is recorded against (item, offset) with a
unique constraint, so a second run on the same day sends nothing.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import async_session_factory, set_company_context
from app.core.logging import get_logger
from app.models.core import Company
from app.models.secretarial import (
    PracticeClientIndex,
    SecretarialComplianceItem,
    Engagement,
    SecretarialEntity,
    SecretarialSettings,
)
from app.models.secretarial.compliance import CLOSED_STATUSES
from app.services.email import send_document_email
from app.services.secretarial import compliance as compliance_service

logger = get_logger(__name__)


async def _tenants_with_module(db: AsyncSession) -> list[uuid.UUID]:
    """Companies that have opened the Secretarial module at least once.

    ``companies`` is the tenant list itself and carries no row-level security, so it is the
    only thing an unscoped session can enumerate. ``secretarial_settings`` *is* protected: asked
    with no tenant context it returns nothing, so this must ask it once per tenant. The
    earlier version selected from it directly, found no tenants under the real application
    role, and reported success -- every nightly step below silently did nothing. Found by
    running the job in ``tests/rls``; the ordinary integration schema has no policies, so it
    passed there.
    """
    opened: list[uuid.UUID] = []
    for company_id in (await db.execute(select(Company.id))).scalars().all():
        await set_company_context(db, company_id)
        has_settings = await db.scalar(
            select(SecretarialSettings.id).where(SecretarialSettings.company_id == company_id)
        )
        if has_settings is not None:
            opened.append(company_id)
    return opened


def _reminder_body(item: SecretarialComplianceItem, entity_name: str, days: int) -> str:
    """The client's email for one filing (always ahead of the due date; overdue rows go to staff only)."""
    when = "today" if days == 0 else f"in {days} day{'s' if days != 1 else ''}"
    lines = [
        f"{entity_name} — {item.title}",
        "",
        f"Due {when}, on {item.due_on.strftime('%d %B %Y')}.",
    ]
    if item.form_code:
        lines.append(f"Form: {item.form_code}")
    if item.act_section:
        lines.append(f"Under: {item.act_section}")
    lines += ["", f"Financial year {item.fy}.", "", "— OptiReach Secretarial"]
    return "\n".join(lines)


NO_ONE = (
    "No one to tell: no reminder address on the company, nobody assigned to the row or its task, "
    "and no one responsible on the practice roster"
)


async def _remind_tenant(db: AsyncSession, company_id: uuid.UUID, today: date) -> int:
    """One tenant's reminders. Returns the number of emails sent.

    The client gets one email per filing; each member of staff gets one digest listing every row
    that needs them today. Every row is then logged once against (row, lead time) with everyone
    it went to, so a re-run sends nothing and a row nobody could be told about is visible."""
    from app.core.config import get_settings
    from app.services.secretarial import reminders as reminders_service

    # The new reminders (docs/REMINDERS_AND_NOTIFICATIONS_PLAN.md §12) tell the firm's own people
    # in the app, by their own choices; this job keeps the client's email and the extra addresses.
    settings = get_settings()
    moved_to_app = settings.reminders_enabled and settings.reminders_replace_secretarial_staff_digest
    prefs = await reminders_service.preferences(db, company_id)
    due = await compliance_service.due_reminders(
        db, company_id, on=today, chase_days=prefs.overdue_chase_days
    )
    if not due:
        return 0

    entities: dict[uuid.UUID, SecretarialEntity | None] = {}
    digests: dict[str, reminders_service.Digest] = {}
    plans = []
    for item, offset in due:
        if item.entity_id not in entities:
            entities[item.entity_id] = await db.get(SecretarialEntity, item.entity_id)
        entity = entities[item.entity_id]
        entity_name = entity.entity_name if entity else ""
        people = await reminders_service.recipients_for(db, item, entity, prefs, overdue=offset < 0)
        client = [p for p in people if p.role == "client"]
        staff = [p for p in people if p.role != "client"]
        in_app = [p for p in staff if p.role != "extra"] if moved_to_app else []
        staff = [p for p in staff if p not in in_app]
        for person in staff:
            digest = digests.setdefault(
                person.email.lower(), reminders_service.Digest(person.email, person.name)
            )
            digest.add(item, entity_name, offset, person.role)
        plans.append((item, offset, entity_name, client, staff, in_app))

    sent = 0
    digest_error: dict[str, str | None] = {}
    for key, digest in digests.items():
        log = await send_document_email(
            db,
            company_id=company_id,
            to=[digest.email],
            subject=reminders_service.digest_subject(digest, today),
            body=reminders_service.digest_body(digest, today),
            reference_doctype="Secretarial Reminder Digest",
        )
        digest_error[key] = log.error_message if log.status != "Sent" else None
        if log.status == "Sent":
            sent += 1

    for item, offset, entity_name, client, staff, in_app in plans:
        delivered: list[str] = [p.email for p in in_app]
        failures: list[str] = []
        if client:
            to = [p.email for p in client]
            log = await send_document_email(
                db,
                company_id=company_id,
                to=to,
                subject=(f"{item.title} due {item.due_on.strftime('%d %b %Y')} — {entity_name}").strip(" —"),
                body=_reminder_body(item, entity_name, offset),
                reference_doctype="Secretarial Compliance Item",
                reference_id=item.id,
            )
            if log.status == "Sent":
                delivered += to
                sent += 1
            else:
                failures.append(f"{', '.join(to)}: {log.error_message}")
        for person in staff:
            error = digest_error.get(person.email.lower())
            if error:
                failures.append(f"{person.email}: {error}")
            else:
                delivered.append(person.email)
        everyone = [p.email for p in client + staff + in_app]
        if not everyone:
            await compliance_service.record_reminder(db, item, offset, [], error=NO_ONE)
        elif not delivered:
            await compliance_service.record_reminder(db, item, offset, everyone, error="; ".join(failures))
        else:
            await compliance_service.record_reminder(
                db, item, offset, everyone, partial="; ".join(failures) or None
            )
    return sent


async def process_secretarial_reminders(*, on_date: date | None = None) -> int:
    """Send every due reminder across all tenants. Returns the number of emails sent."""
    today = on_date or date.today()
    sent = 0

    async with async_session_factory() as db:
        tenants = await _tenants_with_module(db)

    for company_id in tenants:
        async with async_session_factory() as db:
            await set_company_context(db, company_id)
            try:
                await compliance_service.refresh_statuses(db, company_id, on=today)
                sent += await _remind_tenant(db, company_id, today)
                await db.commit()
            except Exception:  # noqa: BLE001 — one tenant's failure must not stop the rest
                await db.rollback()
                logger.exception("secretarial_reminders_failed", company_id=str(company_id))

    logger.info("secretarial_reminders_processed", sent=sent, tenants=len(tenants))
    return sent


async def refresh_practice_rosters(*, on_date: date | None = None) -> int:
    """Fill in delegated clients' counts, which cross a tenant boundary.

    Reads under the client's context, writes under the firm's — the only place in the
    module that touches two tenants, and the reason it lives in a job rather than a
    request handler.
    """
    today = on_date or date.today()
    updated = 0

    # An engagement is visible to its two parties and to nobody else, so an unscoped query
    # sees none. Ask as each firm in turn: every engagement has exactly one firm.
    engagements: list[Engagement] = []
    async with async_session_factory() as db:
        for firm_id in (await db.execute(select(Company.id))).scalars().all():
            await set_company_context(db, firm_id)
            engagements += list(
                (
                    await db.execute(
                        select(Engagement).where(
                            Engagement.firm_company_id == firm_id, Engagement.status == "active"
                        )
                    )
                )
                .scalars()
                .all()
            )

    for engagement in engagements:
        # 1. Read the client's numbers under the client's context.
        async with async_session_factory() as db:
            await set_company_context(db, engagement.client_company_id)
            from sqlalchemy import func

            row = (
                await db.execute(
                    select(
                        func.min(SecretarialComplianceItem.due_on),
                        func.count(),
                        func.count().filter(SecretarialComplianceItem.due_on < today),
                    ).where(
                        SecretarialComplianceItem.company_id == engagement.client_company_id,
                        SecretarialComplianceItem.entity_id == engagement.entity_id,
                        SecretarialComplianceItem.status.notin_(CLOSED_STATUSES),
                    )
                )
            ).one()
            next_due, open_count, overdue = row[0], int(row[1] or 0), int(row[2] or 0)

        # 2. Write them into the firm's roster under the firm's context.
        async with async_session_factory() as db:
            await set_company_context(db, engagement.firm_company_id)
            client_row = await db.scalar(
                select(PracticeClientIndex).where(
                    PracticeClientIndex.company_id == engagement.firm_company_id,
                    PracticeClientIndex.entity_id == engagement.entity_id,
                )
            )
            if client_row is None:
                continue
            client_row.next_due_on = next_due
            client_row.open_item_count = open_count
            client_row.overdue_count = overdue
            client_row.refreshed_at = datetime.now(UTC)
            await db.commit()
            updated += 1

    logger.info("secretarial_rosters_refreshed", updated=updated)
    return updated


async def sweep_circular_expiry() -> int:
    """Close out circulars whose response deadline has passed.

    A resolution that quietly stays "circulating" forever is worse than one marked
    expired: somebody eventually acts on it believing it is still live.
    """
    from app.services.secretarial import circular as circular_service

    closed = 0
    async with async_session_factory() as db:
        tenants = await _tenants_with_module(db)
    for company_id in tenants:
        async with async_session_factory() as db:
            await set_company_context(db, company_id)
            try:
                closed += await circular_service.sweep_expired(db, company_id)
            except Exception:  # noqa: BLE001 — one tenant must not stop the rest
                await db.rollback()
                logger.exception("secretarial_expiry_sweep_failed", company_id=str(company_id))
    logger.info("secretarial_circulars_expired", closed=closed)
    return closed


async def revoke_tokens_for_ceased_officers() -> int:
    """Withdraw portal links held by people who no longer hold office.

    An expiry date alone leaves a window: a director who resigned yesterday still has a
    working consent link until it lapses. This closes it the same night.
    """
    from app.models.secretarial import SecretarialAppointment, SecretarialPortalToken
    from app.services.secretarial import circulation as circulation_service

    revoked = 0
    async with async_session_factory() as db:
        tenants = await _tenants_with_module(db)

    for company_id in tenants:
        async with async_session_factory() as db:
            await set_company_context(db, company_id)
            try:
                live = (
                    await db.execute(
                        select(SecretarialPortalToken.person_id)
                        .where(
                            SecretarialPortalToken.company_id == company_id,
                            SecretarialPortalToken.revoked_at.is_(None),
                            SecretarialPortalToken.person_id.isnot(None),
                        )
                        .distinct()
                    )
                ).scalars().all()
                for person_id in live:
                    still_serving = await db.scalar(
                        select(SecretarialAppointment.id).where(
                            SecretarialAppointment.company_id == company_id,
                            SecretarialAppointment.person_id == person_id,
                            SecretarialAppointment.ceased_on.is_(None),
                        )
                    )
                    if still_serving is None:
                        revoked += await circulation_service.revoke_tokens_for_person(
                            db, person_id, company_id, "No longer holds office"
                        )
            except Exception:  # noqa: BLE001
                await db.rollback()
                logger.exception("secretarial_token_revocation_failed", company_id=str(company_id))

    logger.info("secretarial_tokens_revoked", revoked=revoked)
    return revoked


async def run_nightly(*, on_date: date | None = None) -> dict[str, int]:
    """Entry point registered with the scheduler."""
    sent = await process_secretarial_reminders(on_date=on_date)
    refreshed = await refresh_practice_rosters(on_date=on_date)
    expired = await sweep_circular_expiry()
    revoked = await revoke_tokens_for_ceased_officers()
    return {
        "reminders_sent": sent,
        "rosters_refreshed": refreshed,
        "circulars_expired": expired,
        "tokens_revoked": revoked,
    }
