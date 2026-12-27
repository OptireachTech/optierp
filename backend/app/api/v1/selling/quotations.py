"""Quotation endpoints — Module 05."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.idempotency import IdempotentRoute
from app.core.exceptions import ValidationError
from app.core.permissions import require_permission
from app.core.security import CurrentUser, get_current_user, get_tenant_db
from app.schemas.accounts import InvoiceTaxPreview
from app.schemas.buying import OrderListItem
from app.schemas.common import ListResponse
from app.schemas.selling import (
    OrderFulfillmentOut,
    OrderFulfillmentPreviewIn,
    QuotationCreate,
    QuotationResponse,
)
from app.services import quotation as service

router = APIRouter(prefix="/quotations", tags=["selling: quotations"], route_class=IdempotentRoute)


@router.post("/preview", response_model=InvoiceTaxPreview,
             summary="Preview GST + totals for a draft (nothing is saved)")
async def preview(
    payload: QuotationCreate,
    current_user: Annotated[CurrentUser, Depends(require_permission("Quotation", "create"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> InvoiceTaxPreview:
    return await service.preview_quotation(db, payload, current_user)


@router.post(
    "/check-fulfillment",
    response_model=OrderFulfillmentOut,
    summary="Preview fulfillability + cost for draft quotation lines",
)
async def check_fulfillment_preview(
    payload: OrderFulfillmentPreviewIn,
    current_user: Annotated[CurrentUser, Depends(require_permission("Quotation", "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> OrderFulfillmentOut:
    if current_user.company_id is None:
        raise ValidationError("An active company is required")
    data = await service.preview_quotation_fulfillment(
        db,
        current_user.company_id,
        items=payload.items,
        valid_till=payload.delivery_date,
        as_of=payload.as_of,
    )
    return OrderFulfillmentOut.model_validate(data)


@router.post("", response_model=QuotationResponse, status_code=201,
             summary="Create a Quotation (draft)",
             description="Rates default from selling price lists / standard rate; taxes "
                         "resolve from the customer's tax category.")
async def create(
    payload: QuotationCreate,
    current_user: Annotated[CurrentUser, Depends(require_permission("Quotation", "create"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> QuotationResponse:
    return QuotationResponse.model_validate(await service.create_quotation(db, payload, current_user))


@router.put(
    "/{doc_id}",
    response_model=QuotationResponse,
    summary="Edit a draft Quotation",
    description="Rewrites a draft in place from the same body as create: it keeps its id, number, "
    "attachments and audit trail, and everything is recomputed and re-validated as on create. "
    "Only while it is a draft (409 otherwise). Needs Write; members limited to their own "
    "documents can edit only their own.",
)
async def update(
    doc_id: uuid.UUID,
    payload: QuotationCreate,
    # the Write check (narrowed to own documents for if_owner grants) is made in the service
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> QuotationResponse:
    return QuotationResponse.model_validate(await service.update_quotation(db, doc_id, payload, current_user))


@router.get("", response_model=ListResponse[OrderListItem],
            summary="List Quotations", description="Paginated; filter by status and customer.")
async def list_quotations(
    current_user: Annotated[CurrentUser, Depends(require_permission("Quotation", "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 20,
    status: Annotated[str | None, Query(pattern="^(Draft|Open|Ordered|Cancelled|Expired)$")] = None,
    customer_id: uuid.UUID | None = None,
) -> ListResponse[OrderListItem]:
    quotations, total = await service.list_quotations(
        db, current_user.company_id, page, page_size, status, customer_id
    )
    return ListResponse(
        items=[OrderListItem.model_validate(q) for q in quotations],
        total=total, page=page, page_size=page_size,
    )


@router.get("/{quotation_id}", response_model=QuotationResponse,
            summary="Get a Quotation", description="Full quotation with items and taxes.")
async def get_quotation(
    quotation_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(require_permission("Quotation", "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> QuotationResponse:
    return QuotationResponse.model_validate(
        await service.get_quotation(db, quotation_id, current_user.company_id)
    )


@router.post(
    "/{quotation_id}/check-fulfillment",
    response_model=OrderFulfillmentOut,
    summary="Check fulfillability + manufacturing cost for a Quotation",
)
async def check_fulfillment(
    quotation_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(require_permission("Quotation", "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> OrderFulfillmentOut:
    data = await service.check_quotation_fulfillment(
        db, quotation_id, current_user.company_id
    )
    return OrderFulfillmentOut.model_validate(data)


@router.post("/{quotation_id}/submit", response_model=QuotationResponse,
             summary="Submit a Quotation",
             description="Status becomes Open; optional CTP fulfillment gate "
                         "(warn or block per Manufacturing Settings).")
async def submit(
    quotation_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(require_permission("Quotation", "submit"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> QuotationResponse:
    quotation, warnings = await service.submit_quotation(db, quotation_id, current_user)
    response = QuotationResponse.model_validate(quotation)
    response.warnings = warnings
    return response


@router.post("/{quotation_id}/cancel", response_model=QuotationResponse,
             summary="Cancel a Quotation", description="No stock or GL effect.")
async def cancel(
    quotation_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(require_permission("Quotation", "cancel"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> QuotationResponse:
    return QuotationResponse.model_validate(
        await service.cancel_quotation(db, quotation_id, current_user)
    )
