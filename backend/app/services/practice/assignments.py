"""Who in the practice works on which client, and the access that follows from it.

docs/CA_CS_CLIENT_ONBOARDING_PLAN.md section 12.3. The assignment rows
(``practice_client_members``) are the source of truth; every access below is a
**projection** recomputed from them, the same discipline ``engagement._resync_roles``
uses, so changing a team can never leave stale access behind:

Each assignment has a level (docs/USER_AND_ACCESS_MANAGEMENT_PLAN.md §8, migration 0132):
``view``, ``prepare`` or ``full``. An Article is held to View or Prepare. Below, "staff" is anyone
assigned who is not a partner: Staff, Articles, and Practice Managers on their own clients.

* **Partners** (System Manager of the practice) see every client; so do **Practice Managers**
  (``All Practice Clients`` read), who also decide who works on which (``Client Assignment``
  write) but open a client's records only once they are on its team. On a *managed* client
  they get System Manager in its books company the first time they open it, so a second
  partner is not locked out of books the first one created.
* **Staff on a managed client with books** get, in that company, ``Practice Viewer`` (view),
  ``Practice Preparer`` (prepare) or ``Practice Accountant`` (full).
* **Staff on a managed client with a secretarial entity** (which lives in the practice's
  own tenant) get ``CS Trainee`` (view) or ``CS Associate`` (prepare, full) in the practice *and*
  a ``manual`` entity-access row per assigned entity. The role is the practice's, so someone on
  two entities at different levels holds the stronger role for both (the rows still confine
  them to those two), as with ``engagement._resync_roles``. The rows are what confine them: a user with any row sees only those
  entities. The role is only held while at least one row exists, so an unassigned staff
  member is never left unrestricted.
* **Staff on a connected client** are added to the engagement's granted users, and the
  grant is re-projected in the client's tenant, each person at their level
  (``engagement.member_levels``; ``roles_for_member`` never gives more than the grant). The
  business consented to the practice; which of the practice's people do the work, and how far,
  is the practice's call, and the business sees every name and level on its Advisors page.
  Scope and the grant's own access level stay client-only.
"""

from __future__ import annotations

import uuid

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import async_session_factory, set_company_context
from app.core.exceptions import PermissionDeniedError, ValidationError
from app.core.permissions import has_permission
from app.core.security import CurrentUser
from app.models.core import User, UserRole
from app.models.practice import ACCESS_LEVELS, PracticeClient, PracticeClientMember
from app.models.secretarial import Engagement, UserEntityAccess
from app.schemas.organisation import ClientTeamMemberOut
from app.services.audit import log_audit
from app.services.secretarial import engagement as engagement_service

STAFF_BOOKS_ROLE = "Practice Accountant"
STAFF_CS_ROLE = "CS Associate"
# What each level projects (plan §8).
BOOKS_ROLES = {"view": "Practice Viewer", "prepare": "Practice Preparer", "full": STAFF_BOOKS_ROLE}
CS_ROLES = {"view": "CS Trainee", "prepare": STAFF_CS_ROLE, "full": STAFF_CS_ROLE}
ARTICLE_ROLE = "Practice Article"
MANAGER_ROLE = "Practice Manager"
_RANK = {level: i for i, level in enumerate(ACCESS_LEVELS)}


async def partner_ids(db: AsyncSession, firm_id: uuid.UUID) -> set[uuid.UUID]:
    return set(
        (
            await db.scalars(
                select(UserRole.user_id).where(UserRole.company_id == firm_id, UserRole.role == "System Manager")
            )
        ).all()
    )


async def is_partner(db: AsyncSession, user: CurrentUser, firm_id: uuid.UUID) -> bool:
    from app.services.organisation import is_admin  # noqa: PLC0415

    return await is_admin(db, user, firm_id)


async def _firm_permission(db: AsyncSession, user: CurrentUser, firm_id: uuid.UUID, doctype: str, action: str) -> bool:
    if await is_partner(db, user, firm_id):
        return True
    return user.company_id == firm_id and await has_permission(db, user, doctype, action)


async def can_see_all(db: AsyncSession, user: CurrentUser, firm_id: uuid.UUID) -> bool:
    """Partners and Practice Managers see every client, not just their own."""
    return await _firm_permission(db, user, firm_id, "All Practice Clients", "read")


