"""The in-app alert list and the phones to push to (mobile app).

``notify`` is what the rest of the code calls to tell someone something; it writes the feed row
and, once a push provider is configured, would push it (``push.send`` does nothing today: choosing
Firebase / APNs and holding their credentials is a deployment decision, see the mobile guide B2).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import and_, func, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError, ValidationError
from app.core.logging import get_logger
from app.core.security import CurrentUser
from app.models.mobile import DeviceToken, Notification
from app.services.pagination import paginate

logger = get_logger(__name__)


async def register_device(
    db: AsyncSession, user: CurrentUser, *, token: str, platform: str, device_id: str | None, app_version: str | None
) -> DeviceToken:
    """Remember this phone for this person. A token that last belonged to someone else (a shared
    phone, another login) moves to whoever signs in on it now."""
    stmt = (
        pg_insert(DeviceToken)
        .values(user_id=user.id, token=token, platform=platform, device_id=device_id, app_version=app_version)
        .on_conflict_do_update(
            index_elements=[DeviceToken.token],
            set_={"user_id": user.id, "platform": platform, "device_id": device_id,
                  "app_version": app_version, "last_seen_at": func.now()},
        )
        .returning(DeviceToken)
    )
    row = (await db.execute(stmt)).scalar_one()
    await db.commit()
    return row


async def unregister_device(db: AsyncSession, user: CurrentUser, token: str) -> None:
    """Sign-out: stop pushing to this phone. Only the person it is registered to may remove it."""
    row = await db.scalar(select(DeviceToken).where(DeviceToken.token == token, DeviceToken.user_id == user.id))
    if row is not None:
        await db.delete(row)
        await db.commit()


async def notify(
    db: AsyncSession,
    *,
    company_id: uuid.UUID,
    user_ids: list[uuid.UUID],
    kind: str,
    title: str,
    body: str | None = None,
    reference_doctype: str | None = None,
    reference_id: uuid.UUID | None = None,
    data: dict[str, Any] | None = None,
    owner: uuid.UUID | None = None,
) -> list[Notification]:
    """One feed row per recipient (the caller commits). Never raises into a business flow."""
    rows = [
        Notification(
            company_id=company_id, user_id=uid, kind=kind, title=title[:200], body=body,
            reference_doctype=reference_doctype, reference_id=reference_id, data=data, owner=owner,
        )
        for uid in dict.fromkeys(user_ids)
    ]
    db.add_all(rows)
    await db.flush()
    from app.services import push  # noqa: PLC0415

    try:
        await push.send(db, rows)
    except Exception:  # noqa: BLE001
        logger.warning("push_failed", kind=kind)
    return rows


# --- reading my notifications (reminders plan §9.2) --------------------------------------------
#
# A person reads their own notifications in every company they belong to. The table is company-
# isolated; the ``own_notifications`` policy (migration 0154) also lets a session read and update the
# rows of the one user named in ``app.notify_user_id``. Companies the person has left are filtered
# out by membership, so their old rows stay hidden.

STATUSES = ("unread", "all", "resolved")


async def arm_personal(db: AsyncSession, user: CurrentUser) -> None:
    """Allow this transaction to see the signed-in person's own rows in all their companies."""
    await db.execute(text("SELECT set_config('app.notify_user_id', :u, true)"), {"u": str(user.id)})


async def my_companies(db: AsyncSession, user: CurrentUser) -> dict[uuid.UUID, str]:
    """Companies the person holds a role in now (plus the active one), with names."""
    from app.models.core import Company, UserRole  # noqa: PLC0415

    ids = set((await db.execute(select(UserRole.company_id).where(
        UserRole.user_id == user.id, UserRole.company_id.is_not(None)))).scalars())
    if user.company_id:
        ids.add(user.company_id)
    if not ids:
        return {}
    rows = (await db.execute(select(Company.id, Company.company_name).where(Company.id.in_(ids))
                             .order_by(Company.company_name))).all()
    return {cid: name for cid, name in rows}


def _visible(now: datetime):
    return or_(Notification.snoozed_until.is_(None), Notification.snoozed_until <= now)


