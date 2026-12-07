"""D5 Payment Mode Analysis and D7 Bank Reconciliation Ageing.

D5 splits submitted payment entries by mode of payment (cash, UPI, bank transfer, cheque ...). D7 reuses the existing bank
reconciliation statement for every bank account and ages what has not cleared, to show stale cheques and stuck deposits.
"""

import uuid
from collections import defaultdict
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ValidationError
from app.models.accounts import Account, ModeOfPayment, PaymentEntry
from app.schemas.report_envelope import ChartHint, Column, ReportResult
from app.services.financial_reports.receivables import bank_reconciliation
from app.services.reports import common
from app.services.reports.common import ZERO, money
from app.services.reports.registry import Param, register_report

_NOT_RECORDED = "(Mode not recorded)"
_STALE_DAYS = 90  # a cheque is valid for three months
_BUCKETS = ((0, 30, "0-30 days"), (31, 60, "31-60 days"), (61, 90, "61-90 days"), (91, 10**6, "Over 90 days"))


def _round(value: Decimal | None) -> Decimal | None:
    return None if value is None else money(value)


# --- D5 Payment Mode & Receipts Analysis -----------------------------------------------------


@register_report(
    id="payment-mode-analysis",
    title="Payment Mode Analysis",
    description="Money received from customers (or paid to suppliers) split by mode of payment — cash, bank transfer, "
    "cheque, UPI — overall or month by month.",
    category="Cash & liquidity",
    permission=("Payment Entry", "report"),
    params=(
        Param("from_date", "From", "date"),
        Param("to_date", "To", "date"),
        Param("direction", "Show", "str", default="receive", choices=("receive", "pay")),
        Param("view", "Break down", "str", default="by_mode", choices=("by_mode", "by_month")),
    ),
)
async def payment_mode_analysis(
    db: AsyncSession, company_id: uuid.UUID, *, from_date: date | None = None, to_date: date | None = None,
    direction: str = "receive", view: str = "by_mode",
) -> ReportResult:
    to_date = to_date or date.today()
    from_date = from_date or common.indian_fy(to_date).from_date
    if from_date > to_date:
        raise ValidationError("from_date must be on or before to_date")
    if direction not in ("receive", "pay") or view not in ("by_mode", "by_month"):
        raise ValidationError("direction must be receive or pay, and view by_mode or by_month")
    kind = "Receive" if direction == "receive" else "Pay"
    modes = {m.id: m.mode_name for m in (await db.execute(select(ModeOfPayment).where(ModeOfPayment.company_id == company_id))).scalars()}
    entries = (
        await db.execute(
            select(PaymentEntry).where(
                PaymentEntry.company_id == company_id, PaymentEntry.docstatus == 1, PaymentEntry.payment_type == kind,
                PaymentEntry.posting_date >= from_date, PaymentEntry.posting_date <= to_date,
            )
        )
    ).scalars().all()

    groups: dict[tuple, dict] = defaultdict(lambda: {"count": 0, "amount": ZERO})
    for e in entries:
        amount = Decimal(e.received_amount) * Decimal(e.target_exchange_rate) if kind == "Receive" \
            else Decimal(e.paid_amount) * Decimal(e.source_exchange_rate)
        mode = modes.get(e.mode_of_payment_id, _NOT_RECORDED) if e.mode_of_payment_id else _NOT_RECORDED
        key = (mode,) if view == "by_mode" else (f"{e.posting_date:%Y-%m}", mode)
        groups[key]["count"] += 1
        groups[key]["amount"] += amount
    total = sum((g["amount"] for g in groups.values()), ZERO)
    word = "received" if kind == "Receive" else "paid"
    if view == "by_mode":
        rows = [
            {"mode": k[0], "payments": g["count"], "amount": money(g["amount"]),
             "share_pct": _round(common.pct(g["amount"], total)),
             "average_payment": money(g["amount"] / g["count"])}
            for k, g in groups.items()
        ]
        rows.sort(key=lambda r: (-r["amount"], r["mode"]))
        columns = [
            Column(key="mode", label="Mode of payment"),
            Column(key="payments", label="Payments", type="int"),
            Column(key="amount", label=f"Amount {word}", type="money"),
            Column(key="share_pct", label="Share", type="percent"),
            Column(key="average_payment", label="Average payment", type="money"),
        ]
    else:
        month_total: dict[str, Decimal] = defaultdict(Decimal)
        for (month, _mode), g in groups.items():
            month_total[month] += g["amount"]
        rows = [
            {"month": k[0], "mode": k[1], "payments": g["count"], "amount": money(g["amount"]),
             "share_of_month_pct": _round(common.pct(g["amount"], month_total[k[0]]))}
            for k, g in groups.items()
        ]
        rows.sort(key=lambda r: (r["month"], -r["amount"], r["mode"]))
        columns = [
            Column(key="month", label="Month"),
            Column(key="mode", label="Mode of payment"),
            Column(key="payments", label="Payments", type="int"),
            Column(key="amount", label=f"Amount {word}", type="money"),
            Column(key="share_of_month_pct", label="Share of the month", type="percent"),
        ]
    return ReportResult(
        id="payment-mode-analysis",
        title="Payment Mode Analysis",
        from_date=from_date,
        to_date=to_date,
        filters={"direction": direction, "view": view},
        columns=columns,
        rows=rows,
        totals={
            "payments": len(entries), "total_amount": money(total),
            "modes": len({k[-1] for k in groups}),
            "not_recorded_pct": _round(common.pct(sum((g["amount"] for k, g in groups.items() if k[-1] == _NOT_RECORDED), ZERO), total)),
        },
        total_types={"payments": "int", "modes": "int", "not_recorded_pct": "percent"},
        notes=[
            f"Submitted payment entries of type {'Receive' if kind == 'Receive' else 'Pay'} dated in the period, at the amount "
            f"{word} in company currency. Transfers between your own accounts are not included.",
            "The mode comes from the 'Mode of Payment' field on the payment entry; payments entered without one are grouped "
            "as '(Mode not recorded)'. UPI, cheque and so on appear only if they are set up as modes of payment.",
            "Advance and unallocated payments are included, because the analysis is of money moved, not of invoices settled.",
        ],
        chart=ChartHint(kind="bar", x="mode", y=["amount"]),
    )


