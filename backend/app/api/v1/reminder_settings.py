"""Owner and manager endpoints for reminders (docs/REMINDERS_AND_NOTIFICATIONS_PLAN.md §9.5): company
settings, the dry-run preview, the sending log, and "mark filed" for GST and TDS returns."""

import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import require_any_permission, require_permission
from app.core.security import CurrentUser, get_tenant_db
from app.schemas.reminders import CompanyReminderSettingsIn, FilingMarkIn
from app.services.reminders import company as company_svc
from app.services.reminders import filing

router = APIRouter(tags=["reminders: company"])

Db = Annotated[AsyncSession, Depends(get_tenant_db)]
SettingsReader = Annotated[CurrentUser, Depends(require_permission("System Settings", "read"))]
SettingsWriter = Annotated[CurrentUser, Depends(require_permission("System Settings", "write"))]
ReturnsReader = Annotated[CurrentUser, Depends(require_any_permission(
    ("GST Return", "read"), ("GST Return", "report"), ("TDS Return", "read"), ("TDS Return", "report")))]
ReturnsWriter = Annotated[CurrentUser, Depends(require_any_permission(
    ("GST Return", "submit"), ("GST Return", "write"), ("TDS Return", "submit"), ("TDS Return", "write")))]


@router.get(
    "/settings/reminders", summary="Company reminder settings",
    description="Compulsory types per role, the types that may be made compulsory, the roles held here (with "
    "the types each may receive), and the schedule for chasing clients on request lists.",
)
async def get_settings(current_user: SettingsReader, db: Db) -> dict:
    assert current_user.company_id is not None
    return await company_svc.get(db, current_user.company_id)


@router.put("/settings/reminders", summary="Change company reminder settings (audited)")
async def put_settings(payload: CompanyReminderSettingsIn, current_user: SettingsWriter, db: Db) -> dict:
    assert current_user.company_id is not None
    return await company_svc.put(db, current_user, current_user.company_id, payload.model_dump(exclude_unset=True))


@router.get(
    "/settings/reminders/preview", summary="What the daily run would send on a day",
    description="To whom, on which stage, and why. Sends nothing and writes nothing.",
)
async def preview(current_user: SettingsReader, db: Db, on: date | None = None) -> dict:
    assert current_user.company_id is not None
    return await company_svc.preview(db, current_user.company_id, on or date.today())


@router.get("/settings/reminders/log", summary="What was sent, to whom, on which channel, and what failed")
async def sending_log(
    current_user: SettingsReader, db: Db,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 50,
    status: Annotated[str | None, Query(pattern=r"^(sent|failed|skipped|digest|nobody)$")] = None,
    type_key: Annotated[str | None, Query(max_length=60)] = None,
    channel: Annotated[str | None, Query(pattern=r"^(in_app|email|whatsapp|push)$")] = None,
) -> dict:
    assert current_user.company_id is not None
    return await company_svc.log(db, current_user.company_id, page=page, page_size=page_size, status=status,
                                 type_key=type_key, channel=channel)


@router.get(
    "/compliance/returns-filed", summary="GST and TDS returns due around now, and which are marked filed",
    description="From 90 days back to 45 days ahead. Only the returns this company files (GSTIN, not composition; "
    "TAN for TDS).",
)
async def returns_filed(current_user: ReturnsReader, db: Db) -> list[dict]:
    assert current_user.company_id is not None
    return await filing.returns_overview(db, current_user.company_id, date.today())


@router.post(
    "/compliance/filing-marks", status_code=201, summary="Mark a GST or TDS return filed",
    description="Stops its reminders for everyone at once. Needs permission to submit that kind of return.",
)
async def mark_filed(payload: FilingMarkIn, current_user: ReturnsWriter, db: Db) -> dict:
    row = await filing.mark_filed(db, current_user, payload.obligation_key, filed_on=payload.filed_on,
                                  reference=payload.reference)
    return {"id": row.id, "obligation_key": row.obligation_key, "filed_on": row.filed_on, "reference": row.reference}


@router.delete("/compliance/filing-marks/{mark_id}", status_code=204, summary="Undo a filed mark")
async def unmark(mark_id: uuid.UUID, current_user: ReturnsWriter, db: Db) -> Response:
    await filing.unmark(db, current_user, mark_id)
    return Response(status_code=204)
