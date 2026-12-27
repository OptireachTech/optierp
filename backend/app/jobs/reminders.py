"""Reminder jobs (docs/REMINDERS_AND_NOTIFICATIONS_PLAN.md §8.6).

| Job            | When              | Does                                                            |
|----------------|-------------------|-----------------------------------------------------------------|
| ``run_daily``  | 07:00 IST         | finders → stages → people → notifications and emails; chasers   |
| ``wake_snoozed`` | every 5 minutes | snoozed notifications whose time came are unread again           |
| ``send_digests`` | every 15 minutes| the daily summary email, at each person's own time              |
| ``run_weekly`` | Monday 08:00 IST  | "reminders that reached nobody" to owners                       |
| ``cleanup``    | 03:45 IST         | old read / resolved notifications and the old delivery log      |

Each runs per company with that company's context set, so row-level security holds; one company's
failure never stops the rest. A Postgres advisory lock keeps two copies of the server from running
the same job at once; the delivery log's unique key is the second guard.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import and_, delete, func, or_, select, text, update

from app.core.config import get_settings
from app.core.database import async_session_factory, set_company_context
from app.core.logging import get_logger
from app.models.core import Company, User
from app.models.mobile import Notification
from app.models.reminders import ReminderDelivery, ReminderMute, ReminderUserSettings
from app.services.reminders import catalogue as cat
from app.services.reminders import requests as request_chasers
from app.services.reminders.engine import Due, Outcome, deliver, record_delivery, resolve_missing
from app.services.reminders.finders import FINDERS, FinderRun, global_consent_dues
from app.services.reminders.people import company_settings, load_context

logger = get_logger(__name__)

IST = ZoneInfo("Asia/Kolkata")
_LOCKS = {"daily": 7_310_001, "wake": 7_310_002, "digest": 7_310_003, "weekly": 7_310_004, "cleanup": 7_310_005}


def today_ist() -> date:
    return datetime.now(IST).date()


@asynccontextmanager
async def _job_lock(name: str) -> AsyncIterator[bool]:
    """A session-level advisory lock held for the job's length; False when another copy has it."""
    async with async_session_factory() as db:
        got = bool(await db.scalar(text("SELECT pg_try_advisory_lock(:k)"), {"k": _LOCKS[name]}))
        try:
            yield got
        finally:
            if got:
                await db.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": _LOCKS[name]})
                await db.commit()


async def _companies() -> list[tuple[uuid.UUID, str]]:
    async with async_session_factory() as db:
        return [(cid, name) for cid, name in (await db.execute(select(Company.id, Company.company_name))).all()]


async def _live_keys(db, company_id: uuid.UUID, type_key: str) -> set[str]:
    return set((await db.execute(select(Notification.record_key).where(
        Notification.company_id == company_id, Notification.kind == type_key,
        Notification.resolved_at.is_(None), Notification.record_key.is_not(None),
    ))).scalars())


# --- the daily run ---------------------------------------------------------------------------------


async def run_company(company_id: uuid.UUID, today: date, *, extra: dict[str, list[Due]] | None = None) -> Outcome:
    """Every finder for one company: resolve what closed, deliver what is due. Commits."""
    total = Outcome()
    async with async_session_factory() as db:
        await set_company_context(db, company_id)
        company = await db.get(Company, company_id)
        if company is None:
            return total
        ctx = await load_context(db, company_id, company.company_name)
        run = FinderRun(db, company, ctx, today)
        for type_key, spec in FINDERS.items():
            rtype = cat.get(type_key)
            if rtype is None:
                continue
            try:
                async with db.begin_nested():
                    dues = await spec.find(run)
                    dues += (extra or {}).get(type_key, [])
                    open_keys = {d.record_key for d in dues}
                    gone = {k for k in await _live_keys(db, company_id, type_key) if k not in open_keys}
                    reasons = await spec.closed(run, gone) if (spec.closed and gone) else {}
                    await resolve_missing(db, company_id, type_key, open_keys, reasons,
                                          default_reason=spec.default_reason)
                    if ctx.members:
                        total.add(await deliver(db, ctx, rtype, dues, today=today))
            except Exception:  # noqa: BLE001 - one type's failure must not stop the others
                logger.exception("reminders.finder_failed", type_key=type_key, company_id=str(company_id))
        try:
            async with db.begin_nested():
                settings = await company_settings(db, company_id)
                sent, silent = await request_chasers.run_for_company(
                    db, company_id, settings.request_schedule if settings else {}, today)
                await resolve_missing(db, company_id, "requests.client_silent", {d.record_key for d in silent},
                                      default_reason="The client answered, or the list was closed")
                if ctx.members:
                    total.add(await deliver(db, ctx, cat.BY_KEY["requests.client_silent"], silent, today=today))
                await resolve_missing(db, company_id, "requests.client_responded",
                                      await _lists_with_answers(db, company_id), default_reason="Reviewed")
        except Exception:  # noqa: BLE001
            logger.exception("reminders.client_requests_failed", company_id=str(company_id))
        await db.commit()
    return total