async def can_assign(db: AsyncSession, user: CurrentUser, firm_id: uuid.UUID) -> bool:
    """Partners and Practice Managers decide who works on which client, and at what level."""
    return await _firm_permission(db, user, firm_id, "Client Assignment", "write")


async def _firm_roles(db: AsyncSession, firm_id: uuid.UUID, user_ids: set[uuid.UUID]) -> dict[uuid.UUID, set[str]]:
    out: dict[uuid.UUID, set[str]] = {u: set() for u in user_ids}
    for uid, role in (await db.execute(select(UserRole.user_id, UserRole.role).where(
            UserRole.company_id == firm_id, UserRole.user_id.in_(user_ids)))).all():
        out[uid].add(role)
    return out


def max_level(firm_roles: set[str]) -> str:
    """An Article (and nothing more senior) works at View or Prepare only."""
    if ARTICLE_ROLE in firm_roles and not firm_roles & {"System Manager", MANAGER_ROLE, "Practice Staff"}:
        return "prepare"
    return "full"


async def assigned_client_ids(db: AsyncSession, firm_id: uuid.UUID, user_id: uuid.UUID) -> set[uuid.UUID]:
    return set(
        (
            await db.scalars(
                select(PracticeClientMember.practice_client_id).where(
                    PracticeClientMember.company_id == firm_id, PracticeClientMember.user_id == user_id
                )
            )
        ).all()
    )


async def can_see(db: AsyncSession, user: CurrentUser, client: PracticeClient) -> bool:
    if client.relationship != "self" and await can_see_all(db, user, client.company_id):
        return True
    if await is_partner(db, user, client.company_id):
        return True
    if client.relationship == "self":
        # A business's own checklist: everyone on its team (an own role there, not a
        # role projected for a visiting advisor).
        from app.services.organisation import DELEGATED_ROLES  # noqa: PLC0415

        roles = set(
            (
                await db.scalars(
                    select(UserRole.role).where(UserRole.user_id == user.id, UserRole.company_id == client.company_id)
                )
            ).all()
        )
        return bool(roles - DELEGATED_ROLES)
    return client.id in await assigned_client_ids(db, client.company_id, user.id)


async def members(db: AsyncSession, client: PracticeClient) -> set[uuid.UUID]:
    return set(await member_levels(db, client))


async def member_levels(db: AsyncSession, client: PracticeClient) -> dict[uuid.UUID, str]:
    return dict(
        (
            await db.execute(
                select(PracticeClientMember.user_id, PracticeClientMember.access_level).where(
                    PracticeClientMember.practice_client_id == client.id)
            )
        ).all()
    )


async def team_for_client(db: AsyncSession, client: PracticeClient) -> list[ClientTeamMemberOut]:
    """Every practice member, with whether they are on this client."""
    from app.services.organisation import org_type, profile_of  # noqa: PLC0415

    kind = await org_type(db, client.company_id)
    on_client = await member_levels(db, client)
    rows = (
        await db.execute(
            select(User, UserRole.role).join(UserRole, UserRole.user_id == User.id).where(
                UserRole.company_id == client.company_id
            )
        )
    ).all()
    by_user: dict[uuid.UUID, tuple[User, set[str]]] = {}
    for u, role in rows:
        by_user.setdefault(u.id, (u, set()))[1].add(role)
    out = []
    for u, roles in by_user.values():
        profile = profile_of(kind, roles)
        if profile is None or not u.is_active:
            continue
        cap = "full" if profile.admin else max_level(roles)
        out.append(ClientTeamMemberOut(user_id=u.id, full_name=u.full_name, email=u.email,
                                       profile=profile.key, assigned=u.id in on_client,
                                       access_level="full" if profile.admin else on_client.get(u.id, cap),
                                       max_level=cap))
    return sorted(out, key=lambda m: (not m.assigned, m.full_name.lower()))


