"""Books of account: Cash / Bank Book and Day Book, straight from the ledger."""

import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ValidationError
from app.models.accounts import Account, GLEntry
from app.schemas.report_envelope import Column, ReportResult
from app.services.reports.common import ZERO, month_of, money
from app.services.reports.registry import Param, register_report

_BOOK_TYPES = {"cash": ["Cash"], "bank": ["Bank"], "all": ["Cash", "Bank"]}


# --- D3 Cash / Bank Book ----------------------------------------------------------------


@register_report(
    id="cash-bank-book",
    title="Cash / Bank Book",
    description="Every receipt and payment on the cash and bank accounts in a date range, in date "
    "order, with the running balance.",
    category="Cash & liquidity",
    permission=("GL Entry", "report"),
    params=(
        Param("from_date", "From", "date"),
        Param("to_date", "To", "date"),
        Param("book", "Book", "str", default="all", choices=("all", "cash", "bank")),
        Param("account_id", "Account (optional)", "uuid"),
    ),
)
async def cash_bank_book(
    db: AsyncSession,
    company_id: uuid.UUID,
    *,
    from_date: date | None = None,
    to_date: date | None = None,
    book: str = "all",
    account_id: uuid.UUID | None = None,
) -> ReportResult:
    to_date = to_date or date.today()
    from_date = from_date or month_of(to_date).from_date
    if from_date > to_date:
        raise ValidationError("from_date must be on or before to_date")

    accounts = (
        await db.execute(
            select(Account.id, Account.account_name).where(
                Account.company_id == company_id,
                Account.account_type.in_(_BOOK_TYPES[book]),
                Account.is_group.is_(False),
                *([Account.id == account_id] if account_id else []),
            )
        )
    ).all()
    if account_id and not accounts:
        raise ValidationError("That account is not a cash or bank account of this company")
    names = dict(accounts)
    ids = list(names)

    opening = Decimal(
        (
            await db.execute(
                select(func.coalesce(func.sum(GLEntry.debit - GLEntry.credit), 0)).where(
                    GLEntry.company_id == company_id,
                    GLEntry.account_id.in_(ids),
                    GLEntry.posting_date < from_date,
                )
            )
        ).scalar_one()
    )
    entries = (
        await db.execute(
            select(GLEntry)
            .where(
                GLEntry.company_id == company_id,
                GLEntry.account_id.in_(ids),
                GLEntry.posting_date >= from_date,
                GLEntry.posting_date <= to_date,
            )
            .order_by(GLEntry.posting_date, GLEntry.creation, GLEntry.id)
        )
    ).scalars().all()

    balance, receipts, payments = opening, ZERO, ZERO
    rows: list[dict] = [
        {
            "posting_date": from_date, "voucher_type": "Opening balance", "voucher_no": None,
            "account_name": None, "against": None, "receipt": None, "payment": None,
            "balance": money(opening),
        }
    ]
    for e in entries:
        balance += e.debit - e.credit
        receipts += e.debit
        payments += e.credit
        rows.append(
            {
                "posting_date": e.posting_date,
                "voucher_type": e.voucher_type,
                "voucher_no": e.voucher_no,
                "account_name": names[e.account_id],
                "against": e.against,
                "receipt": money(e.debit) if e.debit else None,
                "payment": money(e.credit) if e.credit else None,
                "balance": money(balance),
            }
        )
    return ReportResult(
        id="cash-bank-book",
        title="Cash / Bank Book",
        from_date=from_date,
        to_date=to_date,
        filters={"book": book, "account_id": str(account_id) if account_id else None},
        columns=[
            Column(key="posting_date", label="Date", type="date"),
            Column(key="voucher_type", label="Voucher"),
            Column(key="voucher_no", label="No."),
            Column(key="account_name", label="Account"),
            Column(key="against", label="Against"),
            Column(key="receipt", label="Receipts", type="money"),
            Column(key="payment", label="Payments", type="money"),
            Column(key="balance", label="Balance", type="money"),
        ],
        rows=rows,
        totals={
            "opening_balance": money(opening),
            "total_receipts": money(receipts),
            "total_payments": money(payments),
            "closing_balance": money(balance),
        },
        notes=[
            "Receipts = debits to the account, payments = credits. Balance = opening + receipts − payments.",
            "Reversals of cancelled vouchers appear as their own lines so the book always agrees with the ledger.",
            "When several accounts are shown the balance is their combined total; pick one account for a "
            "single account's book.",
        ],
    )


