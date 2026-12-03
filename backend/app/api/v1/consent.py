"""The consent page behind an emailed link (docs/CA_CS_ADVISOR_CONSENT_PLAN.md §6.3).

The token travels in the request body, never in a URL, so it stays out of access logs.
``/resolve`` works before sign-in and shows only what the link is about. ``/details`` and
``/decide`` need the recipient's own signed-in session: the link alone grants nothing.
Every route uses an unscoped session, because the request has to be found before anyone
knows which business it is for (see ``services.practice.access_requests``).
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_isolated_db
from app.core.rate_limit import rate_limit_email_link
from app.core.security import CurrentUser, get_current_user
from app.schemas.advisor import (
    ConsentDecisionIn,
    ConsentDetailsOut,
    ConsentPreviewOut,
    ConsentResultOut,
    ConsentTokenIn,
)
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
