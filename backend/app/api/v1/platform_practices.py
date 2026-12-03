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
from app.schemas.advisor import AbuseReportOut, AbuseResolveIn, AdminPracticeOut, SuspendIn, VerifyIn
from app.services.practice import abuse, profiles

router = APIRouter(prefix="/platform/practices", tags=["platform"])

Me = Annotated[CurrentUser, Depends(get_current_user)]
Isolated = Annotated[AsyncSession, Depends(get_isolated_db)]


@router.get("", response_model=list[AdminPracticeOut], summary="Every practice profile, unverified first")
async def list_practices(user: Me, db: Isolated) -> list[AdminPracticeOut]:
    return await abuse.admin_list(db, user)


@router.post("/{company_id}/verify", response_model=AdminPracticeOut, summary="Mark a practice verified, or not")
async def verify_practice(company_id: uuid.UUID, payload: VerifyIn, user: Me, db: Isolated) -> AdminPracticeOut:
    return await profiles.admin_verify(db, company_id, payload.verified, user)


@router.post("/{company_id}/suspend", response_model=AdminPracticeOut, summary="Pause a practice, or lift the pause",
             description="A paused practice is not listed or found and cannot send requests. Its live access is "
             "unchanged; each business ends its own.")
async def suspend_practice(company_id: uuid.UUID, payload: SuspendIn, user: Me, db: Isolated) -> AdminPracticeOut:
    await profiles.admin_suspend(db, company_id, payload.suspended, payload.reason, user)
    return next(p for p in await abuse.admin_list(db, user) if p.company_id == company_id)


@router.get("/reports", response_model=list[AbuseReportOut], summary="Reports from businesses, open first")
async def list_reports(user: Me, db: Isolated) -> list[AbuseReportOut]:
    return await abuse.list_reports(db, user)


@router.post("/reports/{report_id}/resolve", response_model=AbuseReportOut, summary="Dismiss a report, or pause "
             "the practice", description="Pausing resolves every open report against that practice.")
async def resolve_report(report_id: uuid.UUID, payload: AbuseResolveIn, user: Me, db: Isolated) -> AbuseReportOut:
    return await abuse.resolve(db, report_id, payload.action, payload.note, user)
