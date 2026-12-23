"""The signed-in person's own work queues (mobile Home screen)."""

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ValidationError
from app.core.security import CurrentUser, get_current_user, get_tenant_db
from app.services import pending_approvals as svc

router = APIRouter(prefix="/me", tags=["me"])


class PendingItem(BaseModel):
    doctype: str
    id: str
    number: str | None = None
    party_name: str | None = None
    amount: Decimal | None = None
    posting_date: date | None = None
    created_at: datetime
    created_by_id: str | None = None
    created_by_name: str | None = None
    path: str  # the document's API path, e.g. /sales-invoices/{id}


class PendingList(BaseModel):
    items: list[PendingItem]
    total: int
    page: int
    page_size: int
    by_doctype: dict[str, int]


class PendingCount(BaseModel):
    total: int
    by_doctype: dict[str, int]


@router.get(
    "/pending",
    response_model=PendingList,
    summary="Drafts waiting for me to submit",
    description="Draft documents, across document types, that the signed-in person may submit "
    "(their roles carry Submit on that type), newest first. Members limited to their own "
    "documents see only their own. `total` is the badge number; `by_doctype` breaks it down.",
)
async def pending(
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    doctype: str | None = None,
) -> PendingList:
    if current_user.company_id is None:
        raise ValidationError("An active company is required")
    return PendingList(**await svc.list_pending(db, current_user, page=page, page_size=page_size, doctype=doctype))


@router.get(
    "/pending/count",
    response_model=PendingCount,
    summary="How many drafts wait for me to submit",
    description="Just the badge number and its split by document type.",
)
async def pending_count(
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> PendingCount:
    if current_user.company_id is None:
        raise ValidationError("An active company is required")
    return PendingCount(**await svc.count_pending(db, current_user))
