"""A person's own reminder settings (docs/REMINDERS_AND_NOTIFICATIONS_PLAN.md §7.1–7.4, §9.4).

Settings are per person, for one company or for all their companies. Which types a person sees is
decided here from the roles they hold now in that company (types they may not have are not listed
at all), and the channels listed are the ones switched on: the apps draw one row per listed channel.
"""

from __future__ import annotations

import re
import uuid
from datetime import date
from zoneinfo import ZoneInfo

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.core.security import CurrentUser
from app.models.core import User
from app.models.reminders import ReminderMute, ReminderPreference
from app.services.reminders import catalogue as cat
from app.services.reminders import channels as ch
from app.services.reminders.people import (
    Member,
    Setting,
    company_settings,
    get_preference,
    load_members,
    may_receive,
    resolve,
    user_settings,
)

FOR_VALUES = ("this_company", "all_companies")


async def _my_companies(db: AsyncSession, user: CurrentUser) -> dict[uuid.UUID, str]:
    from app.services.notification_feed import my_companies  # noqa: PLC0415

    return await my_companies(db, user)


async def _membership(company_id: uuid.UUID, user_id: uuid.UUID) -> tuple[Member | None, dict[str, list[str]]]:
    """The person as a member of one company, and its compulsory types, read in that company's
    own context (a fresh session: the request's session belongs to the active company)."""
    from app.core.database import async_session_factory, set_company_context  # noqa: PLC0415

    async with async_session_factory() as db:
        await set_company_context(db, company_id)
        members = await load_members(db, company_id, user_ids=[user_id])
        settings = await company_settings(db, company_id)
        return (members[0] if members else None), dict(settings.compulsory or {}) if settings else {}


def _supports(rtype: cat.ReminderType) -> dict:
    return {
        "channels": {c.key: ({"locked": True} if c.locked else {"modes": list(c.modes)}) for c in ch.enabled()},
        "scope": list(cat.SCOPES) if rtype.scope else [],
        "before_days": list(rtype.before_options),
        "after_days": list(rtype.after_options),
        "repeat_every_days": list(rtype.repeat_options),
    }


def _type_out(rtype: cat.ReminderType, setting: Setting) -> dict:
    return {
        "key": rtype.key, "category": rtype.category, "kind": rtype.kind, "label": rtype.label,
        "description": rtype.description, "locked": setting.locked, "locked_reason": setting.locked_reason,
        "supports": _supports(rtype), "setting": setting.as_dict(), "source": setting.source,
    }


async def _prefs(db: AsyncSession, user_id: uuid.UUID, company_id: uuid.UUID | None) -> dict[tuple[str, str], ReminderPreference]:
    stmt = select(ReminderPreference).where(ReminderPreference.user_id == user_id)
    rows = (await db.execute(stmt)).scalars().all()
    out = {}
    for row in rows:
        if row.company_id is None:
            out[("all", row.type_key)] = row
        elif row.company_id == company_id:
            out[("company", row.type_key)] = row
    return out


async def _resolved(
    db: AsyncSession, user: CurrentUser, *, company_id: uuid.UUID | None, all_companies: bool,
    companies: dict[uuid.UUID, str],
) -> list[tuple[cat.ReminderType, Setting]]:
    """The types this person may have here, each with its current setting."""
    if all_companies:
        roles: set[str] = set()
        members = []
        for cid in companies:
            member, _ = await _membership(cid, user.id)
            if member:
                members.append(member)
                roles |= member.roles
        prefs = await _prefs(db, user.id, None)
        out = []
        for rtype in cat.TYPES:
            if rtype.phase > 1 or not any(may_receive(m, rtype) for m in members):
                continue
            out.append((rtype, resolve(rtype, roles, pref_all=prefs.get(("all", rtype.key)), pref_company=None,
                                       compulsory_roles=None)))
        return out
    assert company_id is not None
    member, compulsory = await _membership(company_id, user.id)
    if member is None:
        return []
    prefs = await _prefs(db, user.id, company_id)
    out = []
    for rtype in cat.TYPES:
        if rtype.phase > 1 or not may_receive(member, rtype):
            continue
        out.append((rtype, resolve(
            rtype, member.roles, pref_all=prefs.get(("all", rtype.key)), pref_company=prefs.get(("company", rtype.key)),
            compulsory_roles=compulsory.get(rtype.key), company_name=companies.get(company_id, ""),
        )))
    return out


def _target(user: CurrentUser, companies: dict[uuid.UUID, str], company_id: uuid.UUID | None) -> uuid.UUID:
    target = company_id or user.company_id
    if target is None or target not in companies:
        raise NotFoundError("Company not found")
    return target


