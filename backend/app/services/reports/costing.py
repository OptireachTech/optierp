"""E4 Cost Centre / Branch P&L and E6 Break-Even Analysis, both from the ledger.

E4 splits income and expense by the cost centre each posting carries. E6 sorts expenses into variable and fixed using the
contribution-margin class set on each account (the same classes the planning module uses) and works out the break-even point.
"""

import uuid
from collections import defaultdict
from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ValidationError
from app.models.accounts import CostCenter, GLEntry
from app.schemas.report_envelope import ChartHint, Column, ReportResult
from app.services.reports import common, financials
from app.services.reports.common import ZERO, money
from app.services.reports.registry import Param, register_report

_NO_CC = "(No cost centre)"


def _round(value: Decimal | None) -> Decimal | None:
    return None if value is None else money(value)


def _period(from_date: date | None, to_date: date | None) -> tuple[date, date]:
    to_date = to_date or date.today()
    from_date = from_date or common.indian_fy(to_date).from_date
    if from_date > to_date:
        raise ValidationError("from_date must be on or before to_date")
    return from_date, to_date


# --- E4 Cost Centre / Branch P&L -------------------------------------------------------------


@register_report(
    id="cost-centre-pnl",
    title="Cost Centre / Branch P&L",
    description="Income, expenses and profit for each cost centre (branch, department, project) side by side, so you "
    "can see which parts of the business earn their keep.",
    category="Profitability",
    permission=("GL Entry", "report"),
    params=(
        Param("from_date", "From", "date"),
        Param("to_date", "To", "date"),
        Param("view", "Show", "str", default="summary", choices=("summary", "by_account")),
    ),
)
async def cost_centre_pnl(
    db: AsyncSession, company_id: uuid.UUID, *, from_date: date | None = None, to_date: date | None = None, view: str = "summary",
) -> ReportResult:
    from_date, to_date = _period(from_date, to_date)
    if view not in ("summary", "by_account"):
        raise ValidationError("view must be one of: summary, by_account")
    accounts = await financials.account_map(db, company_id)
    centres = {c.id: c.cost_center_name for c in (await db.execute(select(CostCenter).where(CostCenter.company_id == company_id))).scalars()}
    found = (
        await db.execute(
            select(GLEntry.account_id, GLEntry.cost_center_id, func.coalesce(func.sum(GLEntry.debit - GLEntry.credit), 0))
            .where(GLEntry.company_id == company_id, GLEntry.posting_date >= from_date, GLEntry.posting_date <= to_date,
                   GLEntry.voucher_type != financials.CLOSING_VOUCHER)
            .group_by(GLEntry.account_id, GLEntry.cost_center_id)
        )
    ).all()

    cells: list[tuple[str, str, str, Decimal]] = []  # (centre, account, kind, amount)
    by_centre: dict[str, dict] = defaultdict(lambda: {"income": ZERO, "expenses": ZERO})
    for account_id, centre_id, balance in found:
        account = accounts.get(account_id)
        if account is None or account.is_group:
            continue
        kind = financials.balance_class(account, accounts)
        if kind not in ("Income", "Expense"):
            continue
        amount = -Decimal(balance) if kind == "Income" else Decimal(balance)
        if amount == ZERO:
            continue
        centre = centres.get(centre_id, "(unnamed cost centre)") if centre_id else _NO_CC
        cells.append((centre, account.account_name, kind, amount))
        by_centre[centre]["income" if kind == "Income" else "expenses"] += amount
    income = sum((c["income"] for c in by_centre.values()), ZERO)
    expenses = sum((c["expenses"] for c in by_centre.values()), ZERO)

    if view == "by_account":
        rows = [
            {"cost_centre": centre, "account": name, "type": kind, "amount": money(amount)}
            for centre, name, kind, amount in sorted(cells, key=lambda c: (c[0] == _NO_CC, c[0], c[2] != "Income", c[1]))
        ]
        columns = [
            Column(key="cost_centre", label="Cost centre"),
            Column(key="account", label="Account"),
            Column(key="type", label="Type"),
            Column(key="amount", label="Amount", type="money"),
        ]
        chart = None
    else:
        rows = [
            {
                "cost_centre": centre, "income": money(v["income"]), "expenses": money(v["expenses"]),
                "profit": money(v["income"] - v["expenses"]),
                "margin_pct": _round(common.pct(v["income"] - v["expenses"], v["income"])),
                "income_share_pct": _round(common.pct(v["income"], income)),
                "expense_share_pct": _round(common.pct(v["expenses"], expenses)),
            }
            for centre, v in by_centre.items()
        ]
        rows.sort(key=lambda r: (-r["profit"], r["cost_centre"]))
        columns = [
            Column(key="cost_centre", label="Cost centre"),
            Column(key="income", label="Income", type="money"),
            Column(key="expenses", label="Expenses", type="money"),
            Column(key="profit", label="Profit (loss)", type="money"),
            Column(key="margin_pct", label="Margin", type="percent"),
            Column(key="income_share_pct", label="Share of income", type="percent"),
            Column(key="expense_share_pct", label="Share of expenses", type="percent"),
        ]
        chart = ChartHint(kind="bar", x="cost_centre", y=["income", "expenses", "profit"])
    return ReportResult(
        id="cost-centre-pnl",
        title="Cost Centre / Branch P&L",
        from_date=from_date,
        to_date=to_date,
        filters={"view": view},
        columns=columns,
        rows=rows,
        totals={
            "cost_centres": sum(1 for c in by_centre if c != _NO_CC), "income": money(income), "expenses": money(expenses),
            "profit": money(income - expenses), "margin_pct": _round(common.pct(income - expenses, income)),
            "unassigned_expenses": money(by_centre[_NO_CC]["expenses"]) if _NO_CC in by_centre else money(ZERO),
        },
        total_types={"cost_centres": "int", "margin_pct": "percent"},
        notes=[
            "Income and expense accounts (leaf accounts) as posted in the ledger, grouped by the cost centre on each ledger "
            "line. Income = credits less debits; expenses = debits less credits. Year-end closing vouchers are left out.",
            "Postings with no cost centre are shown as '(No cost centre)'. Shared costs (rent, head office) are not "
            "allocated to cost centres by this report; whatever is posted to a cost centre is what it shows.",
            "The total equals the profit and loss for the same dates.",
        ],
        chart=chart,
    )


