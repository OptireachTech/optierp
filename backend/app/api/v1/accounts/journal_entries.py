"""Journal Entry endpoints — Module 02."""

import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import require_permission
from app.core.security import CurrentUser, get_current_user, get_tenant_db
from app.schemas.accounts import JournalEntryCreate, JournalEntryListItem, JournalEntryResponse
from app.schemas.common import ListResponse
from app.services import journal_entry as service

router = APIRouter(prefix="/journal-entries", tags=["accounts: journal entries"])


class ClearanceUpdate(BaseModel):
    clearance_date: date


@router.post(
    "",
    response_model=JournalEntryResponse,
    status_code=201,
    summary="Create a Journal Entry (draft)",
    description="Balanced multi-row voucher; party is mandatory on receivable/payable "
    "rows. Example: Dr Rent Expense 5000 / Cr Cash 5000.",
)
async def create(
    payload: JournalEntryCreate,
    current_user: Annotated[CurrentUser, Depends(require_permission("Journal Entry", "create"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> JournalEntryResponse:
    return JournalEntryResponse.model_validate(
        await service.create_journal_entry(db, payload, current_user)
    )


@router.put(
    "/{doc_id}",
    response_model=JournalEntryResponse,
    summary="Edit a draft Journal Entry",
    description="Rewrites a draft in place from the same body as create: it keeps its id, number, "
    "attachments and audit trail, and everything is recomputed and re-validated as on create. "
    "Only while it is a draft (409 otherwise). Needs Write; members limited to their own "
    "documents can edit only their own.",
)
async def update(
    doc_id: uuid.UUID,
    payload: JournalEntryCreate,
    # the Write check (narrowed to own documents for if_owner grants) is made in the service
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> JournalEntryResponse:
    return JournalEntryResponse.model_validate(
        await service.update_journal_entry(db, doc_id, payload, current_user)
    )


@router.get(
    "",
    response_model=ListResponse[JournalEntryListItem],
    summary="List Journal Entries",
    description="Paginated, newest first; filter by docstatus (0/1/2).",
)
async def list_entries(
    current_user: Annotated[CurrentUser, Depends(require_permission("Journal Entry", "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 20,
    docstatus: Annotated[int | None, Query(ge=0, le=2)] = None,
) -> ListResponse[JournalEntryListItem]:
    entries, total = await service.list_journal_entries(
        db, current_user.company_id, page, page_size, docstatus
    )
    return ListResponse(
        items=[JournalEntryListItem.model_validate(e) for e in entries],
        total=total, page=page, page_size=page_size,
    )


@router.get(
    "/{entry_id}",
    response_model=JournalEntryResponse,
    summary="Get a Journal Entry",
    description="Full voucher with account rows.",
)
async def get_entry(
    entry_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(require_permission("Journal Entry", "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> JournalEntryResponse:
    return JournalEntryResponse.model_validate(
        await service.get_journal_entry(db, entry_id, current_user.company_id)
    )


@router.post(
    "/{entry_id}/submit",
    response_model=JournalEntryResponse,
    summary="Submit a Journal Entry",
    description="Posts the GL entries (docstatus 0 -> 1). The voucher must balance.",
)
async def submit(
    entry_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(require_permission("Journal Entry", "submit"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> JournalEntryResponse:
    return JournalEntryResponse.model_validate(
        await service.submit_journal_entry(db, entry_id, current_user)
    )


@router.post(
    "/{entry_id}/cancel",
    response_model=JournalEntryResponse,
    summary="Cancel a Journal Entry",
    description="Writes reversing GL entries (docstatus 1 -> 2); the ledger stays append-only.",
)
async def cancel(
    entry_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(require_permission("Journal Entry", "cancel"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> JournalEntryResponse:
    return JournalEntryResponse.model_validate(
        await service.cancel_journal_entry(db, entry_id, current_user)
    )


@router.patch(
    "/{entry_id}/clearance",
    response_model=JournalEntryResponse,
    summary="Set the bank clearance date",
    description="Marks the date the bank cleared this entry (bank reconciliation).",
)
async def set_clearance(
    entry_id: uuid.UUID,
    payload: ClearanceUpdate,
    current_user: Annotated[CurrentUser, Depends(require_permission("Journal Entry", "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> JournalEntryResponse:
    return JournalEntryResponse.model_validate(
        await service.set_clearance_date(db, entry_id, payload.clearance_date, current_user)
    )