async def general(db: AsyncSession, user: CurrentUser) -> dict:
    row = await user_settings(db, user.id)
    me = await db.get(User, user.id)
    out = {
        "paused_until": row.paused_until if row else None,
        "digest": {"enabled": row.digest_enabled if row else True, "time": row.digest_time if row else "09:00"},
        "time_zone": (me.time_zone if me else None) or "Asia/Kolkata",
    }
    if "whatsapp" in ch.enabled_keys() or "push" in ch.enabled_keys():
        out["quiet_hours"] = {"from": row.quiet_from if row else "21:00", "to": row.quiet_to if row else "08:00"}
    from app.services import otp  # noqa: PLC0415

    codes = otp.channel()
    if "whatsapp" in ch.enabled_keys() or codes:
        # Also for signing in by mobile number. ``codes`` says how a confirmation code would reach the
        # person: "simulated" (shown on screen, development only), "whatsapp", or null (none).
        out["mobile"] = {"number": me.mobile if me else None, "verified": bool(otp.trusted_number(me)),
                         "opted_in": bool(row and row.whatsapp_opt_in), "codes": codes}
    return out


async def overview(
    db: AsyncSession, user: CurrentUser, *, company_id: uuid.UUID | None = None, all_companies: bool = False
) -> dict:
    """``GET /me/reminders``: everything the settings screens need in one call."""
    companies = await _my_companies(db, user)
    target = None if all_companies else _target(user, companies, company_id)
    types = await _resolved(db, user, company_id=target, all_companies=all_companies, companies=companies)
    categories = []
    for key, label in cat.CATEGORIES.items():
        mine = [s for t, s in types if t.category == key]
        if mine:
            categories.append({"key": key, "label": label, "enabled_count": sum(1 for s in mine if s.enabled),
                               "total": len(mine)})
    return {
        "applies_to": {"company_id": target, "company_name": companies.get(target) if target else None,
                       "all_companies": all_companies},
        "companies": [{"company_id": cid, "company_name": name} for cid, name in companies.items()],
        "channels": [{"key": c.key, "label": c.label} for c in ch.enabled()],
        "general": await general(db, user),
        "categories": categories,
        "types": [_type_out(t, s) for t, s in types],
    }


async def _one(db: AsyncSession, user: CurrentUser, key: str, *, company_id: uuid.UUID | None,
               all_companies: bool) -> tuple[cat.ReminderType, Setting]:
    companies = await _my_companies(db, user)
    target = None if all_companies else _target(user, companies, company_id)
    for rtype, setting in await _resolved(db, user, company_id=target, all_companies=all_companies,
                                          companies=companies):
        if rtype.key == key:
            return rtype, setting
    raise NotFoundError("That reminder type is not available to you")


def _days(values: list[int] | None, allowed: tuple[int, ...], field: str) -> list[int] | None:
    if values is None:
        return None
    bad = [v for v in values if v not in allowed]
    if bad:
        raise ValidationError(f"Choose from {', '.join(str(a) for a in allowed) or 'none'}", field=field)
    return sorted(set(values))


async def update_type(db: AsyncSession, user: CurrentUser, key: str, body: dict) -> dict:
    """``PUT /me/reminders/types/{key}``. Partial: only the fields sent change."""
    applies = body.get("for") or "this_company"
    if applies not in FOR_VALUES:
        raise ValidationError("for is this_company or all_companies", field="for")
    all_companies = applies == "all_companies"
    rtype, current = await _one(db, user, key, company_id=body.get("company_id"), all_companies=all_companies)
    if body.get("enabled") is False and current.locked:
        raise ValidationError(current.locked_reason or "This reminder cannot be switched off",
                              code="ERR_REMINDER_LOCKED", field="enabled")
    channels = body.get("channels")
    if channels is not None:
        for name, mode in channels.items():
            channel = ch.BY_KEY.get(name)
            if channel is None or name not in ch.enabled_keys():
                raise ValidationError(f"{name} is not offered", field=f"channels.{name}")
            if channel.locked:
                if mode != channel.default_mode:
                    raise ValidationError(f"{channel.label} is always on while the reminder is on",
                                          code="ERR_REMINDER_LOCKED", field=f"channels.{name}")
                continue
            if mode not in channel.modes:
                raise ValidationError(f"Choose {', '.join(channel.modes)}", field=f"channels.{name}")
    scope = body.get("scope")
    if scope is not None and (not rtype.scope or scope not in cat.SCOPES):
        raise ValidationError("This reminder has no 'only mine' choice" if not rtype.scope else "mine or all",
                              field="scope")
    before = _days(body.get("before_days"), rtype.before_options, "before_days")
    after = _days(body.get("after_days"), rtype.after_options, "after_days")
    repeat = body.get("repeat_every_days")
    if repeat is not None and repeat not in rtype.repeat_options:
        raise ValidationError(f"Choose from {', '.join(str(r) for r in rtype.repeat_options) or 'none'}",
                              field="repeat_every_days")

    company_id = None if all_companies else (body.get("company_id") or user.company_id)
    pref = await get_preference(db, user.id, company_id, key)
    if pref is None:
        pref = ReminderPreference(user_id=user.id, company_id=company_id, type_key=key)
        db.add(pref)
    if body.get("enabled") is not None:
        pref.enabled = bool(body["enabled"])
    if channels is not None:
        merged = dict(pref.channels or {})
        merged.update({k: v for k, v in channels.items() if not ch.BY_KEY[k].locked})
        pref.channels = merged
    if scope is not None:
        pref.scope = scope
    if before is not None:
        pref.before_days = before
    if after is not None:
        pref.after_days = after
    if repeat is not None:
        pref.repeat_every_days = int(repeat)
    await db.commit()
    rtype, setting = await _one(db, user, key, company_id=company_id, all_companies=all_companies)
    return _type_out(rtype, setting)


