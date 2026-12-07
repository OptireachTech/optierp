"""Who in the practice works on which client, and the access that follows from it.

docs/CA_CS_CLIENT_ONBOARDING_PLAN.md section 12.3. The assignment rows
(``practice_client_members``) are the source of truth; every access below is a
**projection** recomputed from them, the same discipline ``engagement._resync_roles``
uses, so changing a team can never leave stale access behind:

* **Partners** (System Manager of the practice) see every client. On a *managed* client
  they get System Manager in its books company the first time they open it, so a second
  partner is not locked out of books the first one created.
* **Staff on a managed client with books** get ``Practice Accountant`` in that company.
* **Staff on a managed client with a secretarial entity** (which lives in the practice's
  own tenant) get ``CS Associate`` in the practice *and* a ``manual`` entity-access row per
  assigned entity. The rows are what confine them: a user with any row sees only those
  entities. The role is only held while at least one row exists, so an unassigned staff
  member is never left unrestricted.
* **Staff on a connected client** are added to the engagement's granted users, and the
  grant is re-projected in the client's tenant. The business consented to the practice;
  which of the practice's people do the work is the practice's call, and the business
  sees every name on its Advisors page. Scope and access level stay client-only.
"""

from __future__ import annotations

import uuid

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import async_session_factory, set_company_context
from app.core.exceptions import PermissionDeniedError, ValidationError
from app.core.security import CurrentUser
from app.models.core import User, UserRole
from app.models.practice import PracticeClient, PracticeClientMember
from app.models.secretarial import Engagement, UserEntityAccess
from app.schemas.organisation import ClientTeamMemberOut
from app.services.audit import log_audit
from app.services.secretarial import engagement as engagement_service

STAFF_BOOKS_ROLE = "Practice Accountant"
STAFF_CS_ROLE = "CS Associate"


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
    return set(
        (
            await db.scalars(
                select(PracticeClientMember.user_id).where(PracticeClientMember.practice_client_id == client.id)
            )
        ).all()
    )


async def team_for_client(db: AsyncSession, client: PracticeClient) -> list[ClientTeamMemberOut]:
    """Every practice member, with whether they are on this client."""
    from app.services.organisation import org_type, profile_of  # noqa: PLC0415

    kind = await org_type(db, client.company_id)
    on_client = await members(db, client)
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
        out.append(ClientTeamMemberOut(user_id=u.id, full_name=u.full_name, email=u.email,
                                       profile=profile.key, assigned=u.id in on_client))
    return sorted(out, key=lambda m: (not m.assigned, m.full_name.lower()))


async def set_client_team(
    db: AsyncSession, client: PracticeClient, user_ids: list[uuid.UUID], actor: CurrentUser
) -> None:
    firm_id = client.company_id
    if not await is_partner(db, actor, firm_id):
        raise PermissionDeniedError("Only a partner can change who works on a client")
    if client.relationship == "self":
        raise ValidationError("A business's own checklist has no practice team")
    wanted = set(user_ids)
    in_firm = set(
        (await db.scalars(select(UserRole.user_id).where(UserRole.company_id == firm_id,
                                                         UserRole.user_id.in_(wanted)))).all()
    )
    if wanted - in_firm:
        raise ValidationError("Only members of your practice can be assigned", field="user_ids")

    before = await members(db, client)
    await db.execute(delete(PracticeClientMember).where(PracticeClientMember.practice_client_id == client.id))
    for uid in wanted:
        db.add(PracticeClientMember(company_id=firm_id, practice_client_id=client.id, user_id=uid,
                                    owner=actor.id, modified_by=actor.id))
    await db.flush()
    await sync_access(db, client, affected=before | wanted)
    await log_audit(db, doctype="Practice Client Team", document_id=client.id, action="UPDATE", user_id=actor.id,
                    company_id=firm_id, data_after={"user_ids": sorted(str(u) for u in wanted)})
    await db.commit()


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
    team = await members(db, client)

    if client.relationship == "managed" and client.books_company_id:
        for uid in affected - partners:
            has = await db.scalar(select(UserRole.id).where(
                UserRole.user_id == uid, UserRole.company_id == client.books_company_id,
                UserRole.role == STAFF_BOOKS_ROLE))
            if uid in team and has is None:
                db.add(UserRole(user_id=uid, role=STAFF_BOOKS_ROLE, company_id=client.books_company_id))
            elif uid not in team and has is not None:
                await db.execute(delete(UserRole).where(
                    UserRole.user_id == uid, UserRole.company_id == client.books_company_id,
                    UserRole.role == STAFF_BOOKS_ROLE))
        await db.flush()

    if client.relationship == "managed" and client.secretarial_entity_id:
        for uid in affected - partners:
            await _sync_staff_entities(db, firm_id, uid)

    if client.relationship == "connected" and client.engagement_id:
        await _sync_engagement(client, granted=team | partners)


async def _sync_staff_entities(db: AsyncSession, firm_id: uuid.UUID, user_id: uuid.UUID) -> None:
    entity_ids = set(
        (
            await db.scalars(
                select(PracticeClient.secretarial_entity_id)
                .join(PracticeClientMember, PracticeClientMember.practice_client_id == PracticeClient.id)
                .where(
                    PracticeClientMember.company_id == firm_id, PracticeClientMember.user_id == user_id,
                    PracticeClient.relationship == "managed", PracticeClient.secretarial_entity_id.is_not(None),
                )
            )
        ).all()
    )
    await db.execute(delete(UserEntityAccess).where(
        UserEntityAccess.company_id == firm_id, UserEntityAccess.user_id == user_id,
        UserEntityAccess.source == "manual"))
    await db.execute(delete(UserRole).where(
        UserRole.user_id == user_id, UserRole.company_id == firm_id, UserRole.role == STAFF_CS_ROLE))
    await db.flush()
    for entity_id in entity_ids:
        db.add(UserEntityAccess(company_id=firm_id, user_id=user_id, entity_id=entity_id, source="manual"))
    if entity_ids:
        db.add(UserRole(user_id=user_id, role=STAFF_CS_ROLE, company_id=firm_id))
    await db.flush()


async def _sync_engagement(client: PracticeClient, *, granted: set[uuid.UUID]) -> None:
    """Re-point a connected client's grant at the practice's current team. Runs in the
    client's tenant: the entity-access rows it rewrites belong there."""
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
        before = set(engagement_service._user_ids(engagement))
        if before == set(new):
            return
        added = [u for u in new if u not in before]
        await engagement_service._clear_roles(cdb, engagement)
        engagement.granted_user_ids = [str(u) for u in new]
        if engagement.status == "active":
            engagement.projected_roles = await engagement_service._project_roles(cdb, engagement)
        await log_audit(cdb, doctype="Engagement", document_id=engagement.id, action="UPDATE",
                        user_id=None, company_id=engagement.client_company_id,
                        data_after={"granted_user_ids": engagement.granted_user_ids,
                                    "changed_by": "advisor practice"})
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
