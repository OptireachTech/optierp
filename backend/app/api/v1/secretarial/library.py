"""The resolution and agenda library: published draft resolutions to put on an agenda."""

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import require_permission
from app.core.security import CurrentUser, get_tenant_db
from app.services.secretarial import resolution_library as service

router = APIRouter(prefix="/secretarial/library", tags=["secretarial: resolution library"])

DOCTYPE = "Secretarial Meeting"


@router.get(
    "",
    summary="Browse the resolution library",
    description=(
        "Published entries only, newest version of each. With `meeting_type` and `entity_id`, each "
        "entry says in `does_not_fit` why it does not suit that meeting or company (for example "
        "s.180 for a private company). `awaiting_review` counts entries a CS has not yet published."
    ),
)
async def browse(
    current_user: Annotated[CurrentUser, Depends(require_permission(DOCTYPE, "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
    meeting_type: Annotated[str | None, Query(pattern="^(board|agm|egm|committee|partners)$")] = None,
    entity_id: uuid.UUID | None = None,
    category: str | None = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
) -> dict[str, Any]:
    assert current_user.company_id is not None
    return await service.entries(
        db, current_user.company_id, meeting_type=meeting_type, entity_id=entity_id, category=category, q=q
    )
