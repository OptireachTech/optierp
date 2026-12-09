"""Bank Reconciliation tool endpoints — Module 02.

Import bank-statement lines, then match each to an uncleared Payment Entry /
Journal Entry (which sets that voucher's clearance_date). Read-only balance
maths stay in the existing /reports/bank-reconciliation report.
"""

import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import require_permission
from app.core.security import CurrentUser, get_tenant_db
from app.schemas.accounts import (
    BankReconciliationSummary,
    BankReconUnclearedRow,
    BankTransactionCreateVoucherIn,
    BankTransactionImportIn,
    BankTransactionMatchIn,
    BankTransactionPayInvoiceIn,
    BankTransactionResponse,
    InvoiceMatchSuggestion,
)
from app.schemas.accounts.payments import (
    AutoMatchIn,
    AutoMatchResult,
    BankReconciliationStatement,
    BankTransactionPairIn,
    BankTransactionRecordPaymentIn,
    BankTransactionReturnedChequeIn,
    BankTransactionTransferIn,
    BankTransactionChargesIn,
    BankTransactionTaxPaymentIn,
    MatchOptions,
    SettlementProposal,
    SettlementProposalIn,
)
from app.core.exceptions import PermissionDeniedError
from app.core.permissions import has_permission
from app.schemas.common import ListResponse
from app.services import bank_reconciliation_tool as service

router = APIRouter(prefix="/bank-transactions", tags=["accounts: bank reconciliation"])


