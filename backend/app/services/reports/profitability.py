"""Profitability & cost analysis reports."""

import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.core.exceptions import ValidationError
from app.models.accounts import Account, GLEntry
from app.schemas.report_envelope import ChartHint, Column, ReportResult
from app.services.reports import common
from app.services.reports.common import ZERO, money
from app.services.reports.registry import Param, register_report

# Year-end closing vouchers move the whole year's profit and loss to equity; counting them
# would wipe out the very expenses this report is about.
_CLOSING_VOUCHER = "Period Closing Voucher"


# --- E5 Expense Analysis ----------------------------------------------------------------


async def _expense_by_account(
    db: AsyncSession, company_id: uuid.UUID, period: common.Period
) -> dict[uuid.UUID, tuple[str, str | None, Decimal]]:
    parent = aliased(Account)
    rows = (
        await db.execute(
            select(
                Account.id, Account.account_name, parent.account_name,
                func.sum(GLEntry.debit - GLEntry.credit),
            )
            .join(Account, Account.id == GLEntry.account_id)
            .outerjoin(parent, parent.id == Account.parent_account_id)
            .where(
                GLEntry.company_id == company_id,
                Account.root_type == "Expense",
                Account.is_group.is_(False),
                GLEntry.voucher_type != _CLOSING_VOUCHER,
                GLEntry.posting_date >= period.from_date,
                GLEntry.posting_date <= period.to_date,
            )
            .group_by(Account.id, Account.account_name, parent.account_name)
        )
    ).all()
    return {a_id: (name, category, Decimal(total)) for a_id, name, category, total in rows}


@register_report(
    id="expense-analysis",
    title="Expense Analysis",
    description="Expenses by account for a period, set against an earlier period, with the biggest "
    "increases and decreases.",
    category="Profitability",
    permission=("GL Entry", "report"),
    params=(
        Param("from_date", "From", "date"),
        Param("to_date", "To", "date"),
        Param(
            "compare", "Compare with", "str", default="previous_period",
            choices=("previous_period", "same_period_last_year"),
        ),
        Param("sort", "Sort by", "str", default="amount", choices=("amount", "change")),
    ),
)
async def expense_analysis(
    db: AsyncSession,
    company_id: uuid.UUID,
    *,
    from_date: date | None = None,
    to_date: date | None = None,
    compare: str = "previous_period",
    sort: str = "amount",
) -> ReportResult:
    to_date = to_date or date.today()
    from_date = from_date or common.indian_fy(to_date).from_date
    if from_date > to_date:
        raise ValidationError("from_date must be on or before to_date")

    current_period = common.Period(from_date, to_date)
    compare_period = (
        common.same_period_last_year(current_period)
        if compare == "same_period_last_year"
        else common.previous_period(current_period)
    )
    current = await _expense_by_account(db, company_id, current_period)
    earlier = await _expense_by_account(db, company_id, compare_period)

    total = sum((v[2] for v in current.values()), ZERO)
    earlier_total = sum((v[2] for v in earlier.values()), ZERO)

    rows = []
    for account_id in current.keys() | earlier.keys():
        name, category, now = current.get(account_id, (None, None, ZERO))
        if name is None:
            name, category, _ = earlier[account_id]
        before = earlier.get(account_id, (None, None, ZERO))[2]
        if now == ZERO and before == ZERO:
            continue
        change = now - before
        rows.append(
            {
                "account_id": str(account_id),
                "account_name": name,
                "category": category,
                "amount": money(now),
                "compare_amount": money(before),
                "change": money(change),
                "change_pct": _pct(common.pct_change(now, before)),
                "share_pct": _pct(common.pct(now, total)),
            }
        )
    if sort == "change":
        rows.sort(key=lambda r: (-abs(r["change"]), r["account_name"]))
    else:
        rows.sort(key=lambda r: (-r["amount"], r["account_name"]))

    return ReportResult(
        id="expense-analysis",
        title="Expense Analysis",
        from_date=from_date,
        to_date=to_date,
        filters={
            "compare": compare, "sort": sort,
            "compare_from": compare_period.from_date, "compare_to": compare_period.to_date,
        },
        columns=[
            Column(key="account_name", label="Expense"),
            Column(key="category", label="Group"),
            Column(key="amount", label="This period", type="money"),
            Column(key="compare_amount", label="Compared with", type="money"),
            Column(key="change", label="Change", type="money"),
            Column(key="change_pct", label="Change %", type="percent"),
            Column(key="share_pct", label="Share of total", type="percent"),
        ],
        rows=rows,
        totals={
            "total_expense": money(total),
            "compare_total": money(earlier_total),
            "change": money(total - earlier_total),
            "change_pct": _pct(common.pct_change(total, earlier_total)),
        },
        total_types={"change_pct": "percent"},
        notes=[
            "Expense = debits − credits on expense accounts (leaf accounts), in company currency. Year-end "
            "closing vouchers are left out.",
            f"Compared with {compare_period.from_date:%d-%m-%Y} to {compare_period.to_date:%d-%m-%Y}.",
            "Change % = (this period − compared period) ÷ |compared period| × 100; blank when the compared "
            "period had none.",
        ],
        chart=ChartHint(kind="bar", x="account_name", y=["amount", "compare_amount"]),
    )


