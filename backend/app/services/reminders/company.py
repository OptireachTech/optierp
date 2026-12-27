"""Company settings for reminders: compulsory types, the client-request schedule, a dry-run preview
and the sending log (docs/REMINDERS_AND_NOTIFICATIONS_PLAN.md §7.5, §9.5)."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ValidationError
from app.core.security import CurrentUser
from app.models.core import Company, User
from app.models.reminders import ReminderCompanySettings, ReminderDelivery
from app.services.audit import log_audit
from app.services.reminders import catalogue as cat
from app.services.reminders import requests as request_chasers
from app.services.reminders.engine import _already, plan
from app.services.reminders.finders import FINDERS, FinderRun
from app.services.reminders.people import company_settings, load_context, may_receive


def compulsory_candidates() -> list[cat.ReminderType]:
    """Types an owner may make compulsory: not already locked, and not addressed to one person."""
    return [t for t in cat.TYPES if not t.locked and cat.NEEDS_TARGET not in t.needs and t.phase == 1]


async def get(db: AsyncSession, company_id: uuid.UUID) -> dict:
    row = await company_settings(db, company_id)
    ctx = await load_context(db, company_id, "")
    held: dict[str, int] = {}
    eligible: dict[str, set[str]] = {}
    for member in ctx.members:
        for role in member.roles:
            held[role] = held.get(role, 0) + 1
            eligible.setdefault(role, set())
        for rtype in compulsory_candidates():
            if may_receive(member, rtype):
                for role in member.roles:
                    eligible[role].add(rtype.key)
    return {
        "compulsory": dict(row.compulsory or {}) if row else {},
        "request_schedule": request_chasers.schedule_of(row.request_schedule if row else None),
        "types": [{"key": t.key, "label": t.label, "category": t.category, "category_label": cat.CATEGORIES[t.category],
                   "kind": t.kind} for t in compulsory_candidates()],
        "roles": [{"role": r, "members": n, "eligible_types": sorted(eligible.get(r, set()))}
                  for r, n in sorted(held.items())],
    }


async def put(db: AsyncSession, user: CurrentUser, company_id: uuid.UUID, body: dict) -> dict:
    keys = {t.key for t in compulsory_candidates()}
    row = await company_settings(db, company_id)
    before = {"compulsory": dict(row.compulsory or {}), "request_schedule": dict(row.request_schedule or {})} if row else {}
    if row is None:
        row = ReminderCompanySettings(company_id=company_id, owner=user.id, modified_by=user.id)
        db.add(row)
    if body.get("compulsory") is not None:
        clean: dict[str, list[str]] = {}
        for key, roles in body["compulsory"].items():
            if key not in keys:
                raise ValidationError(f"{key} cannot be made compulsory", field="compulsory")
            roles = sorted({str(r)[:80] for r in roles or [] if r})
            if roles:
                clean[key] = roles
        row.compulsory = clean
    if body.get("request_schedule") is not None:
        row.request_schedule = request_chasers.schedule_of(body["request_schedule"])
    row.modified_by = user.id
    await db.flush()
    await log_audit(db, doctype="Reminder Settings", document_id=row.id, action="UPDATE", user_id=user.id,
                    company_id=company_id, data_before=before,
                    data_after={"compulsory": row.compulsory, "request_schedule": row.request_schedule})
    await db.commit()
    return await get(db, company_id)


async def preview(db: AsyncSession, company_id: uuid.UUID, on: date) -> dict:
    """What the daily run would send that day, to whom and why. Writes nothing."""
    company = await db.get(Company, company_id)
    assert company is not None
    ctx = await load_context(db, company_id, company.company_name)
    run = FinderRun(db, company, ctx, on)
    now = datetime.now(UTC)
    rows: list[dict] = []
    nobody: list[dict] = []
    errors: list[str] = []
    for type_key, spec in FINDERS.items():
        rtype = cat.get(type_key)
        if rtype is None:
            continue
        savepoint = await db.begin_nested()
        try:
            dues = await spec.find(run)
        except Exception:  # noqa: BLE001
            errors.append(rtype.label)
            continue
        finally:
            await savepoint.rollback()  # a preview writes nothing
        planned, missed = plan(ctx, rtype, dues, on, now)
        done = await _already(db, company_id, type_key, {(p.due.record_key, p.stage, f"user:{p.member.user_id}")
                                                         for p in planned})
        for p in planned:
            rows.append({
                "type_key": type_key, "type_label": rtype.label, "category": rtype.category,
                "title": p.due.title, "record_key": p.due.record_key, "stage": p.stage,
                "due_on": p.due.due_on, "user_id": p.member.user_id, "user_name": p.member.name,
                "email": p.setting.mode("email"), "why": p.why,
                "already_sent": (p.due.record_key, p.stage, f"user:{p.member.user_id}") in done,
            })
        for due in missed:
            nobody.append({"type_key": type_key, "type_label": rtype.label, "title": due.title,
                           "record_key": due.record_key})
    rows.sort(key=lambda r: (r["user_name"].lower(), r["category"], r["title"]))
    return {"on": on, "rows": rows, "nobody": nobody, "errors": errors}


async def log(
    db: AsyncSession, company_id: uuid.UUID, *, page: int, page_size: int, status: str | None,
    type_key: str | None, channel: str | None,
) -> dict:
    stmt = select(ReminderDelivery).where(ReminderDelivery.company_id == company_id)
    if status:
        stmt = stmt.where(ReminderDelivery.status == status)
    if type_key:
        stmt = stmt.where(ReminderDelivery.type_key == type_key)
    if channel:
        stmt = stmt.where(ReminderDelivery.channel == channel)
    total = (await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = (await db.execute(stmt.order_by(ReminderDelivery.creation.desc()).offset((page - 1) * page_size)
                             .limit(page_size))).scalars().all()
    ids = {r.recipient_user_id for r in rows if r.recipient_user_id}
    names = dict((await db.execute(select(User.id, User.first_name).where(User.id.in_(ids)))).all()) if ids else {}
    items = []
    for r in rows:
        rtype = cat.get(r.type_key)
        who = names.get(r.recipient_user_id) if r.recipient_user_id else None
        if r.recipient.startswith("email:"):
            who = r.recipient.removeprefix("email:")
        elif r.recipient == "nobody":
            who = "Nobody"
        items.append({
            "id": r.id, "at": r.creation, "sent_on": r.sent_on, "type_key": r.type_key,
            "type_label": rtype.label if rtype else ("Client reminder email" if r.type_key == request_chasers.EXT_TYPE
                                                     else "Daily summary" if r.type_key == "digest" else r.type_key),
            "record_key": r.record_key, "stage": r.stage, "recipient": who or r.recipient, "channel": r.channel,
            "status": r.status, "reason": r.reason,
        })
    return {"items": items, "total": total, "page": page, "page_size": page_size}
