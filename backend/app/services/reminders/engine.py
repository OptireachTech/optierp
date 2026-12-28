"""The path of one reminder (docs/REMINDERS_AND_NOTIFICATIONS_PLAN.md §8.1–8.4).

    finder ("what is due today?") → stage → recipients (the four checks of §6.1)
      → delivery log (already sent this stage to this person on this channel? skip)
      → notification row (one live row per person + type + record)
      → email now, or in the daily summary · WhatsApp / push: "switched off" in the log

Alerts (events) take the same path from "recipients" on, through ``alerts.emit``.

Everything here runs inside one company's context (row-level security), in the session the caller
gives. Callers commit.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, date, datetime

from sqlalchemy import and_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.logging import get_logger
from app.models.mobile import Notification
from app.models.reminders import ReminderDelivery
from app.services.reminders import catalogue as cat
from app.services.reminders import channels as ch
from app.services.reminders.channels import push as push_channel
from app.services.reminders.channels import whatsapp as whatsapp_channel
from app.services.reminders.people import Member, PersonContext, Setting, may_receive
from app.services.reminders.stages import due_label, stage_for

logger = get_logger(__name__)

BUNDLE_AT = 3  # same type, same run, this many new records for one person → one bundled row


@dataclass
class Due:
    """One thing a finder or an event says needs someone."""

    type_key: str
    record_key: str  # "Sales Invoice:<uuid>", "GSTR3B:2026-11"...
    title: str
    body: str | None = None
    due_on: date | None = None
    stage: str | None = None  # fixed (alerts, daily items); None: from the person's timing
    link: dict | None = None  # {screen, id, web_path}; company_id is added
    reference_doctype: str | None = None
    reference_id: uuid.UUID | None = None
    data: dict | None = None
    mine: set[uuid.UUID] = field(default_factory=set)  # raised it / assigned to it
    only_users: set[uuid.UUID] | None = None  # NEEDS_TARGET: just these people
    exclude_users: set[uuid.UUID] = field(default_factory=set)
    own_area: str | None = None  # selling | buying: "own documents only" members see only their own
    record_owner: uuid.UUID | None = None
    line: str | None = None  # one line in a bundle or the daily summary
    priority: str | None = None
    actions: list[str] | None = None


@dataclass
class Outcome:
    notified: int = 0
    emailed: int = 0
    nobody: int = 0
    skipped: int = 0

    def add(self, other: Outcome) -> None:
        self.notified += other.notified
        self.emailed += other.emailed
        self.nobody += other.nobody
        self.skipped += other.skipped


@dataclass
class Planned:
    member: Member
    due: Due
    stage: str
    setting: Setting
    why: str


def why_text(member: Member, rtype: cat.ReminderType, setting: Setting, company_name: str) -> str:
    """What "Why am I getting this?" shows (§7.3)."""
    roles = sorted(r for r in member.roles if r != "System Manager")
    who = "an owner" if member.is_owner else (", ".join(roles) or "a member")
    if setting.locked and setting.locked_reason:
        rule = setting.locked_reason
    elif rtype.scope:
        rule = f"'{rtype.label}' is on for {'records you raised or are assigned to' if setting.scope == 'mine' else 'everything you can see'}"
    else:
        rule = f"'{rtype.label}' is on"
    source = {"role_default": " (the default for your role)", "all_companies": " (your setting for all companies)",
              "this_company": f" (your setting for {company_name})"}.get(setting.source, "")
    return f"You are {who} in {company_name}, and {rule}{source}."


def plan(
    ctx: PersonContext, rtype: cat.ReminderType, dues: list[Due], today: date, now: datetime
) -> tuple[list[Planned], list[Due]]:
    """The four checks of §6.1 for every due record. Returns what to deliver and the records that
    reached nobody (no one may or wants to receive them)."""
    eligible = [m for m in ctx.members if may_receive(m, rtype)]
    planned: list[Planned] = []
    nobody: list[Due] = []
    for due in dues:
        reached = False
        for member in eligible:
            if due.only_users is not None and member.user_id not in due.only_users:
                continue
            if member.user_id in due.exclude_users:
                continue
            setting = ctx.setting(member, rtype)
            if not setting.enabled:
                continue
            if rtype.scope and setting.scope == "mine" and member.user_id not in due.mine:
                continue
            if due.own_area and due.own_area in member.own_areas and due.record_owner != member.user_id:
                continue
            stage = due.stage or stage_for(
                due.due_on, today, before_days=setting.before_days, after_days=setting.after_days,
                repeat_every=setting.repeat_every_days, max_sends=rtype.max_sends,
            )
            if stage is None:
                continue
            reached = True
            if ctx.muted(member.user_id, rtype.key, due.record_key, now):
                continue
            planned.append(Planned(member, due, stage, setting, why_text(member, rtype, setting, ctx.company_name)))
        if not reached and due.only_users is None and _default_stage(rtype, due, today):
            nobody.append(due)
    return planned, nobody


def _default_stage(rtype: cat.ReminderType, due: Due, today: date) -> str | None:
    if due.stage:
        return due.stage
    return stage_for(due.due_on, today, before_days=list(rtype.before_default), after_days=list(rtype.after_default),
                     repeat_every=rtype.repeat_default, max_sends=rtype.max_sends)


async def _already(
    db: AsyncSession, company_id: uuid.UUID, type_key: str, keys: set[tuple[str, str, str]]
) -> set[tuple[str, str, str]]:
    """Which (record, stage, recipient) already went in-app."""
    if not keys:
        return set()
    records = {k[0] for k in keys}
    rows = (
        await db.execute(
            select(ReminderDelivery.record_key, ReminderDelivery.stage, ReminderDelivery.recipient).where(
                ReminderDelivery.company_id == company_id,
                ReminderDelivery.type_key == type_key,
                ReminderDelivery.channel == "in_app",
                ReminderDelivery.record_key.in_(records),
            )
        )
    ).all()
    return {tuple(r) for r in rows} & keys


async def record_delivery(
    db: AsyncSession,
    *,
    company_id: uuid.UUID,
    today: date,
    type_key: str,
    record_key: str,
    stage: str,
    recipient: str,
    channel: str,
    status: str,
    user_id: uuid.UUID | None = None,
    reason: str | None = None,
    notification_id: uuid.UUID | None = None,
    email_log_id: uuid.UUID | None = None,
) -> bool:
    """Write one delivery row; False when that exact delivery is already logged."""
    stmt = (
        pg_insert(ReminderDelivery)
        .values(
            company_id=company_id, sent_on=today, type_key=type_key, record_key=record_key[:200], stage=stage[:40],
            recipient=recipient[:200], recipient_user_id=user_id, channel=channel, status=status,
            reason=reason, notification_id=notification_id, email_log_id=email_log_id,
        )
        .on_conflict_do_nothing(constraint="uq_reminder_delivery")
        .returning(ReminderDelivery.id)
    )
    return (await db.execute(stmt)).scalar_one_or_none() is not None


async def upsert_notification(
    db: AsyncSession,
    *,
    company_id: uuid.UUID,
    user_id: uuid.UUID,
    rtype: cat.ReminderType,
    record_key: str | None,
    title: str,
    body: str | None,
    link: dict | None,
    due_on: date | None,
    stage: str | None,
    why: str | None,
    data: dict | None,
    reference_doctype: str | None,
    reference_id: uuid.UUID | None,
    email_mode: str | None,
    priority: str | None = None,
    actions: list[str] | None = None,
    group_count: int | None = None,
) -> uuid.UUID:
    """One live row per person + type + record: a later stage rewrites it, moves it to the top and
    makes it unread again (§8.2). Without a record key it is a new one-off row."""
    now = datetime.now(UTC)
    values = dict(
        company_id=company_id, user_id=user_id, kind=rtype.key, category=rtype.category,
        priority=priority or rtype.priority, title=title[:200], body=body, link=link,
        actions=list(actions or rtype.actions), record_key=record_key, due_on=due_on, stage=stage, why=why,
        data=data, reference_doctype=reference_doctype, reference_id=reference_id, email_mode=email_mode,
        group_count=group_count, updated_at=now, read_at=None, resolved_at=None, resolved_reason=None,
        snoozed_until=None,
    )
    stmt = pg_insert(Notification).values(**values)
    if record_key is not None:
        stmt = stmt.on_conflict_do_update(
            index_elements=["company_id", "user_id", "kind", "record_key"],
            index_where=Notification.record_key.is_not(None),
            set_={k: stmt.excluded[k] for k in values if k not in ("company_id", "user_id", "kind", "record_key")},
        )
    return (await db.execute(stmt.returning(Notification.id))).scalar_one()


def _web_url(path: str | None) -> str:
    base = get_settings().public_base_url.rstrip("/")
    return f"{base}{path or '/notifications'}"


async def _send_email(
    db: AsyncSession, company_id: uuid.UUID, member: Member, subject: str, lines: list[str], why: str | None,
    reference_doctype: str | None, reference_id: uuid.UUID | None,
):
    from app.services.email import send_document_email  # noqa: PLC0415

    body = "\n".join(
        [
            f"Hello {member.name},",
            "",
            *lines,
            "",
            *( [f"Why you got this: {why}"] if why else []),
            f"Change what you get: {_web_url('/notifications/settings')}",
            "",
            "— OptiERP",
        ]
    )
    return await send_document_email(
        db, company_id=company_id, to=[member.email], subject=subject[:300], body=body,
        reference_doctype=reference_doctype or "Reminder", reference_id=reference_id,
    )


async def _other_channels(
    db: AsyncSession, ctx: PersonContext, p: Planned, rtype: cat.ReminderType, notification_id: uuid.UUID,
    today: date, record_key: str,
) -> None:
    """WhatsApp and push: chosen by the person, but switched off during development, so the log
    says so instead of the message silently going nowhere."""
    for key, sender in (("whatsapp", whatsapp_channel), ("push", push_channel)):
        if p.setting.mode(key) == "off" or key not in ch.enabled_keys():
            if p.setting.mode(key) != "off" and key == "whatsapp":
                await record_delivery(
                    db, company_id=ctx.company_id, today=today, type_key=rtype.key, record_key=record_key,
                    stage=p.stage, recipient=f"user:{p.member.user_id}", channel=key, status="skipped",
                    user_id=p.member.user_id, reason="channel off", notification_id=notification_id,
                )
            continue
        if key == "whatsapp":
            # The person's number is not looked up yet. When it is, use otp.trusted_number(user): a
            # number confirmed in development simulation must never receive real messages.
            result = await sender.send(number=None, type_key=rtype.key, values=[])
        else:
            result = await sender.send(user_id=p.member.user_id, notification=notification_id)
        await record_delivery(
            db, company_id=ctx.company_id, today=today, type_key=rtype.key, record_key=record_key, stage=p.stage,
            recipient=f"user:{p.member.user_id}", channel=key, status=result.status, user_id=p.member.user_id,
            reason=result.reason, notification_id=notification_id,
        )


async def _deliver_one(
    db: AsyncSession, ctx: PersonContext, rtype: cat.ReminderType, p: Planned, today: date, now: datetime
) -> Outcome:
    out = Outcome()
    due = p.due
    recipient = f"user:{p.member.user_id}"
    link = {**(due.link or {}), "company_id": str(ctx.company_id)}
    email_mode = p.setting.mode("email")
    paused = ctx.paused(p.member.user_id, today)
    data = dict(due.data or {})
    data["due_label"] = due_label(due.due_on, today)
    notification_id = await upsert_notification(
        db, company_id=ctx.company_id, user_id=p.member.user_id, rtype=rtype, record_key=due.record_key,
        title=due.title, body=due.body, link=link, due_on=due.due_on, stage=p.stage, why=p.why, data=data,
        reference_doctype=due.reference_doctype, reference_id=due.reference_id,
        email_mode="off" if paused else email_mode, priority=due.priority, actions=due.actions,
    )
    await record_delivery(
        db, company_id=ctx.company_id, today=today, type_key=rtype.key, record_key=due.record_key, stage=p.stage,
        recipient=recipient, channel="in_app", status="sent", user_id=p.member.user_id,
        notification_id=notification_id,
    )
    out.notified += 1
    if email_mode != "off":
        if paused:
            await record_delivery(
                db, company_id=ctx.company_id, today=today, type_key=rtype.key, record_key=due.record_key,
                stage=p.stage, recipient=recipient, channel="email", status="skipped", user_id=p.member.user_id,
                reason="paused", notification_id=notification_id,
            )
        elif email_mode == "digest":
            await record_delivery(
                db, company_id=ctx.company_id, today=today, type_key=rtype.key, record_key=due.record_key,
                stage=p.stage, recipient=recipient, channel="email", status="digest", user_id=p.member.user_id,
                notification_id=notification_id,
            )
        else:
            log = await _send_email(
                db, ctx.company_id, p.member, due.title,
                [due.title, *([due.body] if due.body else []), "", f"Open: {_web_url(link.get('web_path'))}"],
                p.why, due.reference_doctype, due.reference_id,
            )
            await record_delivery(
                db, company_id=ctx.company_id, today=today, type_key=rtype.key, record_key=due.record_key,
                stage=p.stage, recipient=recipient, channel="email", status="sent" if log.status == "Sent" else "failed",
                user_id=p.member.user_id, reason=log.error_message, notification_id=notification_id,
                email_log_id=log.id,
            )
            out.emailed += log.status == "Sent"
    if not paused:
        await _other_channels(db, ctx, p, rtype, notification_id, today, due.record_key)
    return out


async def _deliver_bundle(
    db: AsyncSession, ctx: PersonContext, rtype: cat.ReminderType, items: list[Planned], today: date
) -> Outcome:
    """§8.4: one row "Customer invoice overdue: 8 invoices" that opens the list."""
    out = Outcome()
    member = items[0].member
    setting = items[0].setting
    recipient = f"user:{member.user_id}"
    n = len(items)
    title = f"{rtype.label}: {n} {rtype.group_noun}"
    lines = [p.due.line or p.due.title for p in items]
    body = "; ".join(lines[:3]) + (f"; and {n - 3} more" if n > 3 else "")
    group_key = f"group:{rtype.key}:{today.isoformat()}"
    payload = {
        "items": [
            {"record_key": p.due.record_key, "title": p.due.title, "line": p.due.line or p.due.title,
             "due_label": due_label(p.due.due_on, today), "link": {**(p.due.link or {}), "company_id": str(ctx.company_id)},
             "stage": p.stage}
            for p in items
        ]
    }
    paused = ctx.paused(member.user_id, today)
    email_mode = setting.mode("email")
    notification_id = await upsert_notification(
        db, company_id=ctx.company_id, user_id=member.user_id, rtype=rtype, record_key=group_key, title=title,
        body=body, link=None, due_on=min((p.due.due_on for p in items if p.due.due_on), default=None),
        stage="group", why=items[0].why, data=payload, reference_doctype=None, reference_id=None,
        email_mode="off" if paused else email_mode, group_count=n,
    )
    link = {"screen": "notification_group", "id": str(notification_id), "company_id": str(ctx.company_id),
            "web_path": f"/notifications?group={notification_id}"}
    await db.execute(update(Notification).where(Notification.id == notification_id).values(link=link))
    for p in items:
        await record_delivery(
            db, company_id=ctx.company_id, today=today, type_key=rtype.key, record_key=p.due.record_key, stage=p.stage,
            recipient=recipient, channel="in_app", status="sent", user_id=member.user_id,
            notification_id=notification_id,
        )
    out.notified += 1
    if email_mode == "instant" and not paused:
        log = await _send_email(
            db, ctx.company_id, member, title, [title, "", *[f"• {line}" for line in lines], "",
                                                f"Open: {_web_url(link['web_path'])}"],
            items[0].why, None, None,
        )
        for p in items:
            await record_delivery(
                db, company_id=ctx.company_id, today=today, type_key=rtype.key, record_key=p.due.record_key,
                stage=p.stage, recipient=recipient, channel="email",
                status="sent" if log.status == "Sent" else "failed", user_id=member.user_id,
                reason=log.error_message, notification_id=notification_id, email_log_id=log.id,
            )
        out.emailed += log.status == "Sent"
    elif email_mode == "digest" and not paused:
        for p in items:
            await record_delivery(
                db, company_id=ctx.company_id, today=today, type_key=rtype.key, record_key=p.due.record_key,
                stage=p.stage, recipient=recipient, channel="email", status="digest", user_id=member.user_id,
                notification_id=notification_id,
            )
    return out


async def deliver(
    db: AsyncSession,
    ctx: PersonContext,
    rtype: cat.ReminderType,
    dues: list[Due],
    *,
    today: date,
    bundle: bool = True,
    record_nobody: bool = True,
) -> Outcome:
    """Plan, de-duplicate against the delivery log, bundle, and send."""
    now = datetime.now(UTC)
    out = Outcome()
    planned, nobody = plan(ctx, rtype, dues, today, now)
    if record_nobody:
        for due in nobody:
            if await record_delivery(
                db, company_id=ctx.company_id, today=today, type_key=rtype.key, record_key=due.record_key,
                stage=_default_stage(rtype, due, today) or "event", recipient="nobody", channel="in_app",
                status="nobody", reason="No one may or wants to receive this type",
            ):
                out.nobody += 1
    keys = {(p.due.record_key, p.stage, f"user:{p.member.user_id}") for p in planned}
    done = await _already(db, ctx.company_id, rtype.key, keys)
    fresh = [p for p in planned if (p.due.record_key, p.stage, f"user:{p.member.user_id}") not in done]
    out.skipped += len(planned) - len(fresh)

    by_person: dict[uuid.UUID, list[Planned]] = defaultdict(list)
    for p in fresh:
        by_person[p.member.user_id].append(p)
    for user_id, items in by_person.items():
        if bundle and len(items) >= BUNDLE_AT:
            live = set(
                (
                    await db.execute(
                        select(Notification.record_key).where(
                            Notification.company_id == ctx.company_id, Notification.user_id == user_id,
                            Notification.kind == rtype.key,
                            Notification.record_key.in_([p.due.record_key for p in items]),
                        )
                    )
                ).scalars()
            )
            new = [p for p in items if p.due.record_key not in live]
            if len(new) >= BUNDLE_AT:
                out.add(await _deliver_bundle(db, ctx, rtype, new, today))
                items = [p for p in items if p.due.record_key in live]
        for p in items:
            out.add(await _deliver_one(db, ctx, rtype, p, today, now))
    return out


async def resolve_missing(
    db: AsyncSession, company_id: uuid.UUID, type_key: str, open_keys: set[str], reasons: dict[str, str] | None = None,
    *, default_reason: str = "No longer due",
) -> int:
    """§8.3: a notification whose record the finder no longer returns is resolved with a reason,
    leaves the unread count, and gets no more stages. Bundles resolve when all their records have."""
    rows = (
        await db.execute(
            select(Notification).where(
                Notification.company_id == company_id, Notification.kind == type_key,
                Notification.resolved_at.is_(None), Notification.record_key.is_not(None),
            )
        )
    ).scalars().all()
    now = datetime.now(UTC)
    resolved = 0
    for row in rows:
        key = row.record_key or ""
        if key.startswith("group:"):
            items = (row.data or {}).get("items") or []
            if items and not any(i.get("record_key") in open_keys for i in items):
                row.resolved_at, row.resolved_reason = now, "All done"
                resolved += 1
            continue
        if key not in open_keys:
            row.resolved_at = now
            row.resolved_reason = (reasons or {}).get(key, default_reason)[:200]
            resolved += 1
    if resolved:
        await db.flush()
    return resolved


async def resolve_record(
    db: AsyncSession, company_id: uuid.UUID, record_key: str, reason: str, *, kinds: list[str] | None = None
) -> int:
    """An event settled something at once (payment, filing mark, upload): resolve it now instead of
    waiting for the night."""
    conditions = [Notification.company_id == company_id, Notification.record_key == record_key,
                  Notification.resolved_at.is_(None)]
    if kinds:
        conditions.append(Notification.kind.in_(kinds))
    res = await db.execute(
        update(Notification).where(and_(*conditions)).values(resolved_at=datetime.now(UTC), resolved_reason=reason[:200])
    )
    return res.rowcount or 0