@router.post(
    "/import",
    response_model=list[BankTransactionResponse],
    status_code=201,
    summary="Import bank-statement lines",
    description="Bulk-create Bank Transactions for a bank account. Each line is a "
    "deposit OR a withdrawal. Lines start Unreconciled. Lines already imported (same date, "
    "amounts, reference and description) are skipped unless allow_duplicates.",
)
async def import_transactions(
    payload: BankTransactionImportIn,
    current_user: Annotated[CurrentUser, Depends(require_permission("Bank Transaction", "create"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> list[BankTransactionResponse]:
    created = await service.import_transactions(db, payload, current_user)
    return [BankTransactionResponse.model_validate(t) for t in created]


@router.get(
    "",
    response_model=ListResponse[BankTransactionResponse],
    summary="List bank transactions for an account",
    description="Filter by status (Unreconciled | Partially Reconciled | Reconciled, or Open for "
    "everything not fully reconciled). Oldest first.",
)
async def list_transactions(
    current_user: Annotated[CurrentUser, Depends(require_permission("Bank Transaction", "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
    bank_account_id: uuid.UUID,
    status: Annotated[str | None, Query(pattern="^(Unreconciled|Partially Reconciled|Reconciled|Open)$")] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=500)] = 100,
) -> ListResponse[BankTransactionResponse]:
    rows, total = await service.list_transactions(
        db, current_user.company_id, bank_account_id=bank_account_id,
        status=status, page=page, page_size=page_size,
    )
    return ListResponse(
        items=[BankTransactionResponse.model_validate(t) for t in rows],
        total=total, page=page, page_size=page_size,
    )


@router.get(
    "/summary",
    response_model=BankReconciliationSummary,
    summary="Reconciliation progress + balances for a bank account",
)
async def get_summary(
    current_user: Annotated[CurrentUser, Depends(require_permission("Bank Transaction", "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
    bank_account_id: uuid.UUID,
) -> BankReconciliationSummary:
    return await service.summary(db, current_user.company_id, bank_account_id)


@router.get(
    "/reconciliation-statement",
    response_model=BankReconciliationStatement,
    summary="Bank reconciliation statement (BRS)",
    description="Balance per books on a date, adjusted for what only the books or only the bank "
    "has, against the closing balance of the statement. Without as_of: the latest statement's date.",
)
async def get_reconciliation_statement(
    current_user: Annotated[CurrentUser, Depends(require_permission("Bank Transaction", "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
    bank_account_id: uuid.UUID,
    as_of: date | None = None,
) -> BankReconciliationStatement:
    return await service.reconciliation_statement(db, current_user.company_id, bank_account_id, as_of)


@router.get(
    "/reconciliation-statement/pdf",
    summary="Bank reconciliation statement as PDF",
    response_class=Response,
)
async def get_reconciliation_statement_pdf(
    current_user: Annotated[CurrentUser, Depends(require_permission("Bank Transaction", "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
    bank_account_id: uuid.UUID,
    as_of: date | None = None,
) -> Response:
    from app.core.pdf import html_to_pdf, render_print_format  # noqa: PLC0415
    from app.services.accounts_common import get_company  # noqa: PLC0415

    brs = await service.reconciliation_statement(db, current_user.company_id, bank_account_id, as_of)
    company = await get_company(db, current_user.company_id)
    from app.services.reports.export import indian_grouping  # noqa: PLC0415

    def money(value) -> str:
        return "" if value is None else f"₹ {indian_grouping(value)}"

    html = render_print_format(
        "bank_reconciliation_statement.html", {"doc": brs, "company": company, "money": money},
    )
    pdf = html_to_pdf(html)
    filename = f"BRS-{brs.account_name}-{brs.as_of.isoformat()}.pdf".replace(" ", "_").replace("/", "-")
    return Response(content=pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.get(
    "/by-voucher",
    response_model=list[BankTransactionResponse],
    summary="Statement lines a voucher is matched to",
)
async def lines_for_voucher(
    current_user: Annotated[CurrentUser, Depends(require_permission("Bank Transaction", "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
    voucher_type: Annotated[str, Query(pattern="^(Payment Entry|Journal Entry)$")],
    voucher_id: uuid.UUID,
) -> list[BankTransactionResponse]:
    rows = await service.lines_for_voucher(db, current_user.company_id, voucher_type, voucher_id)
    return [BankTransactionResponse.model_validate(t) for t in rows]


@router.post(
    "/auto-match",
    response_model=AutoMatchResult,
    summary="Match every line that has one obvious voucher",
    description="A line is matched when exactly one open voucher has its amount and either the "
    "voucher's reference is on the line or nothing else of that amount competes within 15 days.",
)
async def auto_match(
    payload: AutoMatchIn,
    current_user: Annotated[CurrentUser, Depends(require_permission("Bank Transaction", "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> AutoMatchResult:
    lines = await service.auto_match(db, current_user.company_id, payload.bank_account_id, current_user)
    return AutoMatchResult(matched=len(lines), lines=[BankTransactionResponse.model_validate(t) for t in lines])


@router.get(
    "/{txn_id}/match-options",
    response_model=MatchOptions,
    summary="Everything a line could be matched to",
    description="Open vouchers on the line's bank account ranked by likelihood (exact amount, "
    "reference on the line, nearest amount and date), combinations of 2-4 vouchers that add up to "
    "the line, and opposite lines it could be paired with.",
)
async def match_options(
    txn_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(require_permission("Bank Transaction", "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> MatchOptions:
    return await service.match_options(db, current_user.company_id, txn_id)


@router.post(
    "/{txn_id}/record-payment",
    response_model=BankTransactionResponse,
    summary="Record a receipt or payment from a line",
    description="Creates, submits and clears a Payment Entry for what is open of the line, "
    "settling the chosen invoices of one party; the rest stays on account.",
)
async def record_payment(
    txn_id: uuid.UUID,
    payload: BankTransactionRecordPaymentIn,
    current_user: Annotated[CurrentUser, Depends(require_permission("Bank Transaction", "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> BankTransactionResponse:
    return BankTransactionResponse.model_validate(
        await service.record_payment(db, current_user.company_id, txn_id, payload, current_user)
    )


@router.post(
    "/{txn_id}/settlement-proposal",
    response_model=SettlementProposal,
    summary="Take the party's invoices apart and explain the line",
    description="Each open invoice of the party split into what the bank should show (net), "
    "TDS pending and GST; the invoices this line settles; and typed adjustments (TDS, GST-TDS, "
    "discount, interest, rounding) that explain the difference. Nothing is saved.",
)
async def settlement_proposal(
    txn_id: uuid.UUID,
    payload: SettlementProposalIn,
    current_user: Annotated[CurrentUser, Depends(require_permission("Bank Transaction", "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> SettlementProposal:
    return await service.settlement_proposal(db, current_user.company_id, txn_id, payload)


@router.post(
    "/{txn_id}/charges",
    response_model=BankTransactionResponse,
    summary="Bank charges with GST, or interest net of TDS",
    description="A journal for what is open of the line, with the GST inside it split out as input "
    "credit (₹59 = ₹50 + ₹9), or interest credited grossed up by the TDS the bank kept back.",
)
async def record_charges(
    txn_id: uuid.UUID,
    payload: BankTransactionChargesIn,
    current_user: Annotated[CurrentUser, Depends(require_permission("Bank Transaction", "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> BankTransactionResponse:
    return BankTransactionResponse.model_validate(
        await service.record_charges(db, current_user.company_id, txn_id, payload, current_user)
    )


@router.post(
    "/{txn_id}/tax-payment",
    response_model=BankTransactionResponse,
    summary="The line is a TDS, TCS or GST deposit",
    description="Clears the liability heads (TDS/TCS payable, or GST output less input credit) with "
    "a journal matched to the line, and keeps the challan identifiers.",
)
async def tax_payment(
    txn_id: uuid.UUID,
    payload: BankTransactionTaxPaymentIn,
    current_user: Annotated[CurrentUser, Depends(require_permission("Bank Transaction", "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> BankTransactionResponse:
    return BankTransactionResponse.model_validate(
        await service.tax_payment(db, current_user.company_id, txn_id, payload, current_user)
    )


@router.post(
    "/{txn_id}/transfer",
    response_model=BankTransactionResponse,
    summary="The line is a transfer between own accounts",
    description="Creates an Internal Transfer payment between this bank and another bank or cash "
    "account and matches it; the other account's statement line then matches the same payment.",
)
async def transfer(
    txn_id: uuid.UUID,
    payload: BankTransactionTransferIn,
    current_user: Annotated[CurrentUser, Depends(require_permission("Bank Transaction", "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> BankTransactionResponse:
    return BankTransactionResponse.model_validate(
        await service.transfer(db, current_user.company_id, txn_id, payload, current_user)
    )


@router.post(
    "/{txn_id}/pair",
    response_model=BankTransactionResponse,
    summary="Pair two opposite lines that cancel out",
)
async def pair(
    txn_id: uuid.UUID,
    payload: BankTransactionPairIn,
    current_user: Annotated[CurrentUser, Depends(require_permission("Bank Transaction", "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> BankTransactionResponse:
    return BankTransactionResponse.model_validate(
        await service.pair(db, current_user.company_id, txn_id, payload, current_user)
    )


@router.post(
    "/{txn_id}/returned-cheque",
    response_model=BankTransactionResponse,
    summary="A returned (bounced) cheque",
    description="This withdrawal returns the cheque credited on the deposit line: the receipt "
    "matched to the deposit is cancelled (its invoices are due again) and the two lines are "
    "paired. Needs cancel permission on Payment Entry.",
)
async def returned_cheque(
    txn_id: uuid.UUID,
    payload: BankTransactionReturnedChequeIn,
    current_user: Annotated[CurrentUser, Depends(require_permission("Bank Transaction", "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> BankTransactionResponse:
    if not await has_permission(db, current_user, "Payment Entry", "cancel"):
        raise PermissionDeniedError(
            "A returned cheque cancels the receipt: that needs 'cancel' on Payment Entry "
            "(an Accounts Manager)."
        )
    return BankTransactionResponse.model_validate(
        await service.returned_cheque(db, current_user.company_id, txn_id, payload, current_user)
    )


@router.delete(
    "/{txn_id}/matches/{match_id}",
    response_model=BankTransactionResponse,
    summary="Remove one match from a line",
    description="A voucher the tool created from the line is cancelled; a voucher already in "
    "the books is only un-cleared; a paired line is released too.",
)
async def unmatch_one(
    txn_id: uuid.UUID,
    match_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(require_permission("Bank Transaction", "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> BankTransactionResponse:
    return BankTransactionResponse.model_validate(
        await service.unmatch_one(db, current_user.company_id, txn_id, match_id, current_user)
    )


@router.get(
    "/{txn_id}/match-suggestions",
    response_model=list[BankReconUnclearedRow],
    summary="Suggested vouchers to match a statement line",
    description="Uncleared Payment Entries / Journal Entries on this bank account "
    "whose amount equals the line (within a cent), nearest date first.",
)
async def match_suggestions(
    txn_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(require_permission("Bank Transaction", "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> list[BankReconUnclearedRow]:
    return await service.match_suggestions(db, current_user.company_id, txn_id)


@router.post(
    "/{txn_id}/reconcile",
    response_model=BankTransactionResponse,
    summary="Match a statement line to a voucher",
    description="Match a line to one or more open vouchers (``vouchers``: type, id, optional "
    "amount for part of a voucher), or the old single ``voucher_type`` + ``voucher_id``. "
    "Together they may not exceed the line; less leaves it Partially Reconciled. With "
    "``difference_account_id`` the rest of the line is posted there as a journal entry.",
)
async def reconcile(
    txn_id: uuid.UUID,
    payload: BankTransactionMatchIn,
    current_user: Annotated[CurrentUser, Depends(require_permission("Bank Transaction", "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> BankTransactionResponse:
    return BankTransactionResponse.model_validate(
        await service.reconcile(db, current_user.company_id, txn_id, payload, current_user)
    )


@router.get(
    "/{txn_id}/invoice-suggestions",
    response_model=list[InvoiceMatchSuggestion],
    summary="Open invoices a line could settle",
    description="Sales invoices for a deposit, Purchase invoices for a withdrawal — those with "
    "outstanding > 0: the party the line names first, then the closest amount. With party_id: "
    "that party's open invoices, oldest first.",
)
async def invoice_suggestions(
    txn_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(require_permission("Bank Transaction", "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
    party_id: uuid.UUID | None = None,
) -> list[InvoiceMatchSuggestion]:
    return await service.invoice_suggestions(db, current_user.company_id, txn_id, party_id)


@router.post(
    "/{txn_id}/pay-invoice",
    response_model=BankTransactionResponse,
    summary="Settle an open invoice from a bank line",
    description="Creates + submits a Payment Entry (Receive/Pay) allocated to the chosen invoice, "
    "clears it, and matches the line. The invoice's outstanding drops automatically.",
)
async def pay_invoice(
    txn_id: uuid.UUID,
    payload: BankTransactionPayInvoiceIn,
    current_user: Annotated[CurrentUser, Depends(require_permission("Bank Transaction", "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> BankTransactionResponse:
    return BankTransactionResponse.model_validate(
        await service.pay_invoice(db, current_user.company_id, txn_id, payload, current_user)
    )


@router.post(
    "/{txn_id}/create-voucher",
    response_model=BankTransactionResponse,
    summary="Create a Journal Entry from an unmatched line",
    description="For lines with no existing voucher (bank charges, interest, …). Posts the "
    "bank movement against the chosen contra account, submits + clears the JE, and matches it.",
)
async def create_voucher(
    txn_id: uuid.UUID,
    payload: BankTransactionCreateVoucherIn,
    current_user: Annotated[CurrentUser, Depends(require_permission("Bank Transaction", "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> BankTransactionResponse:
    return BankTransactionResponse.model_validate(
        await service.create_voucher(db, current_user.company_id, txn_id, payload, current_user)
    )


@router.post(
    "/{txn_id}/unreconcile",
    response_model=BankTransactionResponse,
    summary="Undo a match",
    description="Clears the matched voucher's clearance_date and re-opens the line. If the tool "
    "created the voucher (from an unmatched line), it is cancelled.",
)
async def unreconcile(
    txn_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(require_permission("Bank Transaction", "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> BankTransactionResponse:
    return BankTransactionResponse.model_validate(
        await service.unreconcile(db, current_user.company_id, txn_id, current_user)
    )


@router.delete(
    "/{txn_id}",
    status_code=204,
    summary="Delete a mis-imported line",
    description="Only allowed when the line is unreconciled (unmatch it first).",
)
async def delete_transaction(
    txn_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(require_permission("Bank Transaction", "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> None:
    await service.delete_transaction(db, current_user.company_id, txn_id, current_user)
