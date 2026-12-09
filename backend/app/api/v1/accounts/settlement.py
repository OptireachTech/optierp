"""Settlement control: loops that are still open (docs/BANK_RECONCILIATION_SETTLEMENT_PLAN.md §4.6)."""

import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import require_permission
from app.core.security import CurrentUser, get_tenant_db
from app.schemas.accounts.payments import (
    CloseDeductionIn, OpenItemsReport, PaymentDeductionResponse, TaxDues,
)
from app.services import settlement as service

router = APIRouter(prefix="/settlement", tags=["accounts: settlement"])


@router.get(
    "/open-items",
    response_model=OpenItemsReport,
    summary="Every loop that has not closed",
    description="TDS customers kept back and not yet seen in 26AS, TDS/TCS to deposit, GST-TDS to be "
    "credited, retention, supplier credit notes to receive, invoices paid in part, supplier bills "
    "past 180 days (ITC) and MSME bills past 45 days, advances not adjusted, bank lines not reconciled.",
)
async def open_items(
    current_user: Annotated[CurrentUser, Depends(require_permission("Payment Entry", "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
    as_of: Annotated[date | None, Query()] = None,
) -> OpenItemsReport:
    return await service.open_items(db, current_user.company_id, as_of)


@router.post(
    "/deductions/{deduction_id}/close",
    response_model=PaymentDeductionResponse,
    summary="Close the loop a deduction opened",
    description="TDS seen in Form 26AS, GST-TDS credited to the cash ledger, retention released, a "
    "supplier's credit note received: with the date and a reference.",
)
async def close_deduction(
    deduction_id: uuid.UUID,
    payload: CloseDeductionIn,
    current_user: Annotated[CurrentUser, Depends(require_permission("Payment Entry", "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> PaymentDeductionResponse:
    return PaymentDeductionResponse.model_validate(await service.close_deduction(
        db, current_user.company_id, deduction_id, payload.closed_on, payload.closure_ref, current_user,
    ))


@router.get(
    "/tax-dues",
    response_model=TaxDues,
    summary="What a TDS, TCS or GST deposit should pay",
    description="Head by head for the period: TDS/TCS deducted or collected, or GST output tax less "
    "the input credit used; with the due date and what was already deposited.",
)
async def tax_dues(
    current_user: Annotated[CurrentUser, Depends(require_permission("Bank Transaction", "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
    kind: Annotated[str, Query(pattern="^(TDS|TCS|GST)$")],
    period_from: Annotated[date, Query()],
    period_to: Annotated[date, Query()],
) -> TaxDues:
    return await service.tax_dues(db, current_user.company_id, kind, period_from, period_to, current_user)