async def _lists_with_answers(db, company_id: uuid.UUID) -> set[str]:
    """Request lists that still have answers waiting for review."""
    from app.models.secretarial import SecretarialClientRequestItem  # noqa: PLC0415

    ids = (await db.execute(select(SecretarialClientRequestItem.request_id).where(
        SecretarialClientRequestItem.company_id == company_id,
        SecretarialClientRequestItem.status == "received").distinct())).scalars().all()
    return {f"Client Request:{i}" for i in ids}


async def run_daily(*, on_date: date | None = None) -> Outcome:
    """07:00 IST: every company's reminders for the day."""
    total = Outcome()
    if not get_settings().reminders_enabled:
        return total
    today = on_date or today_ist()
    async with _job_lock("daily") as got:
        if not got:
            logger.info("reminders.daily_locked")
            return total
        try:
            async with async_session_factory() as db:
                consent = await global_consent_dues(db, today)
        except Exception:  # noqa: BLE001
            logger.exception("reminders.consent_prepass_failed")
            consent = {}
        for company_id, _name in await _companies():
            try:
                extra = {"access.consent_waiting": consent.get(company_id, [])}
                total.add(await run_company(company_id, today, extra=extra))
            except Exception:  # noqa: BLE001 - one company's failure must not stop the rest
                logger.exception("reminders.company_failed", company_id=str(company_id))
    logger.info("reminders.daily_done", notified=total.notified, emailed=total.emailed, nobody=total.nobody,
                skipped=total.skipped)
    return total


# --- snoozes ---------------------------------------------------------------------------------------


async def wake_snoozed() -> int:
    """Every 5 minutes: a snooze whose time came makes the notification unread and new again."""
    woken = 0
    if not get_settings().reminders_enabled:
        return woken
    async with _job_lock("wake") as got:
        if not got:
            return woken
        now = datetime.now(UTC)
        for company_id, _name in await _companies():
            try:
                async with async_session_factory() as db:
                    await set_company_context(db, company_id)
                    res = await db.execute(update(Notification).where(
                        Notification.company_id == company_id, Notification.snoozed_until.is_not(None),
                        Notification.snoozed_until <= now,
                    ).values(snoozed_until=None, read_at=None, updated_at=now))
                    await db.commit()
                    woken += res.rowcount or 0
            except Exception:  # noqa: BLE001
                logger.exception("reminders.wake_failed", company_id=str(company_id))
    return woken


# --- the daily summary email -----------------------------------------------------------------------


def _due_for_digest(row: ReminderUserSettings | None, tz_name: str | None, now: datetime) -> bool:
    """Is it past this person's summary time today, and not yet sent today (their time)?"""
    try:
        tz = ZoneInfo(tz_name or "Asia/Kolkata")
    except Exception:  # noqa: BLE001
        tz = IST
    local = now.astimezone(tz)
    hh, mm = (row.digest_time if row and row.digest_time else "09:00").split(":")[:2]
    if local.time() < time(int(hh), int(mm)):
        return False
    if row and row.last_digest_at and row.last_digest_at.astimezone(tz).date() >= local.date():
        return False
    return True


