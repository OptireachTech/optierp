"""The organisation you are signed in to: its type, your access, its team and its advisors.

docs/CA_CS_CLIENT_ONBOARDING_PLAN.md section 12. Team and advisor changes are for the owner
(business) or a partner (practice); the services enforce that.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_isolated_db
from app.core.exceptions import PermissionDeniedError, ValidationError
from app.core.rate_limit import rate_limit_invitation_redeem
from app.core.security import CurrentUser, get_current_user, get_tenant_db
from app.schemas.organisation import (
    AccessOptionsOut,
    AccessPreviewIn,
    AccessPreviewOut,
    CustomRoleDetailOut,
    CustomRoleIn,
    CustomRoleOut,
    DocumentScopeIn,
    DocumentScopeOut,
    AdvisorEndIn,
    AdvisorOut,
    AdvisorPreviewIn,
    AdvisorPreviewOut,
    MemberAccessOut,
    OrganisationOut,
    PasswordResetOut,
    TeamMemberIn,
    TeamMemberOut,
    TeamMemberUpdate,
)
from app.schemas.advisor import (
    AdvisorChangeIn,
    AppointmentIn,
    AppointmentOut,
    DirectoryEntryOut,
    LookupIn,
    PendingRequestOut,
)
from app.schemas.practice import PracticeClientOut
from app.services import organisation as service
from app.services import access_preview as access_preview_service
from app.services import access_review, document_scope, role_customisation
from app.services.practice import access_requests, appointments, connections, engagement_changes, profiles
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
             description="Gives them a preset (`profile`: owner, accountant, store keeper, ... for a business; "
             "partner / staff for a practice) or, in a business, the `roles` chosen on the Team grid (see "
             "`GET /organisation/access-options`). Without a password they are emailed an invitation and "
             "choose their own; with one, you pass it on and they replace it at first sign-in.")
async def add_member(payload: TeamMemberIn, user: Me, db: Db) -> TeamMemberOut:
    return await service.add_member(db, payload, user)


@router.get("/access-options", response_model=AccessOptionsOut, summary="What the Team grid offers",
            description="Modules with their Manager and User roles, extra roles (such as Viewer) and presets. "
            "Owner or partner only. A practice gets its profiles and no grid.")
async def access_options(user: Me, db: Db) -> AccessOptionsOut:
    return await service.access_options(db, user)


@router.post("/access-preview", response_model=AccessPreviewOut, summary="What roles would allow, before saving",
             description="Module by module and document by document, what someone given `roles` could do in the "
             "open company (its own copy of a role included), which role gives each module, what each role alone "
             "allows in plain words, and warnings: a role that adds nothing, one meant for another kind of "
             "organisation, a module switched off here. Saves nothing. Owner or partner only.")
async def access_preview(payload: AccessPreviewIn, user: Me, db: Db) -> AccessPreviewOut:
    return await access_preview_service.preview(db, user, list(payload.roles))


@router.get("/team/{member_id}/access", response_model=MemberAccessOut, summary="What a member can do",
            description="Module by module (none, lookup, view, enter, manage, full), with each document type "
            "and its actions, worked out from the member's roles here. Owner or partner, or the member.")
async def member_access(member_id: uuid.UUID, user: Me, db: Db) -> MemberAccessOut:
    return await service.member_access(db, member_id, user)


@router.put("/team/{member_id}/document-scope", response_model=DocumentScopeOut,
            summary="Limit a member to their own documents",
            description="`areas`: `selling` (quotations, sales orders, delivery notes, sales invoices) and/or `buying` "
            "(material requests, RFQs, supplier quotations, purchase orders, receipts and invoices). In those areas "
            "the member sees and changes only the documents they raised; an empty list lifts the limit. A business's "
            "owner or partner only; never an owner; audited.")
async def set_document_scope(member_id: uuid.UUID, payload: DocumentScopeIn, user: Me, db: Db) -> DocumentScopeOut:
    areas = await document_scope.set_member_scope(db, member_id, list(payload.areas), user)
    return DocumentScopeOut(user_id=member_id, areas=areas)


@router.get("/access-review", summary="Download an access review (CSV)",
            response_class=Response, responses={200: {"content": {"text/csv": {}}}},
            description="Everyone on the team and every outside advisor: roles here, which of those roles this "
            "company has customised, last sign-in, personal data seen unmasked, and the level in each module. "
            "Owner or partner only; each download is written to the audit log.")
async def download_access_review(user: Me, db: Db) -> Response:
    filename, text = await access_review.access_review(db, user)
    return Response(content="﻿" + text, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.patch("/team/{member_id}", response_model=TeamMemberOut, summary="Change a member's access",
              description="A preset (`profile`) or, in a business, the `roles` from the Team grid. Roles that "
              "client assignments or advisor engagements give are kept.")
async def change_member(member_id: uuid.UUID, payload: TeamMemberUpdate, user: Me, db: Db) -> TeamMemberOut:
    return await service.change_member(db, member_id, payload, user)


@router.post("/team/{member_id}/reset-password", response_model=PasswordResetOut,
             summary="Give a team member a new temporary password",
             description="For someone who forgot theirs. Signs them out everywhere; they choose their "
             "own password at next sign-in. Only for accounts whose home is this organisation.")
async def reset_member_password(member_id: uuid.UUID, user: Me, db: Db) -> PasswordResetOut:
    email, password = await service.reset_member_password(db, member_id, user)
    return PasswordResetOut(email=email, temporary_password=password)


@router.post("/team/{member_id}/resend-invite", response_model=TeamMemberOut,
             summary="Email a team member their invitation again",
             description="For someone who has not accepted yet. Earlier invitation links stop working.")
async def resend_invite(member_id: uuid.UUID, user: Me, db: Db) -> TeamMemberOut:
    return await service.resend_invite(db, member_id, user)


@router.post("/team/{member_id}/send-reset-link", summary="Email a team member a password reset link",
             description="They choose a new password from the link (valid one hour). Nothing changes until they "
             "use it. Only for accounts whose home is this organisation.")
async def send_reset_link(
    member_id: uuid.UUID, user: Me, db: Db, isolated: Annotated[AsyncSession, Depends(get_isolated_db)]
) -> dict:
    return {"sent": await service.send_member_reset_link(db, isolated, member_id, user)}


@router.delete("/team/{member_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Remove a team member",
               description="Removes their access here and to every client they were assigned to.")
async def remove_member(member_id: uuid.UUID, user: Me, db: Db) -> None:
    await service.remove_member(db, member_id, user)


# --- customising built-in roles (owner only) ------------------------------------------


@router.get("/roles", response_model=list[CustomRoleOut], summary="Built-in roles you can customise",
            description="Each with whether this company uses its own copy, and how many people hold it here.")
async def list_custom_roles(user: Me, db: Db) -> list[CustomRoleOut]:
    return await role_customisation.list_out(db, user)


@router.get("/roles/{role}", response_model=CustomRoleDetailOut, summary="What a built-in role may do here",
            description="Every document type with the actions it offers, the default and this company's current "
            "setting, what differs, and the role in plain words.")
async def get_custom_role(role: str, user: Me, db: Db) -> CustomRoleDetailOut:
    return await role_customisation.detail_out(db, user, role)


@router.put("/roles/{role}", response_model=CustomRoleDetailOut, summary="Customise a built-in role here",
            description="Replaces what the role may do in this company only (`grants`: doctype -> actions; a "
            "doctype left out has no access). Each changing action needs read on what its form picks from; "
            "every role reads the company. Applies to everyone here who holds the role, from their next click.")
async def save_custom_role(role: str, payload: CustomRoleIn, user: Me, db: Db) -> CustomRoleDetailOut:
    await role_customisation.save(db, user, role, payload.grants, payload.note)
    return await role_customisation.detail_out(db, user, role)


@router.delete("/roles/{role}", status_code=status.HTTP_204_NO_CONTENT, summary="Reset a role to the default",
               description="Drops this company's copy: the role does again what it does everywhere.")
async def reset_custom_role(role: str, user: Me, db: Db) -> None:
    await role_customisation.reset(db, user, role)


# --- advisors (a business's CA / CS) ------------------------------------------------


@router.get("/advisors", response_model=list[AdvisorOut], summary="Practices with access to your records",
            description="Owner or accountant. Only an owner can end access.")
async def list_advisors(user: Me, db: Db) -> list[AdvisorOut]:
    await appointments.require_requester(db, user)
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
    await appointments.require_requester(db, user)
    return await access_requests.pending_for(isolated, user)


@router.post("/advisors/pending/{request_id}/resend", summary="Email me the consent link again",
             description="Sends a fresh link to your own address; earlier links stop working.")
async def resend_pending_advisor(
    request_id: uuid.UUID, user: Me, db: Db, isolated: Annotated[AsyncSession, Depends(get_isolated_db)]
) -> dict:
    await appointments.require_requester(db, user)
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


# --- Phase 2: the business chooses (docs/CA_CS_ADVISOR_CONSENT_PLAN.md §6.2) ---------------

Isolated = Annotated[AsyncSession, Depends(get_isolated_db)]


@router.get("/advisors/directory", response_model=list[DirectoryEntryOut], summary="CA practices you can choose",
            description="Owner or accountant. CA practices that opted in and were verified, offering every "
            "service asked for (secretarial is never a listing filter: CS firms are not listed). Sorted by name; "
            "no ranking, ratings or fees.")
async def advisor_directory(
    user: Me, db: Db, isolated: Isolated, services: Annotated[list[str] | None, Query()] = None,
    city: str | None = None, q: str | None = None,
) -> list[DirectoryEntryOut]:
    await appointments.require_requester(db, user)
    return await profiles.directory(isolated, services=services or [], city=city, q=q)


@router.post("/advisors/lookup", response_model=DirectoryEntryOut | None, summary="Find your advisor exactly",
             description="Owner or accountant. One exact match on an ICAI FRN or membership number, an ICSI "
             "membership or COP number, or the email a practice's partner signs in with; otherwise null.",
             dependencies=[Depends(rate_limit_invitation_redeem)])
async def advisor_lookup(payload: LookupIn, user: Me, db: Db, isolated: Isolated) -> DirectoryEntryOut | None:
    await appointments.require_requester(db, user)
    found = await profiles.lookup(isolated, payload.identifier)
    await isolated.commit()
    return found


@router.post("/advisors/appointments", response_model=AppointmentOut, status_code=status.HTTP_201_CREATED,
             summary="Appoint an advisor",
             description="Owner or accountant. Every owner is emailed a consent letter; nothing is shared until an "
             "owner consents and the practice accepts.")
async def create_appointment(payload: AppointmentIn, user: Me, db: Db, isolated: Isolated) -> AppointmentOut:
    return await appointments.create(db, isolated, payload, user)


@router.get("/advisors/appointments", response_model=list[AppointmentOut], summary="Your requests to appoint an advisor")
async def list_appointments(user: Me, db: Db) -> list[AppointmentOut]:
    return await appointments.list_for_business(db, user)


@router.post("/advisors/appointments/{request_id}/withdraw", response_model=AppointmentOut,
             summary="Withdraw a request before the practice accepts")
async def withdraw_appointment(request_id: uuid.UUID, user: Me, db: Db) -> AppointmentOut:
    return await appointments.withdraw(db, request_id, user)


@router.post("/advisors/appointments/{request_id}/resend", response_model=AppointmentOut,
             summary="Email the owners' consent letter again", description="Earlier links stop working.")
async def resend_appointment(request_id: uuid.UUID, user: Me, db: Db) -> AppointmentOut:
    return await appointments.resend(db, request_id, user)


@router.patch("/advisors/{engagement_id}", response_model=list[AdvisorOut], summary="Change a practice's access",
              description="Owner only. Remove services or bank statements, or set or remove an end date. It applies "
              "at once and the practice is told. To add a service, appoint again with amends_engagement_id: the "
              "practice has to accept new work.")
async def change_advisor(engagement_id: uuid.UUID, payload: AdvisorChangeIn, user: Me, db: Db) -> list[AdvisorOut]:
    await _admin(db, user)
    await engagement_changes.change_access(db, engagement_id, payload, set(payload.model_fields_set), user)
    return await connections.list_advisors(db, user)


@router.post("/advisors/{engagement_id}/end", response_model=list[AdvisorOut], summary="End a practice's access")
async def end_advisor(engagement_id: uuid.UUID, payload: AdvisorEndIn, user: Me, db: Db) -> list[AdvisorOut]:
    await _admin(db, user)
    await connections.end_advisor(db, engagement_id, payload.reason, user)
    return await connections.list_advisors(db, user)