def _unread(now: datetime):
    return and_(Notification.read_at.is_(None), Notification.resolved_at.is_(None), _visible(now))


async def _scope(db: AsyncSession, user: CurrentUser, *, all_companies: bool, company_id: uuid.UUID | None) -> list:
    """WHERE clauses for "my notifications" in the active company, another of mine, or all of mine."""
    if all_companies or user.company_id is None or (company_id and company_id != user.company_id):
        await arm_personal(db, user)
        companies = await my_companies(db, user)
        if company_id is not None:
            if company_id not in companies:
                raise NotFoundError("Company not found")
            ids = [company_id]
        else:
            ids = list(companies)
        return [Notification.user_id == user.id, Notification.company_id.in_(ids)]
    if user.company_id is None:
        raise ValidationError("An active company is required")
    return [Notification.company_id == user.company_id, Notification.user_id == user.id]


async def list_for(
    db: AsyncSession, user: CurrentUser, *, page: int, page_size: int, unread_only: bool = False,
    status: str = "all", category: str | None = None, all_companies: bool = False,
    company_id: uuid.UUID | None = None,
) -> tuple[list[Notification], int, int]:
    now = datetime.now(UTC)
    where = await _scope(db, user, all_companies=all_companies, company_id=company_id)
    stmt = select(Notification).where(*where)
    if unread_only or status == "unread":
        stmt = stmt.where(_unread(now))
    elif status == "resolved":
        stmt = stmt.where(Notification.resolved_at.is_not(None))
    else:
        stmt = stmt.where(_visible(now))
    if category:
        stmt = stmt.where(Notification.category == category)
    rows, total = await paginate(
        db, stmt.order_by(Notification.updated_at.desc(), Notification.creation.desc(), Notification.id),
        page, page_size,
    )
    unread = await unread_count(db, user, all_companies=all_companies, company_id=company_id)
    return rows, total, unread


async def unread_count(
    db: AsyncSession, user: CurrentUser, *, all_companies: bool = False, company_id: uuid.UUID | None = None
) -> int:
    where = await _scope(db, user, all_companies=all_companies, company_id=company_id)
    return (await db.execute(
        select(func.count()).select_from(Notification).where(*where, _unread(datetime.now(UTC)))
    )).scalar_one()


async def counts_by_company(db: AsyncSession, user: CurrentUser) -> list[dict]:
    """Unread per company, for the company filter and the badge across companies."""
    await arm_personal(db, user)
    companies = await my_companies(db, user)
    counts: dict = {}
    if companies:
        counts = dict((await db.execute(
            select(Notification.company_id, func.count()).where(
                Notification.user_id == user.id, Notification.company_id.in_(list(companies)),
                _unread(datetime.now(UTC)),
            ).group_by(Notification.company_id)
        )).all())
    return [{"company_id": cid, "company_name": name, "unread_count": int(counts.get(cid, 0)),
             "active": cid == user.company_id} for cid, name in companies.items()]


async def get_mine(db: AsyncSession, user: CurrentUser, notification_id: uuid.UUID) -> Notification:
    """One of my notifications in any of my companies; 404 otherwise."""
    await arm_personal(db, user)
    row = await db.scalar(select(Notification).where(Notification.id == notification_id,
                                                     Notification.user_id == user.id))
    if row is None or row.company_id not in await my_companies(db, user):
        raise NotFoundError("Notification not found")
    return row


async def _commit_mine(db: AsyncSession, user: CurrentUser) -> None:
    """Commit, then re-arm: the personal setting lives for one transaction, and a caller may
    read the row again (``expire_on_commit`` is off, but a refresh would need it)."""
    await db.commit()
    await arm_personal(db, user)


async def mark_read(db: AsyncSession, user: CurrentUser, notification_id: uuid.UUID) -> Notification:
    row = await get_mine(db, user, notification_id)
    if row.read_at is None:
        row.read_at = datetime.now(UTC)
        await _commit_mine(db, user)
    return row


