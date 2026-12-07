"""The consent page behind an emailed link (docs/CA_CS_ADVISOR_CONSENT_PLAN.md §6.3).

The token travels in the request body, never in a URL, so it stays out of access logs.
``/resolve`` works before sign-in and shows only what the link is about. ``/details`` and
``/decide`` need the recipient's own signed-in session: the link alone grants nothing.
Every route uses an unscoped session, because the request has to be found before anyone
knows which business it is for (see ``services.practice.access_requests``).
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_isolated_db
from app.core.rate_limit import rate_limit_email_link
from app.core.security import CurrentUser, get_current_user
from app.schemas.advisor import (
    AbuseReportIn,
    CodeSentOut,
    ConsentDecisionIn,
    ConsentDetailsOut,
    ConsentPreviewOut,
    ConsentResultOut,
    ConsentTokenIn,
    InAppDecisionIn,
)
from app.services.practice import abuse
from app.services.practice import access_requests as service

router = APIRouter(prefix="/consent", tags=["consent"])

Me = Annotated[CurrentUser, Depends(get_current_user)]
Isolated = Annotated[AsyncSession, Depends(get_isolated_db)]


@router.post("/resolve", response_model=ConsentPreviewOut, summary="What an emailed consent link is about",
             description="Public. Shows the practice and the state of the request; nothing else until the "
             "recipient signs in.")
async def resolve(payload: ConsentTokenIn, request: Request, db: Isolated) -> ConsentPreviewOut:
    await rate_limit_email_link(request, payload.token)
    return await service.preview(db, payload.token, request)


@router.post("/details", response_model=ConsentDetailsOut, summary="The consent page",
             description="Signed in as the recipient. The services and access asked for, the terms, and the "
             "businesses you own that the consent can be for.")
async def details(payload: ConsentTokenIn, request: Request, user: Me, db: Isolated) -> ConsentDetailsOut:
    await rate_limit_email_link(request, payload.token)
    return await service.details(db, payload.token, user, request)


@router.post("/decide", response_model=ConsentResultOut, summary="Authorise or decline",
             description="Signed in as the recipient and an owner of the chosen business. Authorising needs both "
             "declarations; you may remove services but not add them. Access goes live at once and both sides "
             "receive the certificate of consent.")
async def decide(payload: ConsentDecisionIn, request: Request, user: Me, db: Isolated) -> ConsentResultOut:
    await rate_limit_email_link(request, payload.token)
    return await service.decide(db, payload, user, request)


@router.post("/report", summary="I was not expecting this request",
             description="Public, with the emailed link: no account is needed. Declines the request if it is "
             "still open (the practice is told only that it was declined) and reports the practice to the platform "
             "administrator.")
async def report(payload: AbuseReportIn, request: Request, db: Isolated) -> dict:
    await rate_limit_email_link(request, payload.token)
    return {"state": await abuse.report(db, payload.token, payload.reason, request)}


# --- in the app, without the link (Phase 4, plan D2) ------------------------------------


@router.get("/app/{request_id}", response_model=ConsentDetailsOut, summary="The consent page, opened in the app",
            description="Signed in. For a practice's request emailed to your address, or a request your business "
            "started that waits for an owner. The same page as the link opens.")
async def details_in_app(request_id: uuid.UUID, request: Request, user: Me, db: Isolated) -> ConsentDetailsOut:
    return await service.details_in_app(db, request_id, user, request)


@router.post("/app/{request_id}/code", response_model=CodeSentOut, summary="Email me a code to authorise",
             description="An owner only. A 6-digit code, valid 10 minutes, to your own address. Asking again "
             "replaces it; at most five an hour.")
async def send_code(request_id: uuid.UUID, request: Request, user: Me, db: Isolated) -> CodeSentOut:
    await rate_limit_email_link(request, f"code:{request_id}")
    return await service.send_code(db, request_id, user)


@router.post("/app/{request_id}/decide", response_model=ConsentResultOut, summary="Authorise with the code, or decline",
             description="Authorising needs both declarations and the emailed code (five tries). Declining needs "
             "neither. The consent record notes that it was given in the app with an emailed code.")
async def decide_in_app(
    request_id: uuid.UUID, payload: InAppDecisionIn, request: Request, user: Me, db: Isolated
) -> ConsentResultOut:
    await rate_limit_email_link(request, f"decide:{request_id}")
    return await service.decide_in_app(db, request_id, payload, user, request)
