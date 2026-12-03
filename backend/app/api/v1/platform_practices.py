"""Platform admin: check practices' professional numbers before they appear in the CA list.

docs/CA_CS_ADVISOR_CONSENT_PLAN.md §6.1. The check is manual, against the institutes' own
public member lookups; nothing here calls ICAI or ICSI.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_isolated_db
from app.core.security import CurrentUser, get_current_user
from app.schemas.advisor import AdminPracticeOut, VerifyIn
from app.services.practice import profiles

router = APIRouter(prefix="/platform/practices", tags=["platform"])

Me = Annotated[CurrentUser, Depends(get_current_user)]
Isolated = Annotated[AsyncSession, Depends(get_isolated_db)]


@router.get("", response_model=list[AdminPracticeOut], summary="Every practice profile, unverified first")
async def list_practices(user: Me, db: Isolated) -> list[AdminPracticeOut]:
    return await profiles.admin_list(db, user)


@router.post("/{company_id}/verify", response_model=AdminPracticeOut, summary="Mark a practice verified, or not")
async def verify_practice(company_id: uuid.UUID, payload: VerifyIn, user: Me, db: Isolated) -> AdminPracticeOut:
    return await profiles.admin_verify(db, company_id, payload.verified, user)
