"""Own documents only: who an owner has limited, and setting it (plan §20, Phase 6).

The limiting itself is Postgres's (migration 0133's restrictive policies, armed per request by
``get_tenant_db``); this module only keeps ``member_document_scopes`` and audits changes.
"""

from __future__ import annotations

import uuid

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.document_scopes import OWN_DOCUMENT_AREAS
from app.core.exceptions import ValidationError
from app.core.permissions import SUPERUSER_ROLE
from app.core.security import CurrentUser
from app.models.core import MemberDocumentScope, User, UserRole
from app.services.audit import log_audit


async def scopes_in(db: AsyncSession, company_id: uuid.UUID) -> dict[uuid.UUID, list[str]]:
    """``{user_id: [area, ...]}`` for everyone limited in this company."""
    out: dict[uuid.UUID, list[str]] = {}
    for user_id, area in (await db.execute(
        select(MemberDocumentScope.user_id, MemberDocumentScope.area)
        .where(MemberDocumentScope.company_id == company_id)
        .order_by(MemberDocumentScope.area)
    )).all():
        out.setdefault(user_id, []).append(area)
    return out


async def set_member_scope(db: AsyncSession, member_id: uuid.UUID, areas: list[str], user: CurrentUser) -> list[str]:
    """Limit a team member to their own documents in ``areas`` (empty: no limit). Owners and
    partners of a business only; never an owner."""
    from app.services.organisation import DELEGATED_ROLES, PRACTICE_TYPES, _require_admin, org_type  # noqa: PLC0415

    company_id = await _require_admin(db, user)
    if await org_type(db, company_id) in PRACTICE_TYPES:
        raise ValidationError("Own documents only is for a business's own team")
    unknown = set(areas) - set(OWN_DOCUMENT_AREAS)
    if unknown:
        raise ValidationError(f"Unknown area: {', '.join(sorted(unknown))}", field="areas")
    roles = set((await db.scalars(select(UserRole.role).where(
        UserRole.user_id == member_id, UserRole.company_id == company_id))).all())
    if not roles - DELEGATED_ROLES or await db.get(User, member_id) is None:
        raise ValidationError("This person is not on your team")
    wanted = sorted(set(areas))
    if wanted and SUPERUSER_ROLE in roles:
        raise ValidationError("An owner always sees every document")

    before = (await scopes_in(db, company_id)).get(member_id, [])
    if before != wanted:
        await db.execute(delete(MemberDocumentScope).where(
            MemberDocumentScope.company_id == company_id, MemberDocumentScope.user_id == member_id,
            MemberDocumentScope.area.not_in(wanted)))
        for area in set(wanted) - set(before):
            db.add(MemberDocumentScope(company_id=company_id, user_id=member_id, area=area,
                                       owner=user.id, modified_by=user.id))
        await log_audit(db, doctype="Member Document Scope", document_id=member_id, action="UPDATE",
                        user_id=user.id, company_id=company_id,
                        data_before={"own_documents": before}, data_after={"own_documents": wanted})
        await db.commit()
    return wanted
