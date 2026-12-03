"""A business's emailed invitation to a practice not yet on OptiERP (plan §6.6).

``/resolve`` works before sign-in and shows what the invitation is. ``/claim`` needs a
partner of a practice signed in with the invited address. It moves the request into that
practice's Requests inbox, where it is accepted or declined like any other.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_isolated_db
from app.core.rate_limit import rate_limit_email_link
from app.core.security import CurrentUser, get_current_user
from app.schemas.advisor import ConsentTokenIn, PracticeInvitePreviewOut, PracticeInviteResultOut
from app.services.practice import appointments

router = APIRouter(prefix="/practice-invites", tags=["practice invites"])

Me = Annotated[CurrentUser, Depends(get_current_user)]
Isolated = Annotated[AsyncSession, Depends(get_isolated_db)]


@router.post("/resolve", response_model=PracticeInvitePreviewOut, summary="What an emailed invitation is about")
async def resolve(payload: ConsentTokenIn, request: Request, db: Isolated) -> PracticeInvitePreviewOut:
    await rate_limit_email_link(request, payload.token)
    return await appointments.invite_preview(db, payload.token, request)


@router.post("/claim", response_model=PracticeInviteResultOut, summary="Take the request into your Requests inbox",
             description="A partner of a practice, signed in with the address the invitation was sent to.")
async def claim(payload: ConsentTokenIn, request: Request, user: Me, db: Isolated) -> PracticeInviteResultOut:
    await rate_limit_email_link(request, payload.token)
    return await appointments.claim(db, payload.token, user, request)
