"""Delegation: granting a firm — a CS practice, a Chartered Accountant, or both
(``scope``) — access to one entity, and taking it back.

Read the module docstring of ``services.secretarial.engagement`` before changing
anything here — the authorization rules are load-bearing.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_isolated_db
from app.core.permissions import require_permission
from app.core.rate_limit import rate_limit_invitation_redeem
from app.core.security import CurrentUser, get_tenant_db
from app.schemas.common import ListResponse
from app.schemas.secretarial import (
    AccessActivityRow,
    AccessSummary,
    EngagementCreate,
    EngagementEndIn,
    EngagementInvitationCreate,
    EngagementInvitationIssued,
    EngagementInvitationPreview,
    EngagementInvitationResponse,
    EngagementRedeemIn,
    EngagementResponse,
    EngagementSuspendIn,
    EngagementUpdate,
    PracticeClientRow,
    PracticeClientUpdate,
)
from app.services.secretarial import access_log
from app.services.secretarial import engagement as service
from app.services.secretarial import invitations as invitation_service
from app.services.secretarial import roster as roster_service

router = APIRouter(prefix="/secretarial", tags=["secretarial: delegation"])

DOCTYPE = "Engagement"
# A separate doctype on purpose. "Company Secretary" deliberately holds only read on
# Engagement — delegation is granted and revoked by whoever owns the data, never by
# the firm — so reusing it here would make the firm side of the handshake
# unreachable by exactly the role that needs it. Issuing an invitation is not
# granting access: the client still has to redeem, or to have issued it themselves.
INVITATION_DOCTYPE = "Engagement Invitation"


@router.post(
    "/engagements",
    response_model=EngagementResponse,
    status_code=201,
    summary="Grant a firm access to one of your entities",
    description=(
        "Issued by the **client**. Creates the grant in `pending` state — no access is "
        "given until it is activated. Scoped to a single entity; engaging a firm for one "
        "subsidiary never exposes the rest of the group."
    ),
)
async def create_engagement(
    payload: EngagementCreate,
    current_user: Annotated[CurrentUser, Depends(require_permission(DOCTYPE, "create"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> EngagementResponse:
    return EngagementResponse.model_validate(
        await service.create_engagement(db, payload, current_user)
    )


@router.get(
    "/engagements",
    response_model=ListResponse[EngagementResponse],
    summary="Engagements you granted or hold",
    description="`direction=granted` — engagements over your own entities. "
    "`direction=held` — clients who have engaged you. Default returns both.",
)
async def list_engagements(
    current_user: Annotated[CurrentUser, Depends(require_permission(DOCTYPE, "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
    direction: Annotated[str, Query(pattern="^(all|granted|held)$")] = "all",
    status: str | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 50,
) -> ListResponse[EngagementResponse]:
    assert current_user.company_id is not None
    items, total = await service.list_engagements(
        db,
        current_user.company_id,
        direction=direction,
        status=status,
        page=page,
        page_size=page_size,
    )
    return ListResponse(
        items=[EngagementResponse.model_validate(e) for e in items],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/engagements/{engagement_id}",
    response_model=EngagementResponse,
    summary="Fetch one engagement",
)
async def get_engagement(
    engagement_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(require_permission(DOCTYPE, "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> EngagementResponse:
    assert current_user.company_id is not None
    return EngagementResponse.model_validate(
        await service.get_engagement(db, engagement_id, current_user.company_id)
    )


@router.get(
    "/engagements/{engagement_id}/access-summary",
    response_model=AccessSummary,
    summary="What this grant actually permits, in plain words",
    description=(
        "Shown to the client before they accept. `ledger_read` is the default, which "
        "means a client could otherwise hand over their whole book of accounts by "
        "clicking Accept on a screen full of enum names."
    ),
)
async def access_summary(
    engagement_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(require_permission(DOCTYPE, "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> AccessSummary:
    assert current_user.company_id is not None
    engagement = await service.get_engagement(db, engagement_id, current_user.company_id)
    return service.access_summary(engagement)


@router.post(
    "/engagements/{engagement_id}/activate",
    response_model=EngagementResponse,
    summary="Activate a grant",
    description="Projects company-scoped roles onto the named users at the firm. They can "
    "then switch into this company; until now they could not.",
)
async def activate_engagement(
    engagement_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(require_permission(DOCTYPE, "submit"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> EngagementResponse:
    return EngagementResponse.model_validate(
        await service.activate_engagement(db, engagement_id, current_user)
    )


@router.patch(
    "/engagements/{engagement_id}",
    response_model=EngagementResponse,
    summary="Change the scope of a grant",
    description="If the grant is live, roles are re-projected immediately — narrowing "
    "access takes effect now, not at next login.",
)
async def update_engagement(
    engagement_id: uuid.UUID,
    payload: EngagementUpdate,
    current_user: Annotated[CurrentUser, Depends(require_permission(DOCTYPE, "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> EngagementResponse:
    return EngagementResponse.model_validate(
        await service.update_engagement(db, engagement_id, payload, current_user)
    )


@router.get(
    "/engagements/{engagement_id}/activity",
    response_model=list[AccessActivityRow],
    summary="What this firm has actually done in your account",
    description=(
        "The other half of plan §2.2.1's bargain: a client told that a firm can read "
        "their books is also told what the firm read. Coarse by design — 'general "
        "ledger queried', not which rows — because a row-level log of a ledger is one "
        "nobody can answer a question from, and a second permanent copy of the data.\n\n"
        "Writes appear here too, carrying the same `acting_company_id`, so one list "
        "answers 'what has my CS been doing' for reads and changes alike."
    ),
)
async def engagement_activity(
    engagement_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(require_permission(DOCTYPE, "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[AccessActivityRow]:
    assert current_user.company_id is not None
    engagement = await service.get_engagement(db, engagement_id, current_user.company_id)
    rows = await access_log.activity(
        db,
        company_id=engagement.client_company_id,
        firm_company_id=engagement.firm_company_id,
        limit=limit,
    )
    return [
        AccessActivityRow(
            at=row.creation,
            action=row.action,
            what=row.doctype,
            document_id=row.document_id,
            user_id=row.user_id,
        )
        for row in rows
    ]


@router.post(
    "/engagements/{engagement_id}/suspend",
    response_model=EngagementResponse,
    summary="Pause a grant without ending it",
    description=(
        "Access is withdrawn exactly as it is on revoke, but the relationship, its "
        "history and its roster row survive, and resuming is one click. The middle "
        "state a fee dispute or a change of partner actually calls for."
    ),
)
async def suspend_engagement(
    engagement_id: uuid.UUID,
    payload: EngagementSuspendIn,
    current_user: Annotated[CurrentUser, Depends(require_permission(DOCTYPE, "submit"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> EngagementResponse:
    return EngagementResponse.model_validate(
        await service.suspend_engagement(db, engagement_id, payload, current_user)
    )


@router.post(
    "/engagements/{engagement_id}/resume",
    response_model=EngagementResponse,
    summary="Restore a suspended grant",
    description="Re-projects the same roles on the same terms. Client side only, like every "
    "other change to a grant.",
)
async def resume_engagement(
    engagement_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(require_permission(DOCTYPE, "submit"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> EngagementResponse:
    return EngagementResponse.model_validate(
        await service.resume_engagement(db, engagement_id, current_user)
    )


# --- Invitations: the two-sided handshake -----------------------------------------


@router.post(
    "/engagement-invitations",
    response_model=EngagementInvitationIssued,
    status_code=201,
    summary="Issue an invitation code",
    description=(
        "`side=client` — you own the records and are inviting a firm in; name the "
        "entity and the access ladder, and redeeming activates the grant. "
        "`side=firm` — you are the practice asking a prospective client for access; "
        "you cannot name their entity, so they choose one when they redeem.\n\n"
        "**The code is returned once.** Only its SHA-256 is stored, so if it is lost "
        "the invitation must be reissued."
    ),
)
async def issue_invitation(
    payload: EngagementInvitationCreate,
    current_user: Annotated[CurrentUser, Depends(require_permission(INVITATION_DOCTYPE, "create"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> EngagementInvitationIssued:
    invitation, code = await invitation_service.issue(db, payload, current_user)
    return EngagementInvitationIssued(
        invitation=EngagementInvitationResponse.model_validate(invitation),
        code=code,
        access_summary=service.access_summary(invitation),
    )


@router.get(
    "/engagement-invitations",
    response_model=ListResponse[EngagementInvitationResponse],
    summary="Invitations you issued or redeemed",
)
async def list_invitations(
    current_user: Annotated[CurrentUser, Depends(require_permission(INVITATION_DOCTYPE, "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
    status: str | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 50,
) -> ListResponse[EngagementInvitationResponse]:
    assert current_user.company_id is not None
    items, total = await invitation_service.list_invitations(
        db, current_user.company_id, status=status, page=page, page_size=page_size
    )
    return ListResponse(
        items=[EngagementInvitationResponse.model_validate(i) for i in items],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post(
    "/engagement-invitations/preview",
    response_model=EngagementInvitationPreview,
    summary="See what a code offers before accepting it",
    description=(
        "Deliberately a separate step from redeeming. The plain-language access "
        "summary — 'read-only access to your books… they can look at anything but "
        "change nothing' — has to be readable *before* the grant goes live, not "
        "after."
    ),
    dependencies=[Depends(rate_limit_invitation_redeem)],
)
async def preview_invitation(
    payload: EngagementRedeemIn,
    current_user: Annotated[CurrentUser, Depends(require_permission(INVITATION_DOCTYPE, "read"))],
    db: Annotated[AsyncSession, Depends(get_isolated_db)],
) -> EngagementInvitationPreview:
    invitation = await invitation_service.resolve(db, payload.code)
    return EngagementInvitationPreview(
        side=invitation.side,
        issued_by_name=invitation.issued_by_name,
        entity_name=invitation.entity_name,
        scope=invitation.scope,
        expires_at=invitation.expires_at,
        message=invitation.message,
        needs_entity_choice=invitation.side == "firm",
        access_summary=service.access_summary(invitation),
    )


@router.post(
    "/engagement-invitations/redeem",
    response_model=EngagementResponse,
    summary="Accept an invitation",
    description=(
        "Creates the engagement **and activates it** — a pending step would ask the "
        "client to consent twice for no added protection, since on a client-issued "
        "invitation they consented by issuing it and on a firm-issued one by "
        "redeeming it."
    ),
    dependencies=[Depends(rate_limit_invitation_redeem)],
)
async def redeem_invitation(
    payload: EngagementRedeemIn,
    current_user: Annotated[CurrentUser, Depends(require_permission(INVITATION_DOCTYPE, "create"))],
    # Deliberately the unscoped session: a pending invitation carries neither the
    # redeemer's company nor, yet, any relationship to it, so an RLS-scoped session
    # cannot see the row. The service sets tenant context itself once it knows which
    # side is redeeming. See services.secretarial.invitations' module docstring.
    db: Annotated[AsyncSession, Depends(get_isolated_db)],
) -> EngagementResponse:
    return EngagementResponse.model_validate(
        await invitation_service.redeem(db, payload, current_user)
    )


@router.post(
    "/engagement-invitations/{invitation_id}/withdraw",
    response_model=EngagementInvitationResponse,
    summary="Cancel an invitation you issued",
)
async def withdraw_invitation(
    invitation_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(require_permission(INVITATION_DOCTYPE, "cancel"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> EngagementInvitationResponse:
    return EngagementInvitationResponse.model_validate(
        await invitation_service.withdraw(db, invitation_id, current_user)
    )


@router.post(
    "/engagements/{engagement_id}/end",
    response_model=EngagementResponse,
    summary="Revoke a grant",
    description="One-sided and immediate: only the client can end it, roles are deleted in "
    "the same transaction, and the record of the engagement stays for the audit trail.",
)
async def end_engagement(
    engagement_id: uuid.UUID,
    payload: EngagementEndIn,
    current_user: Annotated[CurrentUser, Depends(require_permission(DOCTYPE, "cancel"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> EngagementResponse:
    return EngagementResponse.model_validate(
        await service.end_engagement(db, engagement_id, payload, current_user)
    )


# --- Practice roster --------------------------------------------------------------


@router.get(
    "/practice/clients",
    response_model=ListResponse[PracticeClientRow],
    summary="The practice client roster",
    description=(
        "Own, managed and delegated clients in one list. Refreshed on read. Counts for "
        "delegated clients are filled by the nightly job, since they live in another "
        "tenant — until it runs they show zero rather than a wrong number."
    ),
)
async def list_clients(
    current_user: Annotated[CurrentUser, Depends(require_permission(DOCTYPE, "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 50,
    search: str | None = None,
    onboarding_state: str | None = None,
    relationship: str | None = None,
    refresh: bool = True,
) -> ListResponse[PracticeClientRow]:
    assert current_user.company_id is not None
    if refresh:
        await roster_service.refresh(db, current_user.company_id)
    items, total = await roster_service.list_clients(
        db,
        current_user.company_id,
        page=page,
        page_size=page_size,
        search=search,
        onboarding_state=onboarding_state,
        relationship=relationship,
    )
    return ListResponse(
        items=[PracticeClientRow.model_validate(c) for c in items],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.patch(
    "/practice/clients/{client_id}",
    response_model=PracticeClientRow,
    summary="Update a roster row",
    description="Lifecycle and assignment only — identity and counts are derived and get "
    "overwritten on the next refresh.",
)
async def update_client(
    client_id: uuid.UUID,
    payload: PracticeClientUpdate,
    current_user: Annotated[CurrentUser, Depends(require_permission(DOCTYPE, "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> PracticeClientRow:
    return PracticeClientRow.model_validate(
        await roster_service.update_client(db, client_id, payload, current_user)
    )
