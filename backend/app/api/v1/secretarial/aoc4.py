"""AOC-4 figures: the Schedule III balance sheet and statement of profit and loss (workbench plan 2.3)."""

import base64
import binascii
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from fastapi.responses import PlainTextResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ValidationError
from app.core.permissions import require_permission
from app.core.security import CurrentUser, get_tenant_db
from app.schemas.secretarial_governance import Aoc4HeadsIn, Aoc4UploadIn
from app.services.secretarial import aoc4 as service
from app.services.secretarial.common import enforce_entity_access, get_entity

router = APIRouter(prefix="/secretarial/aoc4", tags=["secretarial: filings"])

FACTS_DOCTYPE = "Secretarial Financial Facts"
MAX_UPLOAD_BYTES = 4 * 1024 * 1024


async def _entity(db: AsyncSession, entity_id: uuid.UUID, user: CurrentUser):
    assert user.company_id is not None
    await enforce_entity_access(db, entity_id, user.company_id, "Entity")
    return await get_entity(db, entity_id, user.company_id)


@router.get(
    "",
    summary="The Schedule III figures for AOC-4",
    description=(
        "From the ledger when the company's books are kept here: each account under a head, with the reason, "
        "and the accounts that could not be placed. From the upload otherwise. Checks that the balance sheet "
        "balances. Schedule III Division I only."
    ),
)
async def get_statement(
    current_user: Annotated[CurrentUser, Depends(require_permission(FACTS_DOCTYPE, "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
    entity_id: uuid.UUID = Query(...),
    fy: str = Query(..., pattern=r"^\d{4}-\d{2}$"),
) -> dict:
    entity = await _entity(db, entity_id, current_user)
    return await service.build(db, entity, fy)


@router.put("/heads", summary="Place ledger accounts under Schedule III heads")
async def put_heads(
    payload: Aoc4HeadsIn,
    current_user: Annotated[CurrentUser, Depends(require_permission(FACTS_DOCTYPE, "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> dict:
    entity = await _entity(db, payload.entity_id, current_user)
    await service.set_heads(db, current_user, entity, payload.fy, payload.account_heads)
    await db.commit()
    return await service.build(db, entity, payload.fy)


@router.post("/upload", summary="Upload the figures of a company whose books are kept elsewhere")
async def post_upload(
    payload: Aoc4UploadIn,
    current_user: Annotated[CurrentUser, Depends(require_permission(FACTS_DOCTYPE, "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> dict:
    try:
        raw = base64.b64decode(payload.content_base64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValidationError("That file could not be decoded", field="content_base64") from exc
    if len(raw) > MAX_UPLOAD_BYTES:
        raise ValidationError("That file is larger than a sheet of Schedule III figures can be", field="content_base64")
    entity = await _entity(db, payload.entity_id, current_user)
    await service.upload(db, current_user, entity, payload.fy, raw, payload.file_name)
    await db.commit()
    return await service.build(db, entity, payload.fy)


@router.get("/template", summary="The upload template: every Schedule III head", response_class=PlainTextResponse)
async def get_template(
    current_user: Annotated[CurrentUser, Depends(require_permission(FACTS_DOCTYPE, "read"))],
) -> PlainTextResponse:
    return PlainTextResponse(
        service.template_csv(), media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="aoc4-schedule-iii-template.csv"'},
    )
