"""The in-app alert list and the phones to push to (mobile app).

``notify`` is what the rest of the code calls to tell someone something; it writes the feed row
and, once a push provider is configured, would push it (``push.send`` does nothing today: choosing
Firebase / APNs and holding their credentials is a deployment decision, see the mobile guide B2).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select, update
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


def _mine(user: CurrentUser):
    return (Notification.company_id == user.company_id, Notification.user_id == user.id)


async def list_for(
    db: AsyncSession, user: CurrentUser, *, page: int, page_size: int, unread_only: bool
) -> tuple[list[Notification], int, int]:
    if user.company_id is None:
        raise ValidationError("An active company is required")
    stmt = select(Notification).where(*_mine(user))
    if unread_only:
        stmt = stmt.where(Notification.read_at.is_(None))
    rows, total = await paginate(db, stmt.order_by(Notification.creation.desc(), Notification.id), page, page_size)
    return rows, total, await unread_count(db, user)


async def unread_count(db: AsyncSession, user: CurrentUser) -> int:
    return (
        await db.execute(
            select(func.count()).select_from(Notification).where(*_mine(user), Notification.read_at.is_(None))
        )
    ).scalar_one()


async def mark_read(db: AsyncSession, user: CurrentUser, notification_id: uuid.UUID) -> Notification:
    row = await db.scalar(select(Notification).where(Notification.id == notification_id, *_mine(user)))
    if row is None:
        raise NotFoundError("Notification not found")
    if row.read_at is None:
        row.read_at = datetime.now(UTC)
        await db.commit()
    return row


async def mark_all_read(db: AsyncSession, user: CurrentUser) -> int:
    res = await db.execute(
        update(Notification).where(*_mine(user), Notification.read_at.is_(None)).values(read_at=datetime.now(UTC))
    )
    await db.commit()
    return res.rowcount or 0
