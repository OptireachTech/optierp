"""Connecting a practice to a business that is already on OptiERP.

docs/CA_CS_CLIENT_ONBOARDING_PLAN.md section 12.2. A thin layer over the existing engagement
handshake (``services.secretarial.invitations`` / ``engagement``), in the words a practice
and a business use:

* the **practice** asks for a *connection code* for the services it will provide; this is
  a firm-issued invitation whose scope and access follow from the services;
* the **business** previews the code (the plain-language access summary), accepts it on
  its Advisors page, and can end the access at any time.

Consent is unchanged: nothing goes live until the business accepts, and only the
business can end or re-scope a grant. On acceptance the practice's list gains a
``connected`` client automatically (``sync_connected``), which works exactly like a
managed one: checklist, tie-out, "Setup" into the books, team assignment.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError, PermissionDeniedError, ValidationError
from app.core.security import CurrentUser
from app.models.core import User
from app.models.practice import AdvisorConsent, PracticeClient
from app.models.secretarial import Engagement, SecretarialEntity
from app.schemas.organisation import (
    AdvisorOut,
    AdvisorPersonOut,
    AdvisorPreviewOut,
    ConnectionCodeIn,
    ConnectionCodeOut,
)
from app.schemas.secretarial import EngagementEndIn, EngagementInvitationCreate, EngagementRedeemIn
from app.services import module_flags as module_flags_service
from app.services.secretarial import engagement as engagement_service
from app.services.secretarial import entity as entity_service
from app.services.secretarial import invitations as invitation_service

BOOKS_SERVICES = frozenset({"books", "gst", "tds", "itr"})
_SERVICES_FOR_SCOPE = {
    "accounting": ["books", "gst", "tds", "itr"],
    "secretarial": ["secretarial"],
    "both": ["books", "gst", "tds", "itr", "secretarial"],
}


def _summary_lines(grant: object) -> list[str]:
    s = engagement_service.access_summary(grant)
    lines = [s.secretarial, s.financial, s.banking, *s.warnings]
    return [line for line in lines if line and "not part of this engagement" not in line.lower()]


# --- practice side -------------------------------------------------------------------


async def create_code(db: AsyncSession, payload: ConnectionCodeIn, user: CurrentUser) -> ConnectionCodeOut:
    from app.services.practice.assignments import is_partner  # noqa: PLC0415

    if user.company_id is None or not await is_partner(db, user, user.company_id):
        raise PermissionDeniedError("Only a partner can connect a business")
    services = set(payload.services)
    books = bool(services & BOOKS_SERVICES)
    secretarial = "secretarial" in services
    scope = "both" if books and secretarial else ("accounting" if books else "secretarial")
    message = payload.message or (
        "We would like to work on your "
        + ("books and secretarial records" if scope == "both" else
           "books" if scope == "accounting" else "secretarial records")
        + " in OptiERP."
    )
    invitation, code = await invitation_service.issue(
        db,
        EngagementInvitationCreate(
            side="firm",
            scope=scope,
            secretarial_access="write",
            financial_access="ledger_write" if books else "none",
            include_banking=books,
            expires_in_days=14,
            message=message,
        ),
        user,
    )
    return ConnectionCodeOut(code=code, expires_at=invitation.expires_at, scope=scope,
                             summary="; ".join(_summary_lines(invitation)))


async def sync_connected(db: AsyncSession, firm_id: uuid.UUID, user: CurrentUser) -> None:
    """Give every accepted connection a practice-client row, and archive ended ones."""
    engagements = (
        await db.scalars(select(Engagement).where(Engagement.firm_company_id == firm_id))
    ).all()
    if not engagements:
        return
    rows = {
        pc.engagement_id: pc
        for pc in (
            await db.scalars(
                select(PracticeClient).where(
                    PracticeClient.company_id == firm_id, PracticeClient.engagement_id.is_not(None)
                )
            )
        ).all()
    }
    names = set(
        (await db.scalars(select(PracticeClient.client_name).where(PracticeClient.company_id == firm_id))).all()
    )
    changed = False
    for e in engagements:
        row = rows.get(e.id)
        if row is None and e.status in ("active", "suspended"):
            name = e.client_name or "Connected business"
            if name in names:
                name = f"{name} (connected)"
            names.add(name)
            accounting = e.scope in ("accounting", "both")
            secretarial = e.scope in ("secretarial", "both")
            db.add(
                PracticeClient(
                    company_id=firm_id, client_name=name, constitution="company",
                    # What the owner consented to; older grants (codes) only know their scope.
                    services=list(e.services or _SERVICES_FOR_SCOPE.get(e.scope, ["books"])),
                    books_company_id=e.client_company_id if accounting else None,
                    secretarial_entity_id=e.entity_id if secretarial else None,
                    relationship="connected", engagement_id=e.id, owner=user.id, modified_by=user.id,
                )
            )
            changed = True
        elif row is not None and e.status == "ended" and row.status != "archived":
            row.status = "archived"
            changed = True
        elif row is not None and e.status in ("active", "suspended") and e.services                 and list(row.services or []) != list(e.services):
            # The owner narrowed the access, or added a service the practice accepted (§6.7).
            row.services = list(e.services)
            changed = True
    if changed:
        await db.commit()


# --- business side -------------------------------------------------------------------


async def preview(isolated_db: AsyncSession, code: str) -> AdvisorPreviewOut:
    invitation = await invitation_service.resolve(isolated_db, code)
    if invitation.side != "firm":
        raise ValidationError("This code is not a connection code from a practice")
    return AdvisorPreviewOut(firm_name=invitation.issued_by_name, scope=invitation.scope,
                             summary=_summary_lines(invitation), message=invitation.message)


async def own_entity(db: AsyncSession, company_id: uuid.UUID, user: CurrentUser) -> uuid.UUID:
    await entity_service.ensure_bootstrap(db, company_id, user)
    entity_id = await db.scalar(
        select(SecretarialEntity.id).where(
            SecretarialEntity.company_id == company_id, SecretarialEntity.linked_company_id == company_id
        ).limit(1)
    )
    if entity_id is None:
        raise ValidationError("Only a business can give a practice access")
    return entity_id


async def accept(
    db: AsyncSession, isolated_db: AsyncSession, code: str, user: CurrentUser
) -> Engagement:
    """The business consents. ``isolated_db`` is the unscoped session the redeem path
    needs (see ``services.secretarial.invitations``)."""
    if user.company_id is None:
        raise ValidationError("No organisation is open")
    invitation = await invitation_service.resolve(isolated_db, code)
    if invitation.side != "firm":
        raise ValidationError("This code is not a connection code from a practice")
    entity_id = await own_entity(db, user.company_id, user)
    if invitation.scope in ("secretarial", "both"):
        await module_flags_service.update_module_flags(db, user.company_id, {"secretarial": True})
        await db.commit()
    return await invitation_service.redeem(isolated_db, EngagementRedeemIn(code=code, entity_id=entity_id), user)


async def list_advisors(db: AsyncSession, user: CurrentUser) -> list[AdvisorOut]:
    assert user.company_id is not None
    grants = (
        await db.scalars(
            select(Engagement)
            .where(Engagement.client_company_id == user.company_id, Engagement.status != "ended")
            .order_by(Engagement.creation.desc())
        )
    ).all()
    consent_ids = [g.consent_id for g in grants if g.consent_id]
    references = (
        dict((await db.execute(
            select(AdvisorConsent.id, AdvisorConsent.reference).where(AdvisorConsent.id.in_(consent_ids))
        )).all())
        if consent_ids else {}
    )
    out = []
    for g in grants:
        ids = [uuid.UUID(u) for u in (g.granted_user_ids or [])]
        people = (await db.scalars(select(User).where(User.id.in_(ids)))).all() if ids else []
        out.append(AdvisorOut(
            engagement_id=g.id, firm_name=g.firm_name, scope=g.scope, status=g.status,
            summary=_summary_lines(g), people=[f"{p.full_name} <{p.email}>" for p in people],
            team=[AdvisorPersonOut(name=p.full_name, email=p.email,
                                   access_level=engagement_service.member_level(g, p.id))
                  for p in people],
            since=g.accepted_at, services=list(g.services or _SERVICES_FOR_SCOPE.get(g.scope, [])),
            services_recorded=g.services is not None,
            consent_reference=references.get(g.consent_id) if g.consent_id else None,
            firm_company_id=g.firm_company_id, include_banking=g.include_banking, ends_on=g.ends_on,
        ))
    return out


async def end_advisor(db: AsyncSession, engagement_id: uuid.UUID, reason: str, user: CurrentUser) -> None:
    assert user.company_id is not None
    from app.services.practice.access_requests import withdraw_consent  # noqa: PLC0415 — avoids a cycle

    grant = await db.get(Engagement, engagement_id)
    if grant is None or grant.client_company_id != user.company_id:
        raise NotFoundError("Advisor not found")
    await engagement_service.end_engagement(db, engagement_id, EngagementEndIn(ended_reason=reason), user)
    grant = await db.get(Engagement, engagement_id)
    if grant is not None:
        await withdraw_consent(db, grant, reason)