async def reset_type(db: AsyncSession, user: CurrentUser, key: str, *, company_id: uuid.UUID | None,
                     all_companies: bool) -> dict:
    """Back to the default (or, for one company, back to my all-companies setting)."""
    rtype, _ = await _one(db, user, key, company_id=company_id, all_companies=all_companies)
    target = None if all_companies else (company_id or user.company_id)
    stmt = delete(ReminderPreference).where(ReminderPreference.user_id == user.id, ReminderPreference.type_key == key)
    stmt = stmt.where(ReminderPreference.company_id.is_(None) if target is None else
                      ReminderPreference.company_id == target)
    await db.execute(stmt)
    await db.commit()
    rtype, setting = await _one(db, user, key, company_id=target, all_companies=all_companies)
    return _type_out(rtype, setting)


_HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


async def update_general(db: AsyncSession, user: CurrentUser, body: dict) -> dict:
    """Pause, the daily summary, time zone, quiet hours."""
    row = await user_settings(db, user.id, create=True)
    assert row is not None
    if "paused_until" in body:
        until = body["paused_until"]
        if until is not None and until < date.today():
            raise ValidationError("Pick today or a later date", field="paused_until")
        row.paused_until = until
    digest = body.get("digest") or {}
    if digest.get("enabled") is not None:
        row.digest_enabled = bool(digest["enabled"])
    if digest.get("time") is not None:
        if not _HHMM.match(digest["time"]):
            raise ValidationError("Time as HH:MM, 24-hour", field="digest.time")
        row.digest_time = digest["time"]
    quiet = body.get("quiet_hours") or {}
    for field, attr in (("from", "quiet_from"), ("to", "quiet_to")):
        if quiet.get(field) is not None:
            if not _HHMM.match(quiet[field]):
                raise ValidationError("Time as HH:MM, 24-hour", field=f"quiet_hours.{field}")
            setattr(row, attr, quiet[field])
    if body.get("time_zone"):
        try:
            ZoneInfo(body["time_zone"])
        except Exception as exc:  # noqa: BLE001
            raise ValidationError("Unknown time zone", field="time_zone") from exc
        me = await db.get(User, user.id)
        if me is not None:
            me.time_zone = body["time_zone"]
    await db.commit()
    return await general(db, user)


_MOBILE = re.compile(r"^\+?[0-9]{10,15}$")


def normalise_mobile(raw: str) -> str:
    """An Indian 10-digit number gets +91; anything else must already be E.164."""
    digits = re.sub(r"[\s\-()]", "", raw or "")
    if not _MOBILE.match(digits):
        raise ValidationError("Enter a mobile number, e.g. 98123 45678 or +91 98123 45678", field="mobile")
    if digits.startswith("+"):
        return digits
    if len(digits) == 10:
        return "+91" + digits
    if len(digits) == 12 and digits.startswith("91"):
        return "+" + digits
    raise ValidationError("Add the country code, e.g. +91", field="mobile")


CODE_MINUTES = 10
CODE_ATTEMPTS = 5


def _hash(code: str) -> str:
    import hashlib  # noqa: PLC0415

    return hashlib.sha256(code.encode()).hexdigest()


async def _issue_code(db: AsyncSession, user_id: uuid.UUID, number: str):  # noqa: ANN202 -- otp.Delivery
    """A 6-digit code by the channel ``otp.channel()`` names (in simulation it is handed back to be
    shown on screen); only its hash is kept."""
    from datetime import UTC, datetime, timedelta  # noqa: PLC0415

    from app.services import otp  # noqa: PLC0415

    code = otp.new_code()
    row = await user_settings(db, user_id, create=True)
    assert row is not None
    row.pending_mobile = number
    row.mobile_code_hash = _hash(code)
    row.mobile_code_expires_at = datetime.now(UTC) + timedelta(minutes=CODE_MINUTES)
    row.mobile_code_attempts = 0
    return await otp.deliver(number, code, purpose="confirm_number")