async def set_client_team(
    db: AsyncSession, client: PracticeClient, levels: dict[uuid.UUID, str | None], actor: CurrentUser
) -> None:
    """Who works on this client and at what level. A level of ``None`` (the older
    ``user_ids`` form) keeps a person's current level, or gives the highest they may have."""
    firm_id = client.company_id
    if not await can_assign(db, actor, firm_id):
        raise PermissionDeniedError("Only a partner or practice manager can change who works on a client")
    if client.relationship == "self":
        raise ValidationError("A business's own checklist has no practice team")
    roles = await _firm_roles(db, firm_id, set(levels))
    if any(not r for r in roles.values()):
        raise ValidationError("Only members of your practice can be assigned", field="user_ids")
    before = await member_levels(db, client)
    wanted: dict[uuid.UUID, str] = {}
    for uid, level in levels.items():
        cap = max_level(roles[uid])
        level = level or before.get(uid) or cap
        if level not in ACCESS_LEVELS:
            raise ValidationError(f"Unknown level {level!r}: view, prepare or full", field="members")
        if _RANK[level] > _RANK[cap]:
            raise ValidationError("An article works at View or Prepare, not Full", field="members")
        wanted[uid] = level

    await db.execute(delete(PracticeClientMember).where(PracticeClientMember.practice_client_id == client.id))
    for uid, level in wanted.items():
        db.add(PracticeClientMember(company_id=firm_id, practice_client_id=client.id, user_id=uid,
                                    access_level=level, owner=actor.id, modified_by=actor.id))
    await db.flush()
    await sync_access(db, client, affected=set(before) | set(wanted))
    await log_audit(db, doctype="Practice Client Team", document_id=client.id, action="UPDATE", user_id=actor.id,
                    company_id=firm_id,
                    data_before={"members": {str(u): lv for u, lv in sorted(before.items(), key=str)}},
                    data_after={"user_ids": sorted(str(u) for u in wanted),
                                "members": {str(u): lv for u, lv in sorted(wanted.items(), key=str)}})
    await db.commit()
    await _alert_team_change(db, client, firm_id, added=[u for u in wanted if u not in before],
                             removed=len([u for u in before if u not in wanted]), actor=actor)


async def _alert_team_change(db: AsyncSession, client: PracticeClient, firm_id: uuid.UUID, *,
                             added: list[uuid.UUID], removed: int, actor: CurrentUser) -> None:
    """Reminders plan §5.6: tell new team members, and the business's owners when the practice
    changed who works on their books (only for a business that appointed the practice)."""
    from app.models.core import Company  # noqa: PLC0415
    from app.services.reminders import alerts  # noqa: PLC0415

    if not added and not removed:
        return
    try:
        firm = await db.get(Company, firm_id)
        client_company = client.books_company_id if client.engagement_id else None
        await alerts.added_to_client_team(
            client_company or client.id, client.client_name, [u for u in added if u != actor.id], firm_id,
            firm.company_name if firm else "Your practice", removed=removed if client_company else 0,
            notify_business=client_company is not None,
        )
    except Exception:  # noqa: BLE001 - an alert never fails the change
        pass


async def remove_from_all_clients(
    db: AsyncSession, firm_id: uuid.UUID, user_id: uuid.UUID, actor: CurrentUser
) -> None:
    clients = (
        await db.scalars(
            select(PracticeClient).join(
                PracticeClientMember, PracticeClientMember.practice_client_id == PracticeClient.id
            ).where(PracticeClientMember.company_id == firm_id, PracticeClientMember.user_id == user_id)
        )
    ).all()
    await db.execute(
        delete(PracticeClientMember).where(
            PracticeClientMember.company_id == firm_id, PracticeClientMember.user_id == user_id
        )
    )
    await db.flush()
    for client in clients:
        await sync_access(db, client, affected={user_id})
    _ = actor


async def sync_access(db: AsyncSession, client: PracticeClient, *, affected: set[uuid.UUID]) -> None:
    """Recompute every access this client's team implies for the ``affected`` users."""
    firm_id = client.company_id
    partners = await partner_ids(db, firm_id)
    team = await member_levels(db, client)

    if client.relationship == "managed" and client.books_company_id:
        books_roles = set(BOOKS_ROLES.values())
        for uid in affected - partners:
            want = BOOKS_ROLES[team[uid]] if uid in team else None
            held = set((await db.scalars(select(UserRole.role).where(
                UserRole.user_id == uid, UserRole.company_id == client.books_company_id,
                UserRole.role.in_(books_roles)))).all())
            if held - {want}:
                await db.execute(delete(UserRole).where(
                    UserRole.user_id == uid, UserRole.company_id == client.books_company_id,
                    UserRole.role.in_(held - {want})))
            if want is not None and want not in held:
                db.add(UserRole(user_id=uid, role=want, company_id=client.books_company_id))
        await db.flush()

    if client.relationship == "managed" and client.secretarial_entity_id:
        for uid in affected - partners:
            await _sync_staff_entities(db, firm_id, uid)

    if client.relationship == "connected" and client.engagement_id:
        levels = {uid: level for uid, level in team.items() if uid not in partners}
        await _sync_engagement(client, granted=set(team) | partners, levels=levels)