async def _member_companies(db, user_id: uuid.UUID) -> list[uuid.UUID]:
    from app.models.core import UserRole  # noqa: PLC0415

    return list((await db.execute(select(UserRole.company_id).where(
        UserRole.user_id == user_id, UserRole.company_id.is_not(None)).distinct())).scalars())


async def digest_for(user: User, row: ReminderUserSettings | None, now: datetime) -> int:
    """Build and send one person's summary; 1 if an email went."""
    from app.services.email import send_document_email  # noqa: PLC0415
    from app.services.reminders.engine import _web_url  # noqa: PLC0415
    from app.services.reminders.stages import due_label  # noqa: PLC0415

    since = row.last_digest_at if row and row.last_digest_at else now - timedelta(days=1)
    tz_name = user.time_zone or "Asia/Kolkata"
    try:
        today = now.astimezone(ZoneInfo(tz_name)).date()
    except Exception:  # noqa: BLE001
        today = now.astimezone(IST).date()
    async with async_session_factory() as db:
        companies = await _member_companies(db, user.id)
        if not companies:
            return 0
        names = dict((await db.execute(select(Company.id, Company.company_name).where(Company.id.in_(companies)))).all())
        by_company: dict[uuid.UUID, list[Notification]] = defaultdict(list)
        new_since = False
        for company_id in companies:
            await set_company_context(db, company_id)
            rows = (await db.execute(select(Notification).where(
                Notification.company_id == company_id, Notification.user_id == user.id,
                Notification.email_mode == "digest", Notification.read_at.is_(None),
                Notification.resolved_at.is_(None),
                or_(Notification.snoozed_until.is_(None), Notification.snoozed_until <= now),
            ).order_by(Notification.due_on.asc().nulls_last(), Notification.updated_at.desc()).limit(50))).scalars().all()
            if rows:
                by_company[company_id] = list(rows)
                new_since = new_since or any(r.updated_at and r.updated_at > since for r in rows)
        if not by_company or not new_since:
            return 0
        count = sum(len(v) for v in by_company.values())
        lines = [f"Hello {user.first_name},", "", f"{count} thing{'s' if count != 1 else ''} need{'s' if count == 1 else ''} "
                 "your attention:", ""]
        for company_id, rows in by_company.items():
            if len(by_company) > 1:
                lines += [names.get(company_id, ""), ""]
            for n in rows:
                chip = due_label(n.due_on, today)
                lines.append(f"• {n.title}" + (f" ({chip})" if chip else ""))
            lines.append("")
        lines += [f"See them all: {_web_url('/notifications')}",
                  f"Change what you get, or the time of this email: {_web_url('/notifications/settings')}", "",
                  "— OptiERP"]
        first = next(iter(by_company))
        await set_company_context(db, first)
        log = await send_document_email(
            db, company_id=first, to=[user.email], subject=f"Your OptiERP summary: {count} to look at",
            body="\n".join(lines), reference_doctype="Reminder Digest", user_id=user.id,
        )
        for company_id in by_company:
            await set_company_context(db, company_id)
            await record_delivery(
                db, company_id=company_id, today=today, type_key="digest", record_key=f"digest:{user.id}",
                stage=f"day:{today.isoformat()}", recipient=f"user:{user.id}", channel="email",
                status="sent" if log.status == "Sent" else "failed", user_id=user.id, reason=log.error_message,
                email_log_id=log.id,
            )
        await set_company_context(db, None)
        await db.execute(
            update(ReminderUserSettings).where(ReminderUserSettings.user_id == user.id).values(last_digest_at=now))
        if row is None:
            from sqlalchemy.dialects.postgresql import insert as pg_insert  # noqa: PLC0415

            await db.execute(pg_insert(ReminderUserSettings).values(user_id=user.id, last_digest_at=now)
                             .on_conflict_do_update(index_elements=["user_id"], set_={"last_digest_at": now}))
        await db.commit()
        return 1 if log.status == "Sent" else 0


