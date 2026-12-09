"""Access review: who can do what in this organisation, as one CSV (access plan Phase 5).

For an owner or partner to check from time to time, or hand to an auditor: everyone on the team
and every outside advisor, their roles here, which of those roles this company has customised,
when they last signed in, whose personal data they see unmasked, and their level in each module
(the same words as Team's "what can they do"). Worked out from the same rows the server checks.
Every export is written to the audit log.
"""

from __future__ import annotations

import csv
import io
import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.document_scopes import AREA_LABELS
from app.core.permission_catalogue import MODULES
from app.core.permissions import SUPERUSER_ROLE, effective_permissions
from app.core.security import CurrentUser
from app.models.core import Company, CompanyRoleCustomisation, User, UserRole
from app.models.practice import PracticeClientMember
from app.services import account_links
from app.services.audit import log_audit
from app.services.document_scope import scopes_in
from app.services.organisation import DELEGATED_ROLES, PRACTICE_TYPES, _require_admin, module_level, org_type
from app.services.practice.connections import list_advisors

LEVEL_WORDS = {"full": "Everything", "manage": "Manage", "enter": "Enter", "view": "View",
               "lookup": "Look up", "none": ""}
INVITE_WORDS = {"pending": "Invited", "expired": "Invitation expired"}
CLIENT_LEVEL_WORDS = {"view": "View", "prepare": "Prepare", "full": "Full"}
_FIELD_GATES = frozenset({"read_pii", "read_restricted"})


def _cell(value: object) -> str:
    """Plain text a spreadsheet will not run as a formula (names are typed by people)."""
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


async def _levels(db: AsyncSession, roles: set[str], company_id: uuid.UUID) -> tuple[dict[str, str], list[str]]:
    if SUPERUSER_ROLE in roles:
        return {key: "full" for key in MODULES}, ["every record"]
    permissions = await effective_permissions(db, roles, company_id)
    personal = sorted(d for d, actions in permissions.items() if "read_pii" in actions)
    return {key: module_level(key, permissions) for key in MODULES}, personal


async def access_review(db: AsyncSession, user: CurrentUser) -> tuple[str, str]:
    """``(filename, csv text)`` for the open organisation. Owners and partners only."""
    company_id = await _require_admin(db, user)
    company = await db.get(Company, company_id)
    is_practice = (await org_type(db, company_id)) in PRACTICE_TYPES
    customised = set((await db.scalars(select(CompanyRoleCustomisation.role).where(
        CompanyRoleCustomisation.company_id == company_id))).all())

    roles_by_user: dict[uuid.UUID, set[str]] = {}
    for user_id, role in (await db.execute(
        select(UserRole.user_id, UserRole.role).where(UserRole.company_id == company_id)
    )).all():
        roles_by_user.setdefault(user_id, set()).add(role)
    people = {u.id: u for u in (await db.scalars(select(User).where(User.id.in_(list(roles_by_user))))).all()} \
        if roles_by_user else {}
    invites = await account_links.invite_states(db, company_id)
    clients = dict((await db.execute(
        select(PracticeClientMember.user_id, func.count())
        .where(PracticeClientMember.company_id == company_id)
        .group_by(PracticeClientMember.user_id)
    )).all()) if is_practice else {}

    scoped = await scopes_in(db, company_id)
    header = ["Name", "Email", "On", "Status", "Roles", "Customised here", "Own documents only", "Last sign-in",
              "Sees personal data in"]
    if is_practice:
        header.append("Assigned clients")
    header += [label for label in MODULES.values()]
    rows: list[list[object]] = []

    async def add(person: User, on: str, status: str, roles: set[str], extra: list[object]) -> None:
        levels, personal = await _levels(db, roles, company_id)
        rows.append([
            person.full_name, person.email, on, status, "; ".join(sorted(roles)),
            "; ".join(sorted(roles & customised)),
            "; ".join(AREA_LABELS[a] for a in scoped.get(person.id, [])),
            person.last_login.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC") if person.last_login else "Never",
            "; ".join(personal), *extra, *(LEVEL_WORDS[levels[key]] for key in MODULES),
        ])

    team = sorted(((people[uid], roles) for uid, roles in roles_by_user.items()
                   if uid in people and roles - DELEGATED_ROLES), key=lambda pr: pr[0].full_name.lower())
    for person, roles in team:
        status = "Closed" if not person.is_active else INVITE_WORDS.get(invites.get(person.id, ""), "Active")
        await add(person, "Team", status, roles - DELEGATED_ROLES, [clients.get(person.id, 0)] if is_practice else [])

    if not is_practice:
        emails = {p.email.lower(): p for p in people.values()}
        for advisor in await list_advisors(db, user):
            if advisor.status != "active":
                continue
            for member in advisor.team:
                person = emails.get(member.email.lower())
                if person is None:
                    continue
                level = CLIENT_LEVEL_WORDS.get(member.access_level, member.access_level)
                await add(person, f"Advisor: {advisor.firm_name or 'firm'}", f"Active ({level})",
                          roles_by_user.get(person.id, set()) & DELEGATED_ROLES, [])

    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(header)
    writer.writerows([[_cell(v) for v in row] for row in rows])

    await log_audit(db, doctype="Access Review", document_id=None, action="EXPORT", user_id=user.id,
                    company_id=company_id, data_after={"people": len(rows)})
    await db.commit()
    stamp = datetime.now(UTC).strftime("%Y-%m-%d")
    slug = "".join(ch if ch.isalnum() else "-" for ch in (company.company_name if company else "company")).strip("-")
    return f"access-review-{slug.lower()}-{stamp}.csv", out.getvalue()
