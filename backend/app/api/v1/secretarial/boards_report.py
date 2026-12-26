"""The Board's Report builder (workbench plan item 1.5): the s.134(3), Rule 8 and Rule 8A checklist
filled from the registers, and the report assembled from the published template."""

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import require_permission
from app.core.security import CurrentUser, get_tenant_db
from app.schemas.secretarial_governance import BoardsReportGenerateIn, DocumentResponse
from app.services.secretarial import boards_report as service

router = APIRouter(prefix="/secretarial/boards-report", tags=["secretarial: board's report"])

ITEM_DOCTYPE = "Secretarial Compliance Item"
DOCUMENT_DOCTYPE = "Secretarial Document"


@router.get(
    "",
    summary="The Board's report checklist for one company and year",
    description=(
        "Each item of s.134(3), Rule 8 and Rule 8A of the Accounts Rules: whether it applies and why, what the "
        "registers already hold, and the blanks the CS fills. A One Person Company or a small company gets the "
        "abridged report of Rule 8A; a company that cannot be shown to be small gets the full one. Read from the "
        "registers, never stored: what the CS typed is kept with the report document."
    ),
)
async def checklist(
    entity_id: uuid.UUID,
    fy: Annotated[str, Query(pattern=r"^\d{4}-\d{2}$")],
    current_user: Annotated[CurrentUser, Depends(require_permission(ITEM_DOCTYPE, "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
    regime: Annotated[str | None, Query(pattern="^(full|abridged)$")] = None,
) -> dict[str, Any]:
    assert current_user.company_id is not None
    return await service.build(db, entity_id, current_user.company_id, fy, regime=regime)


@router.post(
    "/generate",
    response_model=DocumentResponse,
    status_code=201,
    summary="Draft the Board's report from the published template",
    description=(
        "Refused until a CS has published the template version with a section per item (version 3). The draft "
        "goes through the document's review and sign-off; a blank left unfilled shows as [name] and stops it "
        "being issued."
    ),
)
async def generate(
    payload: BoardsReportGenerateIn,
    current_user: Annotated[CurrentUser, Depends(require_permission(DOCUMENT_DOCTYPE, "create"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> DocumentResponse:
    doc = await service.generate(
        db,
        current_user,
        entity_id=payload.entity_id,
        fy=payload.fy,
        regime=payload.regime,
        values=payload.values,
        nil=payload.nil,
        sections=payload.sections,
    )
    return DocumentResponse.model_validate(doc)
