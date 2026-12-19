"""Linked documents of an invoice — order, delivery, payments, journals, GST/TDS — for its
Preview tab. Read permission on the invoice opens the call; each linked document is then
filtered by the reader's own read permission on its doctype (see services.document_links)."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import require_permission
from app.core.security import CurrentUser, get_tenant_db
from app.schemas.document_links import InvoiceLinks
from app.services.document_links import invoice_links

router = APIRouter(tags=["accounts: invoice links"])

_DESCRIPTION = (
    "Every document linked to the invoice, in flow order (order → delivery → invoice → "
    "payment → tax deposit), plus its GST position, TDS/TCS withheld on it or at "
    "settlement, the period's tax deposits and its ledger postings. Documents the caller "
    "cannot read are left out; `printable` marks those they may also print."
)


@router.get("/sales-invoices/{invoice_id}/linked-documents", response_model=InvoiceLinks,
            summary="Linked documents of a Sales Invoice", description=_DESCRIPTION)
async def sales_invoice_links(
    invoice_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(require_permission("Sales Invoice", "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> InvoiceLinks:
    return await invoice_links(db, "Sales Invoice", invoice_id, current_user)


@router.get("/purchase-invoices/{invoice_id}/linked-documents", response_model=InvoiceLinks,
            summary="Linked documents of a Purchase Invoice", description=_DESCRIPTION)
async def purchase_invoice_links(
    invoice_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(require_permission("Purchase Invoice", "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> InvoiceLinks:
    return await invoice_links(db, "Purchase Invoice", invoice_id, current_user)