async def _check_code(db: AsyncSession, user_id: uuid.UUID, code: str) -> bool:
    import hmac  # noqa: PLC0415
    from datetime import UTC, datetime  # noqa: PLC0415

    row = await user_settings(db, user_id)
    now = datetime.now(UTC)
    if row is None or not row.mobile_code_hash or not row.mobile_code_expires_at or row.mobile_code_expires_at < now:
        return False
    row.mobile_code_attempts += 1
    if row.mobile_code_attempts > CODE_ATTEMPTS or not hmac.compare_digest(row.mobile_code_hash, _hash(code.strip())):
        await db.commit()
        return False
    from sqlalchemy import update  # noqa: PLC0415

    from app.services import otp  # noqa: PLC0415

    me = await db.get(User, user_id)
    if me is not None and row.pending_mobile == me.mobile:
        # One confirmed number, one person: whoever proves they hold the phone now takes it (numbers
        # get passed on). The previous holder keeps the number on file, unconfirmed.
        await db.execute(
            update(User).where(User.mobile == me.mobile, User.id != me.id, User.mobile_verified_at.is_not(None))
            .values(mobile_verified_at=None, mobile_verified_via=None)
        )
        await db.flush()
        me.mobile_verified_at = now
        me.mobile_verified_via = otp.channel()
    row.mobile_code_hash = None
    row.mobile_code_expires_at = None
    return bool(me and me.mobile_verified_at)


async def set_mobile(db: AsyncSession, user: CurrentUser, raw: str) -> dict:
    """Save my number and send a code to confirm it. With no way to send codes (``otp.channel()`` is
    None) it is saved unconfirmed. In simulation nothing is sent and the code comes back in
    ``simulated_code`` for the app to show."""
    from app.services import otp  # noqa: PLC0415

    number = normalise_mobile(raw)
    me = await db.get(User, user.id)
    assert me is not None
    if me.mobile != number:
        me.mobile = number
        me.mobile_verified_at = None
        me.mobile_verified_via = None
    delivery = None
    if otp.channel() is not None:
        delivery = await _issue_code(db, user.id, number)
    await db.commit()
    code_sent = bool(delivery and delivery.sent)
    simulated_code = delivery.simulated_code if delivery else None
    if simulated_code:
        note = "Simulation: no message was sent. Enter the code shown here to confirm the number."
    elif code_sent:
        note = None
    elif delivery is not None:
        note = "Saved, but the code could not be sent. Try again in a while."
    else:
        note = "Saved. Codes cannot be sent yet, so it is not confirmed."
    return {"number": number, "verified": bool(otp.trusted_number(me)), "code_sent": code_sent,
            "note": note, "simulated_code": simulated_code}


async def verify_mobile(db: AsyncSession, user: CurrentUser, code: str) -> dict:
    from app.services import otp  # noqa: PLC0415

    if otp.channel() is None:
        raise ConflictError("Codes cannot be sent yet, so there is no code to confirm", code="ERR_WHATSAPP_OFF")
    ok = await _check_code(db, user.id, code)
    if not ok:
        raise ValidationError("That code is wrong or has expired", field="code")
    await db.commit()
    me = await db.get(User, user.id)
    return {"number": me.mobile if me else None, "verified": True, "code_sent": False, "note": None,
            "simulated_code": None}


async def mutes(db: AsyncSession, user: CurrentUser) -> list[dict]:
    companies = await _my_companies(db, user)
    rows = (await db.execute(select(ReminderMute).where(ReminderMute.user_id == user.id, ReminderMute.kind == "mute")
                             .order_by(ReminderMute.creation.desc()))).scalars().all()
    from datetime import UTC, datetime  # noqa: PLC0415

    now = datetime.now(UTC)
    out = []
    for m in rows:
        if m.company_id not in companies or (m.until is not None and m.until <= now):
            continue
        rtype = cat.get(m.type_key) if m.type_key else None
        out.append({"id": m.id, "company_id": m.company_id, "company_name": companies.get(m.company_id),
                    "type_key": m.type_key, "type_label": rtype.label if rtype else None, "label": m.label,
                    "record_key": m.record_key, "until": m.until, "created_at": m.creation})
    return out


async def unmute(db: AsyncSession, user: CurrentUser, mute_id: uuid.UUID) -> None:
    row = await db.get(ReminderMute, mute_id)
    if row is None or row.user_id != user.id:
        raise NotFoundError("Not found")
    await db.delete(row)
    await db.commit()
