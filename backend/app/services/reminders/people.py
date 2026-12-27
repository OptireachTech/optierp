"""Who is in a company, what they may see, and what they chose (docs/REMINDERS_AND_NOTIFICATIONS_PLAN.md §6, §7).

Recipients are worked out at send time from the roles held **now** (never from a token), so taking a
role away or ending an advisor's access stops reminders from the next run. Only roles granted *in*
the company count: a platform administrator's global role does not make them a member of every
company.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime

from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import SUPERUSER_ROLE, effective_permissions
from app.models.core import MemberDocumentScope, User, UserRole
from app.models.reminders import ReminderCompanySettings, ReminderMute, ReminderPreference, ReminderUserSettings
from app.services.reminders import catalogue as cat
from app.services.reminders import channels as ch


@dataclass
class Member:
    user_id: uuid.UUID
    email: str
    name: str
    time_zone: str
    roles: set[str]
    perms: dict[str, set[str]] | None  # None: owner (everything)
    own_areas: set[str] = field(default_factory=set)

    @property
    def is_owner(self) -> bool:
        return SUPERUSER_ROLE in self.roles

    def can(self, doctype: str, action: str) -> bool:
        if self.perms is None:
            return True
        return action in self.perms.get(doctype, set())


def may_receive(member: Member, rtype: cat.ReminderType) -> bool:
    """Check 1 of §6.1: the person's roles in this company cover the type's needs. NEEDS_TARGET
    types pass here and are narrowed to the people the event names."""
    for need in rtype.needs:
        if need == cat.NEEDS_TARGET:
            return True
        if need == cat.NEEDS_OWNER:
            if member.is_owner:
                return True
            continue
        doctype, action = need
        if member.can(doctype, action):
            return True
    return False


async def load_members(
    db: AsyncSession, company_id: uuid.UUID, *, user_ids: list[uuid.UUID] | None = None
) -> list[Member]:
    """Active people holding a role in the company (or just ``user_ids``). ``db`` must carry the
    company's context (the own-documents limits are company-isolated)."""
    stmt = select(UserRole.user_id, UserRole.role).where(UserRole.company_id == company_id)
    if user_ids is not None:
        stmt = stmt.where(UserRole.user_id.in_(user_ids))
    rows = (await db.execute(stmt)).all()
    roles: dict[uuid.UUID, set[str]] = {}
    for user_id, role in rows:
        roles.setdefault(user_id, set()).add(role)
    if not roles:
        return []
    users = (await db.execute(select(User).where(User.id.in_(list(roles)), User.is_active.is_(True)))).scalars().all()
    areas: dict[uuid.UUID, set[str]] = {}
    for user_id, area in (
        await db.execute(
            select(MemberDocumentScope.user_id, MemberDocumentScope.area).where(
                MemberDocumentScope.company_id == company_id
            )
        )
    ).all():
        areas.setdefault(user_id, set()).add(area)
    perm_cache: dict[frozenset[str], dict[str, set[str]] | None] = {}
    out: list[Member] = []
    for user in users:
        held = roles[user.id]
        key = frozenset(held)
        if key not in perm_cache:
            perm_cache[key] = None if SUPERUSER_ROLE in held else await effective_permissions(db, held, company_id)
        out.append(
            Member(
                user_id=user.id, email=user.email, name=user.full_name, time_zone=user.time_zone or "Asia/Kolkata",
                roles=set(held), perms=perm_cache[key],
                own_areas=set() if SUPERUSER_ROLE in held else areas.get(user.id, set()),
            )
        )
    return out


# --- settings -------------------------------------------------------------------------------


@dataclass
class Setting:
    enabled: bool
    channels: dict[str, str]
    scope: str
    before_days: list[int]
    after_days: list[int]
    repeat_every_days: int
    source: str  # role_default | all_companies | this_company | compulsory
    locked: bool = False
    locked_reason: str | None = None

    def mode(self, channel: str) -> str:
        return self.channels.get(channel, "off")

    def as_dict(self) -> dict:
        return {
            "enabled": self.enabled,
            "channels": {k: v for k, v in self.channels.items() if k in ch.enabled_keys()},
            "scope": self.scope,
            "before_days": self.before_days,
            "after_days": self.after_days,
            "repeat_every_days": self.repeat_every_days,
        }


def _apply(setting: Setting, pref: ReminderPreference | None, rtype: cat.ReminderType) -> bool:
    """Lay one stored preference over the setting; True if it changed anything."""
    if pref is None:
        return False
    changed = False
    if pref.enabled is not None:
        setting.enabled, changed = bool(pref.enabled), True
    for key, mode in (pref.channels or {}).items():
        channel = ch.BY_KEY.get(key)
        if channel and not channel.locked and mode in channel.modes:
            setting.channels[key], changed = mode, True
    if pref.scope in cat.SCOPES and rtype.scope:
        setting.scope, changed = pref.scope, True
    if pref.before_days is not None:
        setting.before_days = sorted({int(d) for d in pref.before_days if int(d) in rtype.before_options}, reverse=True)
        changed = True
    if pref.after_days is not None:
        setting.after_days = sorted({int(d) for d in pref.after_days if int(d) in rtype.after_options})
        changed = True
    if pref.repeat_every_days is not None and pref.repeat_every_days in rtype.repeat_options:
        setting.repeat_every_days, changed = int(pref.repeat_every_days), True
    return changed


