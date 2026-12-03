"""The organisation you are signed in to: its type, your access, its team and its advisors.

docs/CA_CS_CLIENT_ONBOARDING_PLAN.md section 12. Team and advisor changes are for the owner
(business) or a partner (practice); the services enforce that.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_isolated_db
from app.core.exceptions import PermissionDeniedError, ValidationError
from app.core.rate_limit import rate_limit_invitation_redeem
from app.core.security import CurrentUser, get_current_user, get_tenant_db
from app.schemas.organisation import (
    AdvisorEndIn,
    AdvisorOut,
    AdvisorPreviewIn,
    AdvisorPreviewOut,
    OrganisationOut,
    PasswordResetOut,
    TeamMemberIn,
    TeamMemberOut,
    TeamMemberUpdate,
)
from app.schemas.advisor import PendingRequestOut
from app.schemas.practice import PracticeClientOut
from app.services import organisation as service
from app.services.practice import access_requests, connections
from app.services.practice.certificates import consent_for_engagement, pdf_response

router = APIRouter(prefix="/organisation", tags=["organisation"])

Me = Annotated[CurrentUser, Depends(get_current_user)]
Db = Annotated[AsyncSession, Depends(get_tenant_db)]


async def _admin(db: AsyncSession, user: CurrentUser) -> None:
    if not await service.is_admin(db, user):
        raise PermissionDeniedError("Only the owner or a partner can do this")


@router.get("", response_model=OrganisationOut, summary="The organisation you are signed in to",
            description="Type (business / CA / CS / both), your access profile here, and the "
            "profiles that can be given to team members.")
async def get_organisation(user: Me, db: Db) -> OrganisationOut:
    return await service.get_organisation(db, user)


@router.get("/getting-started", response_model=PracticeClientOut,
            summary="A business's own onboarding checklist row",
            description="Created on first use. Open it at /practice/clients/{id} like a client.")
async def getting_started(user: Me, db: Db) -> PracticeClientOut:
    if user.company_id is None:
        raise ValidationError("No organisation is open")
    if await service.org_type(db, user.company_id) in service.PRACTICE_TYPES:
        raise ValidationError("Practices onboard clients from Practice")
    return PracticeClientOut.model_validate(await service.ensure_self_client(db, user))


# --- team --------------------------------------------------------------------------


@router.get("/team", response_model=list[TeamMemberOut], summary="Your team")
async def list_team(user: Me, db: Db) -> list[TeamMemberOut]:
    await _admin(db, user)
    return await service.list_team(db, user)


@router.post("/team", response_model=TeamMemberOut, status_code=status.HTTP_201_CREATED,
             summary="Add a team member",
             description="Creates their login with a temporary password you pass on, and gives them "
             "an access profile (owner / accountant / data entry / company secretary for a business; "
             "partner / staff for a practice).")
async def add_member(payload: TeamMemberIn, user: Me, db: Db) -> TeamMemberOut:
    return await service.add_member(db, payload, user)


@router.patch("/team/{member_id}", response_model=TeamMemberOut, summary="Change a member's access profile")
async def change_member(member_id: uuid.UUID, payload: TeamMemberUpdate, user: Me, db: Db) -> TeamMemberOut:
    return await service.change_member(db, member_id, payload, user)


@router.post("/team/{member_id}/reset-password", response_model=PasswordResetOut,
             summary="Give a team member a new temporary password",
             description="For someone who forgot theirs. Signs them out everywhere; they choose their "
             "own password at next sign-in. Only for accounts whose home is this organisation.")
async def reset_member_password(member_id: uuid.UUID, user: Me, db: Db) -> PasswordResetOut:
    email, password = await service.reset_member_password(db, member_id, user)
    return PasswordResetOut(email=email, temporary_password=password)


@router.delete("/team/{member_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Remove a team member",
               description="Removes their access here and to every client they were assigned to.")
async def remove_member(member_id: uuid.UUID, user: Me, db: Db) -> None:
    await service.remove_member(db, member_id, user)


# --- advisors (a business's CA / CS) ------------------------------------------------


@router.get("/advisors", response_model=list[AdvisorOut], summary="Practices with access to your records")
async def list_advisors(user: Me, db: Db) -> list[AdvisorOut]:
    await _admin(db, user)
    return await connections.list_advisors(db, user)


@router.post("/advisors/preview", response_model=AdvisorPreviewOut, summary="What a connection code would allow",
             dependencies=[Depends(rate_limit_invitation_redeem)])
async def preview_advisor(
    payload: AdvisorPreviewIn, user: Me, db: Db,
    isolated: Annotated[AsyncSession, Depends(get_isolated_db)],
) -> AdvisorPreviewOut:
    await _admin(db, user)
    return await connections.preview(isolated, payload.code)


@router.post("/advisors/accept", response_model=list[AdvisorOut], summary="Accept a practice's connection code",
             description="Gives the practice the access shown in the preview. You can end it at any time.",
             dependencies=[Depends(rate_limit_invitation_redeem)])
async def accept_advisor(
    payload: AdvisorPreviewIn, user: Me, db: Db,
    isolated: Annotated[AsyncSession, Depends(get_isolated_db)],
) -> list[AdvisorOut]:
    await _admin(db, user)
    await connections.accept(db, isolated, payload.code, user)
    return await connections.list_advisors(db, user)


@router.get("/advisors/pending", response_model=list[PendingRequestOut],
            summary="Practices asking for access, waiting for your answer",
            description="Requests emailed to your own address. Respond through the link in the email; "
                        "use resend if you cannot find it.")
async def pending_advisors(
    user: Me, db: Db, isolated: Annotated[AsyncSession, Depends(get_isolated_db)]
) -> list[PendingRequestOut]:
    await _admin(db, user)
    return await access_requests.pending_for(isolated, user)


@router.post("/advisors/pending/{request_id}/resend", summary="Email me the consent link again",
             description="Sends a fresh link to your own address; earlier links stop working.")
async def resend_pending_advisor(
    request_id: uuid.UUID, user: Me, db: Db, isolated: Annotated[AsyncSession, Depends(get_isolated_db)]
) -> dict:
    await _admin(db, user)
    sent = await access_requests.resend_to_me(isolated, request_id, user)
    return {"sent": sent}


@router.get("/advisors/{engagement_id}/consent.pdf", summary="Certificate of your consent",
            response_class=Response)
async def advisor_consent_certificate(engagement_id: uuid.UUID, user: Me, db: Db) -> Response:
    await _admin(db, user)
    found = await consent_for_engagement(db, engagement_id)
    if found[0].client_company_id != user.company_id:
        raise PermissionDeniedError("This consent belongs to another business")
    return pdf_response(found)


@router.post("/advisors/{engagement_id}/end", response_model=list[AdvisorOut], summary="End a practice's access")
async def end_advisor(engagement_id: uuid.UUID, payload: AdvisorEndIn, user: Me, db: Db) -> list[AdvisorOut]:
    await _admin(db, user)
    await connections.end_advisor(db, engagement_id, payload.reason, user)
    return await connections.list_advisors(db, user)