# --- Day Book ---------------------------------------------------------------------------


@register_report(
    id="day-book",
    title="Day Book",
    description="Every voucher posted in a date range, one line each, in date order — for audit "
    "and for checking what was entered on a day.",
    category="Accounts",
    permission=("GL Entry", "report"),
    params=(
        Param("from_date", "From", "date"),
        Param("to_date", "To", "date"),
        Param("voucher_type", "Voucher type (optional)", "str"),
        Param("limit", "Max vouchers", "int", default=500),
    ),
)
async def day_book(
    db: AsyncSession,
    company_id: uuid.UUID,
    *,
    from_date: date | None = None,
    to_date: date | None = None,
    voucher_type: str | None = None,
    limit: int = 500,
) -> ReportResult:
    to_date = to_date or date.today()
    from_date = from_date or to_date
    if from_date > to_date:
        raise ValidationError("from_date must be on or before to_date")
    if not 1 <= limit <= 5000:
        raise ValidationError("limit must be between 1 and 5000")

    where = [
        GLEntry.company_id == company_id,
        GLEntry.posting_date >= from_date,
        GLEntry.posting_date <= to_date,
    ]
    if voucher_type:
        where.append(GLEntry.voucher_type == voucher_type)
    amount = func.sum(GLEntry.debit)
    grouped = (
        select(
            GLEntry.posting_date, GLEntry.voucher_type, GLEntry.voucher_no, GLEntry.voucher_id,
            GLEntry.is_cancellation, amount, func.min(GLEntry.remarks),
        )
        .where(*where)
        .group_by(
            GLEntry.posting_date, GLEntry.voucher_type, GLEntry.voucher_no, GLEntry.voucher_id,
            GLEntry.is_cancellation,
        )
    )
    total_vouchers = (await db.execute(select(func.count()).select_from(grouped.subquery()))).scalar_one()
    result = (
        await db.execute(
            grouped.order_by(GLEntry.posting_date, GLEntry.voucher_no, GLEntry.is_cancellation).limit(limit)
        )
    ).all()
    rows = [
        {
            "posting_date": d, "voucher_type": vt, "voucher_no": no, "voucher_id": str(vid),
            "entry": "Reversal" if cancelled else "Posting",
            "amount": money(amt), "remarks": remarks,
        }
        for d, vt, no, vid, cancelled, amt, remarks in result
    ]
    notes = [
        "Amount = total debits of the voucher (equal to its total credits).",
        "A cancelled voucher shows twice: its original posting and its reversal.",
    ]
    if total_vouchers > limit:
        notes.append(f"Showing the first {limit} of {total_vouchers} vouchers — narrow the dates or raise the limit.")
    return ReportResult(
        id="day-book",
        title="Day Book",
        from_date=from_date,
        to_date=to_date,
        filters={"voucher_type": voucher_type, "limit": limit},
        columns=[
            Column(key="posting_date", label="Date", type="date"),
            Column(key="voucher_type", label="Voucher"),
            Column(key="voucher_no", label="No."),
            Column(key="entry", label="Entry"),
            Column(key="amount", label="Amount", type="money"),
            Column(key="remarks", label="Remarks"),
        ],
        rows=rows,
        totals={"vouchers": total_vouchers, "amount_shown": money(sum((r["amount"] for r in rows), ZERO))},
        notes=notes,
    )