# --- E6 Break-Even Analysis ------------------------------------------------------------------

_FIXED_CLASSES = (
    ("product_channel_fixed", "Product / channel fixed costs"),
    ("segment_bu_fixed", "Segment / business-unit fixed costs"),
    ("corporate_overhead", "Corporate overhead"),
)


@register_report(
    id="break-even-analysis",
    title="Break-Even Analysis",
    description="Splits costs into variable and fixed using each account's contribution-margin class, and works out the "
    "sales you need to cover fixed costs and how far above that you are.",
    category="Profitability",
    permission=("GL Entry", "report"),
    params=(
        Param("from_date", "From", "date"),
        Param("to_date", "To", "date"),
        Param("unclassified", "Treat unclassified expenses as", "str", default="fixed", choices=("fixed", "variable")),
    ),
)
async def break_even_analysis(
    db: AsyncSession, company_id: uuid.UUID, *, from_date: date | None = None, to_date: date | None = None,
    unclassified: str = "fixed",
) -> ReportResult:
    from_date, to_date = _period(from_date, to_date)
    if unclassified not in ("fixed", "variable"):
        raise ValidationError("unclassified must be one of: fixed, variable")
    accounts = await financials.account_map(db, company_id)
    balances = await financials.gl_balances(db, company_id, from_date=from_date, to_date=to_date, exclude_closing=True)

    income = variable = ZERO
    fixed: dict[str, Decimal] = {code: ZERO for code, _label in _FIXED_CLASSES}
    unclassified_total = ZERO
    for account_id, balance in balances.items():
        account = accounts.get(account_id)
        if account is None or account.is_group:
            continue
        kind = financials.balance_class(account, accounts)
        if kind == "Income":
            income += -balance
        elif kind == "Expense":
            if account.cm_class == "variable_cost":
                variable += balance
            elif account.cm_class in fixed:
                fixed[account.cm_class] += balance
            else:
                unclassified_total += balance
    if unclassified == "variable":
        variable += unclassified_total
        unclassified_fixed = ZERO
    else:
        unclassified_fixed = unclassified_total
    total_fixed = sum(fixed.values(), ZERO) + unclassified_fixed
    margin = income - variable
    margin_ratio = common.safe_div(margin, income)
    break_even = None if not margin_ratio or margin_ratio <= ZERO else total_fixed / margin_ratio
    safety = None if break_even is None else income - break_even
    profit = margin - total_fixed

    def line(label: str, amount: Decimal, *, bold: bool = False) -> dict:
        return {"line": label, "amount": money(amount), "percent_of_sales": _round(common.pct(amount, income)), "is_total": bold}

    rows = [line("Net sales", income, bold=True), line("Variable costs", variable), line("Contribution margin", margin, bold=True)]
    rows += [line(label, fixed[code]) for code, label in _FIXED_CLASSES if fixed[code] != ZERO]
    if unclassified_fixed != ZERO:
        rows.append(line("Unclassified expenses (treated as fixed)", unclassified_fixed))
    rows += [line("Total fixed costs", total_fixed, bold=True), line("Operating profit (loss)", profit, bold=True)]
    if break_even is not None:
        rows += [line("Break-even sales", break_even, bold=True), line("Margin of safety (sales above break-even)", safety)]
    return ReportResult(
        id="break-even-analysis",
        title="Break-Even Analysis",
        from_date=from_date,
        to_date=to_date,
        filters={"unclassified": unclassified},
        columns=[
            Column(key="line", label="Line"),
            Column(key="amount", label="Amount", type="money"),
            Column(key="percent_of_sales", label="% of net sales", type="percent"),
        ],
        rows=rows,
        totals={
            "net_sales": money(income), "variable_costs": money(variable), "contribution_margin": money(margin),
            "contribution_margin_pct": _round(None if margin_ratio is None else margin_ratio * 100),
            "fixed_costs": money(total_fixed), "operating_profit": money(profit),
            "break_even_sales": None if break_even is None else money(break_even),
            "margin_of_safety": None if safety is None else money(safety),
            "margin_of_safety_pct": None if safety is None else _round(common.pct(safety, income)),
            "operating_leverage": _round(common.safe_div(margin, profit)) if profit != ZERO else None,
            "unclassified_expenses": money(unclassified_total),
        },
        total_types={"contribution_margin_pct": "percent", "margin_of_safety_pct": "percent", "operating_leverage": "qty"},
        notes=[
            "Variable costs are expense accounts whose contribution-margin class is 'variable cost'; fixed costs are those "
            "classed as product / channel fixed, segment / business-unit fixed or corporate overhead (set on the account). "
            "Expense accounts with no class are listed as unclassified and treated as you choose in the parameter.",
            "Contribution margin = net sales − variable costs; contribution margin % = contribution margin ÷ net sales. "
            "Break-even sales = fixed costs ÷ contribution margin %; margin of safety = net sales − break-even sales.",
            "Operating leverage = contribution margin ÷ operating profit: how many times faster profit moves than sales. "
            "Break-even is blank when sales are zero or the contribution margin is not positive.",
            "A straight-line model: it assumes costs behave as classified and that the sales mix stays as it was in the period.",
        ],
    )
