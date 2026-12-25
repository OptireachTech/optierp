"""Home-screen dashboard cards."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import CurrentUser, get_current_user, get_tenant_db
from app.schemas.dashboard import DashboardOut
from app.services import dashboard as service

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@router.get(
    "",
    response_model=DashboardOut,
    summary="Home screen cards",
    description="Only the cards the signed-in person may see (a card needs read on the document types "
    "behind it; an owner sees all). `period` is today, month (month to date) or fy (Indian financial "
    "year to date); `compare=true` adds the previous value and change % against the same stretch of "
    "the previous day, month or year. Cash, receivables, payables, stock, production and tax-due cards "
    "are as at today whatever the period. Cached for 60 seconds per company and period; `as_of` is "
    "when the oldest card was computed.",
)
async def dashboard(
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
    period: Annotated[Literal["today", "month", "fy"], Query()] = "month",
    compare: Annotated[bool, Query()] = False,
) -> DashboardOut:
    return await service.build_dashboard(db, current_user, period=period, compare=compare)