def role_default(rtype: cat.ReminderType, roles: set[str]) -> Setting:
    value = cat.default_for(rtype, roles) or "off"
    return Setting(
        enabled=value in ("on", "mine"),
        channels={"in_app": "on", "email": rtype.email_default, "whatsapp": "off", "push": "on"},
        scope="mine" if (value == "mine" and rtype.scope) else "all",
        before_days=sorted(rtype.before_default, reverse=True),
        after_days=sorted(rtype.after_default),
        repeat_every_days=rtype.repeat_default,
        source="role_default",
    )


def resolve(
    rtype: cat.ReminderType,
    roles: set[str],
    *,
    pref_all: ReminderPreference | None,
    pref_company: ReminderPreference | None,
    compulsory_roles: list[str] | None,
    company_name: str = "",
) -> Setting:
    """§7.6: compulsory (company) > this company > all my companies > role default."""
    setting = role_default(rtype, roles)
    if _apply(setting, pref_all, rtype):
        setting.source = "all_companies"
    if _apply(setting, pref_company, rtype):
        setting.source = "this_company"
    if rtype.locked:
        setting.enabled, setting.locked = True, True
        setting.locked_reason = "Always on: it is about your team or your company's access."
    held = sorted(set(compulsory_roles or []) & roles)
    if held:
        if not setting.enabled:
            setting.source = "compulsory"
        setting.enabled, setting.locked = True, True
        setting.locked_reason = f"Required by {company_name or 'the company'} for {', '.join(held)}"
    return setting


@dataclass
class PersonContext:
    """Everything a run needs about the people of one company, loaded once."""

    company_id: uuid.UUID
    company_name: str
    members: list[Member]
    prefs: dict[tuple[uuid.UUID, str], dict[str, ReminderPreference]]  # (user, type) -> {"all"/"company": row}
    user_settings: dict[uuid.UUID, ReminderUserSettings]
    mutes: list[ReminderMute]
    compulsory: dict[str, list[str]]
    _settings: dict[tuple[uuid.UUID, str], Setting] = field(default_factory=dict)

    def setting(self, member: Member, rtype: cat.ReminderType) -> Setting:
        key = (member.user_id, rtype.key)
        if key not in self._settings:
            rows = self.prefs.get(key, {})
            self._settings[key] = resolve(
                rtype, member.roles, pref_all=rows.get("all"), pref_company=rows.get("company"),
                compulsory_roles=self.compulsory.get(rtype.key), company_name=self.company_name,
            )
        return self._settings[key]

    def paused(self, user_id: uuid.UUID, today: date) -> bool:
        s = self.user_settings.get(user_id)
        return bool(s and s.paused_until and s.paused_until >= today)

    def muted(self, user_id: uuid.UUID, type_key: str, record_key: str, now: datetime) -> bool:
        for mute in self.mutes:
            if mute.user_id != user_id or mute.record_key != record_key:
                continue
            if mute.type_key not in (None, type_key):
                continue
            if mute.until is None or mute.until > now:
                return True
        return False

    def member(self, user_id: uuid.UUID) -> Member | None:
        return next((m for m in self.members if m.user_id == user_id), None)


async def company_settings(db: AsyncSession, company_id: uuid.UUID) -> ReminderCompanySettings | None:
    return await db.scalar(select(ReminderCompanySettings).where(ReminderCompanySettings.company_id == company_id))


async def load_context(db: AsyncSession, company_id: uuid.UUID, company_name: str) -> PersonContext:
    members = await load_members(db, company_id)
    ids = [m.user_id for m in members]
    prefs: dict[tuple[uuid.UUID, str], dict[str, ReminderPreference]] = {}
    settings: dict[uuid.UUID, ReminderUserSettings] = {}
    mutes: list[ReminderMute] = []
    if ids:
        for row in (
            await db.execute(
                select(ReminderPreference).where(
                    ReminderPreference.user_id.in_(ids),
                    or_(ReminderPreference.company_id.is_(None), ReminderPreference.company_id == company_id),
                )
            )
        ).scalars():
            prefs.setdefault((row.user_id, row.type_key), {})["all" if row.company_id is None else "company"] = row
        for row in (
            await db.execute(select(ReminderUserSettings).where(ReminderUserSettings.user_id.in_(ids)))
        ).scalars():
            settings[row.user_id] = row
        now = datetime.now(UTC)
        mutes = list(
            (
                await db.execute(
                    select(ReminderMute).where(
                        ReminderMute.company_id == company_id,
                        ReminderMute.user_id.in_(ids),
                        or_(ReminderMute.until.is_(None), ReminderMute.until > now),
                    )
                )
            ).scalars()
        )
    company = await company_settings(db, company_id)
    return PersonContext(
        company_id=company_id, company_name=company_name, members=members, prefs=prefs, user_settings=settings,
        mutes=mutes, compulsory=dict(company.compulsory or {}) if company else {},
    )


# --- writing a person's own settings -----------------------------------------------------------


async def user_settings(db: AsyncSession, user_id: uuid.UUID, *, create: bool = False) -> ReminderUserSettings | None:
    row = await db.scalar(select(ReminderUserSettings).where(ReminderUserSettings.user_id == user_id))
    if row is None and create:
        await db.execute(pg_insert(ReminderUserSettings).values(user_id=user_id).on_conflict_do_nothing())
        row = await db.scalar(select(ReminderUserSettings).where(ReminderUserSettings.user_id == user_id))
    return row


async def get_preference(
    db: AsyncSession, user_id: uuid.UUID, company_id: uuid.UUID | None, type_key: str
) -> ReminderPreference | None:
    stmt = select(ReminderPreference).where(ReminderPreference.user_id == user_id, ReminderPreference.type_key == type_key)
    stmt = stmt.where(
        ReminderPreference.company_id.is_(None) if company_id is None else ReminderPreference.company_id == company_id
    )
    return await db.scalar(stmt)