async def mark_unread(db: AsyncSession, user: CurrentUser, notification_id: uuid.UUID) -> Notification:
    row = await get_mine(db, user, notification_id)
    row.read_at = None
    row.snoozed_until = None
    await _commit_mine(db, user)
    return row


async def mark_all_read(
    db: AsyncSession, user: CurrentUser, *, company_id: uuid.UUID | None = None, all_companies: bool = False,
    category: str | None = None,
) -> int:
    where = await _scope(db, user, all_companies=all_companies, company_id=company_id)
    if category:
        where.append(Notification.category == category)
    res = await db.execute(
        update(Notification).where(*where, Notification.read_at.is_(None)).values(read_at=datetime.now(UTC))
    )
    await db.commit()
    return res.rowcount or 0


SNOOZE_PRESETS = ("later_today", "tomorrow", "next_week")


def snooze_until(preset: str, tz_name: str | None, now: datetime) -> datetime:
    """later_today: in 3 hours; tomorrow: 09:00 tomorrow; next_week: 09:00 next Monday (their time)."""
    from datetime import time as dtime  # noqa: PLC0415
    from datetime import timedelta  # noqa: PLC0415
    from zoneinfo import ZoneInfo  # noqa: PLC0415

    try:
        tz = ZoneInfo(tz_name or "Asia/Kolkata")
    except Exception:  # noqa: BLE001
        tz = ZoneInfo("Asia/Kolkata")
    local = now.astimezone(tz)
    if preset == "later_today":
        return now + timedelta(hours=3)
    if preset == "tomorrow":
        return datetime.combine(local.date() + timedelta(days=1), dtime(9, 0), tz).astimezone(UTC)
    if preset == "next_week":
        return datetime.combine(local.date() + timedelta(days=7 - local.weekday()), dtime(9, 0), tz).astimezone(UTC)
    raise ValidationError("Choose later_today, tomorrow or next_week, or give a time", field="preset")


async def snooze(
    db: AsyncSession, user: CurrentUser, notification_id: uuid.UUID, *, until: datetime | None, preset: str | None
) -> Notification:
    """Hide it until then; it comes back unread (``app.jobs.reminders.wake_snoozed``)."""
    from app.models.core import User  # noqa: PLC0415

    row = await get_mine(db, user, notification_id)
    now = datetime.now(UTC)
    if until is None:
        me = await db.get(User, user.id)
        until = snooze_until(preset or "", me.time_zone if me else None, now)
    if until.tzinfo is None:
        until = until.replace(tzinfo=UTC)
    if until <= now:
        raise ValidationError("Pick a time in the future", field="until")
    row.snoozed_until = until
    row.read_at = None
    await _commit_mine(db, user)
    return row


async def mute(
    db: AsyncSession, user: CurrentUser, notification_id: uuid.UUID, *, this_type_only: bool,
    until: datetime | None,
) -> Notification:
    """Stop reminding me about this record (or the records of a bundle): no more stages."""
    from app.models.reminders import ReminderMute  # noqa: PLC0415

    row = await get_mine(db, user, notification_id)
    if not row.record_key:
        raise ValidationError("This is a one-off notification; there is nothing more to stop", field="id")
    keys = [row.record_key]
    if row.record_key.startswith("group:"):
        keys = [i.get("record_key") for i in (row.data or {}).get("items", []) if i.get("record_key")]
    for key in keys:
        db.add(ReminderMute(user_id=user.id, company_id=row.company_id, kind="mute",
                            type_key=row.kind if this_type_only else None, record_key=key[:200], until=until,
                            label=row.title[:200], notification_id=row.id))
    now = datetime.now(UTC)
    row.read_at = row.read_at or now
    row.resolved_at = row.resolved_at or now
    row.resolved_reason = row.resolved_reason or "You stopped these reminders"
    await _commit_mine(db, user)
    return row


async def group_items(db: AsyncSession, user: CurrentUser, notification_id: uuid.UUID) -> tuple[Notification, list[dict]]:
    row = await get_mine(db, user, notification_id)
    return row, list((row.data or {}).get("items") or [])