async def _sync_staff_entities(db: AsyncSession, firm_id: uuid.UUID, user_id: uuid.UUID) -> None:
    rows = (
        await db.execute(
            select(PracticeClient.secretarial_entity_id, PracticeClientMember.access_level)
            .join(PracticeClientMember, PracticeClientMember.practice_client_id == PracticeClient.id)
            .where(
                PracticeClientMember.company_id == firm_id, PracticeClientMember.user_id == user_id,
                PracticeClient.relationship == "managed", PracticeClient.secretarial_entity_id.is_not(None),
            )
        )
    ).all()
    entity_ids = {entity_id for entity_id, _ in rows}
    await db.execute(delete(UserEntityAccess).where(
        UserEntityAccess.company_id == firm_id, UserEntityAccess.user_id == user_id,
        UserEntityAccess.source == "manual"))
    await db.execute(delete(UserRole).where(
        UserRole.user_id == user_id, UserRole.company_id == firm_id, UserRole.role.in_(set(CS_ROLES.values()))))
    await db.flush()
    for entity_id in entity_ids:
        db.add(UserEntityAccess(company_id=firm_id, user_id=user_id, entity_id=entity_id, source="manual"))
    if rows:
        strongest = max((level for _, level in rows), key=_RANK.__getitem__)
        db.add(UserRole(user_id=user_id, role=CS_ROLES[strongest], company_id=firm_id))
    await db.flush()


async def _sync_engagement(
    client: PracticeClient, *, granted: set[uuid.UUID], levels: dict[uuid.UUID, str] | None = None
) -> None:
    """Re-point a connected client's grant at the practice's current team, each person at their
    level (partners are always full). Runs in the client's tenant: the entity-access rows it
    rewrites belong there."""
    async with async_session_factory() as cdb:
        engagement = None
        if client.engagement_id is not None:
            # Look the grant up from the practice's side first to learn the client tenant.
            await set_company_context(cdb, client.company_id)
            engagement = await cdb.get(Engagement, client.engagement_id)
        if engagement is None or engagement.status == "ended":
            return
        await set_company_context(cdb, engagement.client_company_id)
        engagement = await cdb.get(Engagement, client.engagement_id, populate_existing=True)
        assert engagement is not None
        new = sorted(granted, key=str)
        new_levels = {str(u): lv for u, lv in sorted((levels or {}).items(), key=lambda x: str(x[0]))
                      if u in granted and lv != "full"}
        before = set(engagement_service._user_ids(engagement))
        if before == set(new) and (engagement.member_levels or {}) == new_levels:
            return
        added = [u for u in new if u not in before]
        await engagement_service._clear_roles(cdb, engagement)
        engagement.granted_user_ids = [str(u) for u in new]
        engagement.member_levels = new_levels
        if engagement.status == "active":
            engagement.projected_roles = await engagement_service._project_roles(cdb, engagement)
        await log_audit(cdb, doctype="Engagement", document_id=engagement.id, action="UPDATE",
                        user_id=None, company_id=engagement.client_company_id,
                        data_after={"granted_user_ids": engagement.granted_user_ids,
                                    "member_levels": new_levels, "changed_by": "advisor practice"})
        await cdb.commit()
        if added and engagement.status == "active":
            # The business sees every name on its Advisors page; it is also told when the
            # practice adds someone (docs/CA_CS_ADVISOR_CONSENT_PLAN.md D5).
            from app.services.practice.engagement_changes import notify_new_people  # noqa: PLC0415

            await notify_new_people(cdb, engagement, added)


async def ensure_partner_books_access(db: AsyncSession, client: PracticeClient, user: CurrentUser) -> None:
    """A partner opening a managed client's books gets System Manager there if they lack it."""
    if client.relationship != "managed" or client.books_company_id is None:
        return
    if not await is_partner(db, user, client.company_id):
        return
    has = await db.scalar(select(UserRole.id).where(
        UserRole.user_id == user.id, UserRole.company_id == client.books_company_id).limit(1))
    if has is None:
        db.add(UserRole(user_id=user.id, role="System Manager", company_id=client.books_company_id))
        await db.commit()