async def send_digests(*, now: datetime | None = None) -> int:
    """Every 15 minutes: the summary email for everyone whose time has come."""
    sent = 0
    if not get_settings().reminders_enabled:
        return sent
    now = now or datetime.now(UTC)
    async with _job_lock("digest") as got:
        if not got:
            return sent
        async with async_session_factory() as db:
            users = (await db.execute(select(User).where(User.is_active.is_(True)))).scalars().all()
            settings = {r.user_id: r for r in (await db.execute(select(ReminderUserSettings))).scalars()}
        for user in users:
            row = settings.get(user.id)
            if row is not None and not row.digest_enabled:
                continue
            if row is not None and row.paused_until and row.paused_until >= now.date():
                continue
            if not _due_for_digest(row, user.time_zone, now):
                continue
            try:
                sent += await digest_for(user, row, now)
            except Exception:  # noqa: BLE001
                logger.exception("reminders.digest_failed", user_id=str(user.id))
    return sent


# --- weekly ----------------------------------------------------------------------------------------


async def run_weekly(*, on_date: date | None = None) -> int:
    """Monday: tell owners which reminders reached nobody last week (§8.4, "a gap does not stay silent")."""
    told = 0
    if not get_settings().reminders_enabled:
        return told
    today = on_date or today_ist()
    rtype = cat.BY_KEY["account.reminders_nobody"]
    async with _job_lock("weekly") as got:
        if not got:
            return told
        for company_id, name in await _companies():
            try:
                async with async_session_factory() as db:
                    await set_company_context(db, company_id)
                    rows = (await db.execute(select(ReminderDelivery.type_key, func.count(func.distinct(
                        ReminderDelivery.record_key))).where(
                        ReminderDelivery.company_id == company_id, ReminderDelivery.status == "nobody",
                        ReminderDelivery.sent_on >= today - timedelta(days=7),
                    ).group_by(ReminderDelivery.type_key))).all()
                    if not rows:
                        continue
                    parts = [f"{(cat.get(k).label if cat.get(k) else k)}: {n}" for k, n in rows]
                    week = today.isocalendar()
                    due = Due(
                        rtype.key, f"nobody:{week.year}-W{week.week:02d}",
                        title=f"{sum(n for _, n in rows)} reminders last week reached nobody in {name}"[:200],
                        body="; ".join(parts) + ". Choose who gets them in Company settings → Reminders.",
                        stage="week", link={"screen": "reminder_settings", "id": "company",
                                            "web_path": "/settings/reminders"},
                    )
                    ctx = await load_context(db, company_id, name)
                    out = await deliver(db, ctx, rtype, [due], today=today, bundle=False, record_nobody=False)
                    await db.commit()
                    told += out.notified
            except Exception:  # noqa: BLE001
                logger.exception("reminders.weekly_failed", company_id=str(company_id))
    return told


# --- cleanup ---------------------------------------------------------------------------------------


async def cleanup(*, now: datetime | None = None) -> int:
    """Read or resolved notifications older than 90 days, the delivery log older than a year, and
    expired mutes."""
    removed = 0
    now = now or datetime.now(UTC)
    async with _job_lock("cleanup") as got:
        if not got:
            return removed
        for company_id, _name in await _companies():
            try:
                async with async_session_factory() as db:
                    await set_company_context(db, company_id)
                    res = await db.execute(delete(Notification).where(
                        Notification.company_id == company_id, Notification.updated_at < now - timedelta(days=90),
                        or_(Notification.read_at.is_not(None), Notification.resolved_at.is_not(None)),
                    ))
                    removed += res.rowcount or 0
                    await db.execute(delete(ReminderDelivery).where(
                        ReminderDelivery.company_id == company_id,
                        ReminderDelivery.sent_on < (now - timedelta(days=365)).date(),
                    ))
                    await db.commit()
            except Exception:  # noqa: BLE001
                logger.exception("reminders.cleanup_failed", company_id=str(company_id))
        async with async_session_factory() as db:
            await db.execute(delete(ReminderMute).where(and_(ReminderMute.until.is_not(None), ReminderMute.until < now)))
            await db.commit()
    return removed