# --- D7 Bank Reconciliation Ageing -----------------------------------------------------------


@register_report(
    id="bank-reconciliation-ageing",
    title="Bank Reconciliation Ageing",
    description="Entries on bank accounts that have not cleared the bank, grouped by age — outstanding cheques at risk of "
    "going stale and deposits that never showed up.",
    category="Cash & liquidity",
    permission=("GL Entry", "report"),
    params=(Param("as_of", "As on", "date"),),
)
async def bank_reconciliation_ageing(db: AsyncSession, company_id: uuid.UUID, *, as_of: date | None = None) -> ReportResult:
    as_of = as_of or date.today()
    accounts = (
        await db.execute(
            select(Account).where(Account.company_id == company_id, Account.account_type == "Bank", Account.is_group.is_(False),
                                  Account.disabled.is_(False)).order_by(Account.account_name)
        )
    ).scalars().all()
    rows, bucket_amount = [], {label: ZERO for _a, _b, label in _BUCKETS}
    stale = ZERO
    stale_count = 0
    for account in accounts:
        report = await bank_reconciliation(db, company_id, gl_account_id=account.id, as_of=as_of)
        for u in report.uncleared_entries:
            age = (as_of - u.posting_date).days
            label = next(label for lo, hi, label in _BUCKETS if lo <= age <= hi)
            outgoing = u.amount < ZERO
            is_stale = outgoing and age > _STALE_DAYS
            bucket_amount[label] += abs(u.amount)
            if is_stale:
                stale += abs(u.amount)
                stale_count += 1
            rows.append(
                {
                    "account": account.account_name, "voucher_type": u.voucher_type, "voucher_no": u.voucher_no,
                    "posting_date": u.posting_date, "reference_no": u.reference_no,
                    "kind": "Payment not cleared" if outgoing else "Deposit not cleared",
                    "amount": money(abs(u.amount)), "age_days": age, "age_band": label,
                    "risk": "Stale cheque risk (over 90 days)" if is_stale else None,
                }
            )
    rows.sort(key=lambda r: (-r["age_days"], r["account"], r["voucher_no"]))
    return ReportResult(
        id="bank-reconciliation-ageing",
        title="Bank Reconciliation Ageing",
        as_of=as_of,
        columns=[
            Column(key="account", label="Bank account"),
            Column(key="voucher_type", label="Voucher"),
            Column(key="voucher_no", label="No."),
            Column(key="posting_date", label="Date", type="date"),
            Column(key="reference_no", label="Cheque / reference"),
            Column(key="kind", label="Kind"),
            Column(key="amount", label="Amount", type="money"),
            Column(key="age_days", label="Age (days)", type="int"),
            Column(key="age_band", label="Age band"),
            Column(key="risk", label="Risk"),
        ],
        rows=rows,
        totals={
            "uncleared_items": len(rows),
            **{f"amount_{label.split()[0].replace('-', '_').lower()}": money(v) for label, v in bucket_amount.items()},
            "stale_payments": stale_count,
            "stale_amount": money(stale),
            "oldest_days": max((r["age_days"] for r in rows), default=None),
        },
        total_types={"uncleared_items": "int", "stale_payments": "int", "oldest_days": "int"},
        notes=[
            "Uncleared = submitted payment entries and journal entries on a bank account, dated on or before the date, with no "
            "bank clearance date or one after it (set when the entry is matched in bank reconciliation).",
            "Payments not cleared are cheques or transfers issued but not yet seen by the bank; deposits not cleared are "
            "receipts recorded but not yet credited. Amounts are shown without a sign; age counts from the voucher date.",
            f"A payment older than {_STALE_DAYS} days is flagged as a stale-cheque risk: cheques are valid for three months, so "
            "the payee may need a fresh one. Cash accounts are not included.",
        ],
    )
