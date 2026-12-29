"""Home-screen dashboard cards."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import CurrentUser, get_current_user, get_tenant_db
from app.schemas.dashboard import DashboardOut
from app.services import dashboard as service

router = APIRouter(prefix="/dashboard", tags=["dashboard"])

PersonaKey = Literal["owner", "practice", "accounts", "compliance", "sales", "purchase", "manufacturing", "stock",
                     "viewer", "custom"]


@router.get(
    "",
    response_model=DashboardOut,
    summary="Home screen cards",
    description="The Home cards for the signed-in person's job, in display order. Two filters decide "
    "them: **permission** (a card needs read on the document types behind it; an owner sees all) and "
    "**persona** (the job the person's roles stand for: owner, practice, accounts, compliance, sales, "
    "purchase, manufacturing, stock, viewer, or custom; `persona` in the response says which, with "
    "`persona.all` listing every job their roles give). `view=all` drops the persona filter and returns "
    "every card the person may read; `persona=<key>` shows one of their own jobs instead of the primary "
    "one (an owner may pick any; anything else is refused with 422). `period` is today, month (month to "
    "date) or fy (Indian financial year to date); `compare=true` adds the previous value and change % "
    "against the same stretch of the previous day, month or year. Balance and count cards are as at today "
    "whatever the period. Each card carries `section`, `tone` (good, neutral, warning, critical), a "
    "ready-to-show `summary`, the `report` that lists its rows (when the caller may open it), and on chart "
    "cards a 12-month `series`. Cached for 60 seconds per company and period (per person where the content "
    "depends on who asks); `as_of` is when the oldest card was computed. See docs/DASHBOARD_API.md.",
)
async def dashboard(
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
    period: Annotated[Literal["today", "month", "fy"], Query()] = "month",
    compare: Annotated[bool, Query()] = False,
    view: Annotated[Literal["persona", "all"], Query(description="persona (default) or all cards I may read")] = "persona",
    persona: Annotated[PersonaKey | None, Query(description="show this one of my jobs instead of the primary")] = None,
) -> DashboardOut:
    return await service.build_dashboard(db, current_user, period=period, compare=compare, view=view, persona=persona)