def _pct(value: Decimal | None) -> Decimal | None:
    return None if value is None else money(value)


# --- E7 Item Profitability Ranking ------------------------------------------------------


@register_report(
    id="item-profitability",
    title="Item Profitability Ranking",
    description="Items ranked by gross profit, with margin %, the change in margin against the "
    "previous period, and flags for loss-making items and falling margins.",
    category="Profitability",
    permission=("Sales Invoice", "report"),
    params=(
        Param("from_date", "From", "date"),
        Param("to_date", "To", "date"),
        Param("top_n", "Show top", "int", default=50),
        Param("fall_points", "Flag margin falls of (points)", "decimal", default=Decimal("5")),
        Param("only_flagged", "Only flagged items", "bool", default=False),
    ),
)
async def item_profitability(
    db: AsyncSession,
    company_id: uuid.UUID,
    *,
    from_date: date | None = None,
    to_date: date | None = None,
    top_n: int = 50,
    fall_points: Decimal = Decimal("5"),
    only_flagged: bool = False,
) -> ReportResult:
    from app.services.financial_reports.analysis import gross_profit

    to_date = to_date or date.today()
    from_date = from_date or common.indian_fy(to_date).from_date
    if from_date > to_date:
        raise ValidationError("from_date must be on or before to_date")
    if top_n < 1:
        raise ValidationError("top_n must be at least 1")

    period = common.Period(from_date, to_date)
    before = common.previous_period(period)
    now = await gross_profit(db, company_id, from_date=from_date, to_date=to_date)
    earlier = await gross_profit(db, company_id, from_date=before.from_date, to_date=before.to_date)

    def key(row) -> str:
        return row.item_code or f"name:{row.item_name}"

    earlier_margin = {key(r): r.margin_pct for r in earlier.rows if r.selling}

    rows = []
    for rank, r in enumerate(now.rows, start=1):  # already sorted by gross profit, highest first
        prev = earlier_margin.get(key(r))
        change = None if prev is None or not r.selling else r.margin_pct - prev
        flags = []
        if r.gross_profit < ZERO:
            flags.append("Loss-making")
        if r.cogs == ZERO and r.selling > ZERO:
            flags.append("No cost recorded")
        if change is not None and change <= -fall_points:
            flags.append("Margin falling")
        rows.append(
            {
                "rank": rank,
                "item_code": r.item_code,
                "item_name": r.item_name,
                "qty": r.qty,
                "selling": money(r.selling),
                "cogs": money(r.cogs),
                "gross_profit": money(r.gross_profit),
                "margin_pct": money(r.margin_pct),
                "previous_margin_pct": None if prev is None else money(prev),
                "margin_change": None if change is None else money(change),
                "flags": ", ".join(flags) or None,
            }
        )
    if only_flagged:
        rows = [r for r in rows if r["flags"]]
    shown = rows[:top_n]
    return ReportResult(
        id="item-profitability",
        title="Item Profitability Ranking",
        from_date=from_date,
        to_date=to_date,
        filters={
            "top_n": top_n, "fall_points": fall_points, "only_flagged": only_flagged,
            "compare_from": before.from_date, "compare_to": before.to_date,
        },
        columns=[
            Column(key="rank", label="#", type="int"),
            Column(key="item_name", label="Item"),
            Column(key="qty", label="Qty", type="qty"),
            Column(key="selling", label="Sales", type="money"),
            Column(key="cogs", label="Cost", type="money"),
            Column(key="gross_profit", label="Gross profit", type="money"),
            Column(key="margin_pct", label="Margin", type="percent"),
            Column(key="previous_margin_pct", label="Previous margin", type="percent"),
            Column(key="margin_change", label="Change (points)", type="percent"),
            Column(key="flags", label="Flags"),
        ],
        rows=shown,
        totals={
            "total_sales": money(now.total_selling),
            "total_cost": money(now.total_cogs),
            "total_gross_profit": money(now.total_gross_profit),
            "overall_margin_pct": money(now.margin_pct),
            "loss_making_items": sum(1 for r in now.rows if r.gross_profit < ZERO),
            "items": len(now.rows),
        },
        total_types={"overall_margin_pct": "percent"},
        notes=[
            "Gross profit = item sales (pre-tax, after discounts) − cost; margin % = gross profit ÷ sales × 100. "
            "Credit notes and opening invoices are excluded.",
            "Cost uses each item's CURRENT valuation rate, not its cost on the day of sale, so margins on older "
            "periods are only approximate when costs have moved.",
            "Service and non-stock lines carry no cost, so they show a 100% margin and are flagged 'No cost recorded'.",
            f"Previous margin is for {before.from_date:%d-%m-%Y} to {before.to_date:%d-%m-%Y}; 'Margin falling' = "
            f"a drop of {fall_points} points or more.",
        ],
        chart=ChartHint(kind="bar", x="item_name", y=["gross_profit"]),
    )
