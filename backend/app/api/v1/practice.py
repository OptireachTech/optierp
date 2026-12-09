"""Practice workspace — CA/CS client onboarding POC (docs/CA_CS_CLIENT_ONBOARDING_PLAN.md §11)."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_isolated_db
from app.core.permissions import require_permission
from app.core.security import CurrentUser, get_tenant_db
from app.schemas.advisor import (
    AccessRequestIn,
    AccessRequestOut,
    DecisionReasonIn,
    IncomingRequestOut,
    PracticeProfileIn,
    PracticeProfileOut,
    ResignIn,
)
from app.schemas.organisation import ClientTeamIn, ClientTeamMemberOut, ConnectionCodeIn, ConnectionCodeOut
from app.schemas.practice import (
    ChecklistAnswerIn,
    OpenTargetsOut,
    ChecklistOut,
    FirmProfile,
    FirmProfileIn,
    PracticeClientCreate,
    PracticeClientOut,
    PracticeClientUpdate,
    TieOutOut,
    TieOutRequest,
)
from app.services.practice import access_requests, appointments, assignments, engagement_changes, profiles
from app.services.practice import checklist as checklist_service
from app.services.practice.certificates import consent_for_engagement, pdf_response
from app.services.practice import connections
from app.services.practice import clients as client_service
from app.services.practice import tieout as tieout_service

router = APIRouter(prefix="/practice", tags=["practice"])
DOCTYPE = "Practice Client"

Reader = Annotated[CurrentUser, Depends(require_permission(DOCTYPE, "read"))]
Writer = Annotated[CurrentUser, Depends(require_permission(DOCTYPE, "write"))]
Creator = Annotated[CurrentUser, Depends(require_permission(DOCTYPE, "create"))]
Db = Annotated[AsyncSession, Depends(get_tenant_db)]


@router.get("/firm", response_model=FirmProfile, summary="The firm's practice profile",
            description="Whether the firm is set up as a CA, CS or combined practice.")
async def get_firm(user: Reader, db: Db) -> FirmProfile:
    return await client_service.get_firm(db, user)


@router.put("/firm", response_model=FirmProfile, summary="Set up the firm",
            description="Records the firm type. A CS or combined firm gets the secretarial module "
            "switched on in practice mode, which is where its clients' statutory records live.")
async def set_firm(payload: FirmProfileIn, user: Writer, db: Db) -> FirmProfile:
    return await client_service.set_firm(db, payload, user)


@router.get("/clients", response_model=list[PracticeClientOut], summary="List the firm's clients",
            description="Progress figures are the snapshot from each client's last checklist read.")
async def list_clients(
    user: Reader, db: Db, search: Annotated[str | None, Query()] = None,
    status: Annotated[str | None, Query()] = None,
) -> list[PracticeClientOut]:
    rows = await client_service.list_clients(db, user, search=search, status=status)
    return [PracticeClientOut.model_validate(r) for r in rows]


@router.post("/clients", response_model=PracticeClientOut, status_code=201, summary="Add a client",
             description="Creates the client's books company (books / GST / TDS / ITR) and/or a "
             "managed secretarial entity (secretarial), and links them to one practice client.")
async def create_client(payload: PracticeClientCreate, user: Creator, db: Db) -> PracticeClientOut:
    return PracticeClientOut.model_validate(await client_service.create_client(db, payload, user))


@router.get("/clients/{client_id}", response_model=PracticeClientOut, summary="One client")
async def get_client(client_id: uuid.UUID, user: Reader, db: Db) -> PracticeClientOut:
    return PracticeClientOut.model_validate(await client_service.get_client(db, client_id, user))


@router.patch("/clients/{client_id}", response_model=PracticeClientOut, summary="Update a client",
              description="Status (onboarding / live / archived), source system, cut-off date, notes.")
async def update_client(
    client_id: uuid.UUID, payload: PracticeClientUpdate, user: Writer, db: Db
) -> PracticeClientOut:
    return PracticeClientOut.model_validate(await client_service.update_client(db, client_id, payload, user))


@router.get("/clients/{client_id}/checklist", response_model=ChecklistOut,
            summary="Onboarding & testing checklist",
            description="Items for the client's services. Automatic items are checked against the "
            "client's records on every read; manual items carry the tester's answer.")
async def get_checklist(client_id: uuid.UUID, user: Reader, db: Db) -> ChecklistOut:
    client = await client_service.get_client(db, client_id, user)
    return await checklist_service.build_checklist(db, client, user)


@router.put("/clients/{client_id}/checklist/{item_key}", response_model=ChecklistOut,
            summary="Answer a checklist item",
            description="Pass / fail / n/a with an optional note; `status: null` clears the answer.")
async def answer_item(
    client_id: uuid.UUID, item_key: str, payload: ChecklistAnswerIn, user: Writer, db: Db
) -> ChecklistOut:
    client = await client_service.get_client(db, client_id, user)
    await checklist_service.answer(db, client, item_key, payload, user)
    return await checklist_service.build_checklist(db, client, user)


@router.post("/clients/{client_id}/tie-outs", response_model=TieOutOut, status_code=201,
             summary="Run a trial-balance tie-out",
             description="Upload the old system's trial balance (CSV or XLSX, base64) and an as-of "
             "date; every ledger is compared with the client's books.")
async def run_tie_out(client_id: uuid.UUID, payload: TieOutRequest, user: Writer, db: Db) -> TieOutOut:
    client = await client_service.get_client(db, client_id, user)
    result = await tieout_service.run_tie_out(
        db, client, as_of=payload.as_of_date, file_name=payload.file_name,
        content_base64=payload.content_base64, tolerance=payload.tolerance, user=user,
    )
    return TieOutOut.model_validate(result)


@router.get("/clients/{client_id}/tie-outs/latest", response_model=TieOutOut | None,
            summary="The latest tie-out for a client",
            description="`null` when none has been run yet — a normal state, not an error.")
async def latest_tie_out(client_id: uuid.UUID, user: Reader, db: Db) -> TieOutOut | None:
    client = await client_service.get_client(db, client_id, user)
    result = await tieout_service.latest_tie_out(db, client)
    return TieOutOut.model_validate(result) if result is not None else None


@router.post("/clients/{client_id}/open", response_model=OpenTargetsOut,
             summary="Where a client's books and secretarial record live",
             description="Call before switching into a client: returns the company to switch to for "
             "books and for secretarial work. A partner opening a managed client's books for the first "
             "time is given access there.")
async def open_client(client_id: uuid.UUID, user: Reader, db: Db) -> OpenTargetsOut:
    client = await client_service.get_client(db, client_id, user)
    return OpenTargetsOut(**await client_service.open_targets(db, client, user))


@router.get("/clients/{client_id}/team", response_model=list[ClientTeamMemberOut],
            summary="Who in the practice works on this client")
async def client_team(client_id: uuid.UUID, user: Reader, db: Db) -> list[ClientTeamMemberOut]:
    client = await client_service.get_client(db, client_id, user)
    return await assignments.team_for_client(db, client)


@router.put("/clients/{client_id}/team", response_model=list[ClientTeamMemberOut],
            summary="Assign staff to a client",
            description="Partners and practice managers. Each person at a level: view, prepare (drafts, "
            "nothing posted) or full; an article at view or prepare. Assigned staff get that access to "
            "this client's books and secretarial record; staff taken off lose it. For a connected "
            "business the levels never exceed what the business granted, and it sees every name and "
            "level on its Advisors page.")
async def set_client_team(
    client_id: uuid.UUID, payload: ClientTeamIn, user: Writer, db: Db
) -> list[ClientTeamMemberOut]:
    client = await client_service.get_client(db, client_id, user)
    await assignments.set_client_team(db, client, payload.levels(), user)
    return await assignments.team_for_client(db, client)


@router.post("/connections", response_model=ConnectionCodeOut, status_code=201,
             summary="Get a code to connect a business already on OptiERP (deprecated)",
             description="Deprecated: use POST /practice/access-requests, which emails the business owner a "
             "consent link. Kept for codes already in use and for the Secretarial module's engagement screens.",
             deprecated=True)
async def create_connection(payload: ConnectionCodeIn, user: Reader, db: Db) -> ConnectionCodeOut:
    return await connections.create_code(db, payload, user)


# --- access requests by email (docs/CA_CS_ADVISOR_CONSENT_PLAN.md §6.5) ---------------


@router.post("/access-requests", response_model=AccessRequestOut, status_code=201,
             summary="Ask a business owner for access",
             description="Partner only. Emails the owner a formal request with a consent link. The answer never "
             "says whether the address belongs to an OptiERP account. The request stays open for 14 days.")
async def request_access(payload: AccessRequestIn, user: Reader, db: Db) -> AccessRequestOut:
    return await access_requests.request_access(db, payload, user)


@router.get("/access-requests", response_model=list[AccessRequestOut], summary="Access requests you have sent")
async def list_access_requests(user: Reader, db: Db) -> list[AccessRequestOut]:
    return await access_requests.list_requests(db, user)


@router.post("/access-requests/{request_id}/resend", response_model=AccessRequestOut,
             summary="Email the request again", description="Sends a new link; earlier links stop working.")
async def resend_access_request(request_id: uuid.UUID, user: Reader, db: Db) -> AccessRequestOut:
    return await access_requests.resend(db, request_id, user)


@router.post("/access-requests/{request_id}/withdraw", response_model=AccessRequestOut,
             summary="Withdraw a request that has not been answered")
async def withdraw_access_request(request_id: uuid.UUID, user: Reader, db: Db) -> AccessRequestOut:
    return await access_requests.withdraw(db, request_id, user)


@router.get("/clients/{client_id}/consent.pdf", summary="Certificate of the client's consent",
            description="For a connected client whose access was given through a consent link.",
            response_class=Response)
async def client_consent_certificate(client_id: uuid.UUID, user: Reader, db: Db) -> Response:
    client = await client_service.get_client(db, client_id, user)
    consent = await consent_for_engagement(db, client.engagement_id)
    return pdf_response(consent)


# --- Phase 2: profile and the Requests inbox (docs/CA_CS_ADVISOR_CONSENT_PLAN.md §6.1, §6.4) ----


@router.get("/profile", response_model=PracticeProfileOut, summary="What your practice shows businesses",
            description="Partner only. Created with defaults the first time.")
async def get_profile(user: Reader, db: Db) -> PracticeProfileOut:
    return await profiles.get_profile(db, user)


@router.put("/profile", response_model=PracticeProfileOut, summary="Update your practice profile",
            description="Partner only. Only CA practices can opt in to the list (ICSI guidelines bar CS firms); a "
            "listed practice appears once a platform admin has checked its ICAI numbers. Changing a number clears "
            "the verification.")
async def update_profile(payload: PracticeProfileIn, user: Reader, db: Db) -> PracticeProfileOut:
    return await profiles.update_profile(db, payload, user)


@router.get("/requests", response_model=list[IncomingRequestOut], summary="Businesses asking you to be their advisor",
            description="Partner only. Requests an owner of the business has already consented to.")
async def incoming_requests(user: Reader, db: Db) -> list[IncomingRequestOut]:
    return await appointments.incoming(db, user)


@router.post("/requests/{request_id}/accept", summary="Accept a business's request",
             description="Partner only. Access starts at once with exactly the terms the owner consented to; the "
             "business appears in your client list.")
async def accept_request(
    request_id: uuid.UUID, user: Reader, db: Db, isolated: Annotated[AsyncSession, Depends(get_isolated_db)]
) -> dict:
    engagement_id = await appointments.accept(db, isolated, request_id, user)
    return {"engagement_id": str(engagement_id)}


@router.post("/clients/{client_id}/resign", status_code=204, summary="Resign from a connected business",
             description="Partner only. Ends your practice's access to a business connected through OptiERP at "
             "once; the business is told, with your reason.")
async def resign_client(client_id: uuid.UUID, payload: ResignIn, user: Reader, db: Db) -> None:
    await engagement_changes.resign(db, client_id, payload.reason, user)


@router.post("/requests/{request_id}/decline", status_code=204, summary="Decline a business's request")
async def decline_request(request_id: uuid.UUID, payload: DecisionReasonIn, user: Reader, db: Db) -> None:
    await appointments.decline(db, request_id, payload.reason, user)

