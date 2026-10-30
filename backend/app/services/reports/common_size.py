"""E3 Common-Size Statements: every line of the profit and loss as a percentage of income, or of the balance sheet
as a percentage of total assets, so the shape of the business can be compared across years and with other firms.

Same ledger reading as the Comparative Statements (leaf accounts, capital accounts counted as equity, year-end closing
vouchers left out of the profit and loss).
"""

import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ValidationError
from app.schemas.report_envelope import ChartHint, Column, ReportResult
from app.services.reports import common, financials
from app.services.reports.common import ZERO, money
from app.services.reports.registry import Param, register_report


def _pct(part: Decimal, whole: Decimal) -> Decimal | None:
    value = common.pct(part, whole)
    return None if value is None else money(value)


@register_report(
    id="common-size-statements",
    title="Common-Size Statements",
    description="Every line of the profit and loss as a percentage of income, or of the balance sheet as a "
    "percentage of total assets — the shape of the business, comparable across years.",
    category="Profitability",
    permission=("GL Entry", "report"),
    params=(
        Param("statement", "Statement", "str", default="profit_loss", choices=("profit_loss", "balance_sheet")),
        Param("from_date", "From (profit and loss)", "date"),
        Param("to_date", "To / as on", "date"),
    ),
)
async def common_size_statements(
    db: AsyncSession,
    company_id: uuid.UUID,
    *,
    statement: str = "profit_loss",
    from_date: date | None = None,
    to_date: date | None = None,
) -> ReportResult:
    to_date = to_date or date.today()
    accounts = await financials.account_map(db, company_id)

    if statement == "balance_sheet":
        balances = await financials.gl_balances(db, company_id, to_date=to_date)
        sections = (("Assets", "Asset", 1), ("Liabilities", "Liability", -1), ("Equity", "Equity", -1))
        base_label, base_section = "total assets", "Assets"
        period = {"as_of": to_date}
    else:
        from_date = from_date or common.indian_fy(to_date).from_date
        if from_date > to_date:
            raise ValidationError("from_date must be on or before to_date")
        balances = await financials.gl_balances(db, company_id, from_date=from_date, to_date=to_date, exclude_closing=True)
        sections = (("Income", "Income", -1), ("Expenses", "Expense", 1))
        base_label, base_section = "income", "Income"
        period = {"from_date": from_date, "to_date": to_date}

    lines: list[tuple[str, str, str | None, Decimal]] = []  # (section, label, group, amount)
    section_totals: dict[str, Decimal] = {}
    for title, root, sign in sections:
        ids = sorted(
            (
                i for i in balances
                if (a := accounts.get(i)) and not a.is_group and financials.balance_class(a, accounts) == root
            ),
            key=lambda i: (accounts[i].path, accounts[i].account_name),
        )
        total = ZERO
        for account_id in ids:
            amount = balances[account_id] * sign
            if amount == ZERO:
                continue
            parent = accounts.get(accounts[account_id].parent_account_id)
            lines.append((title, accounts[account_id].account_name, parent.account_name if parent else None, amount))
            total += amount
        section_totals[title] = total
    base = section_totals.get(base_section, ZERO)

    rows = []
    for title, root, _sign in sections:
        for section, label, group, amount in (ln for ln in lines if ln[0] == title):
            rows.append(
                {"section": section, "group": group, "account_name": label, "amount": money(amount),
                 "percent": _pct(amount, base), "is_total": False}
            )
        rows.append(
            {"section": title, "group": None, "account_name": f"Total {title.lower()}",
             "amount": money(section_totals[title]), "percent": _pct(section_totals[title], base), "is_total": True}
        )
    if statement != "balance_sheet":
        profit = section_totals["Income"] - section_totals["Expenses"]
        rows.append({"section": "Result", "group": None, "account_name": "Net profit (loss)", "amount": money(profit),
                     "percent": _pct(profit, base), "is_total": True})
    else:
        gap = section_totals["Assets"] - section_totals["Liabilities"] - section_totals["Equity"]
        if abs(gap) > Decimal("0.005"):
            rows.append({"section": "Equity", "group": None, "account_name": "Profit not yet closed to equity",
                         "amount": money(gap), "percent": _pct(gap, base), "is_total": False})

    totals = {f"total_{k.lower()}": money(v) for k, v in section_totals.items()}
    if statement != "balance_sheet":
        totals["net_profit"] = money(section_totals["Income"] - section_totals["Expenses"])
        totals["net_margin_pct"] = _pct(section_totals["Income"] - section_totals["Expenses"], base)
    return ReportResult(
        id="common-size-statements",
        title="Common-Size Statements",
        filters={"statement": statement},
        columns=[
            Column(key="section", label="Section"),
            Column(key="group", label="Group"),
            Column(key="account_name", label="Account"),
            Column(key="amount", label="Amount", type="money"),
            Column(key="percent", label=f"% of {base_label}", type="percent"),
        ],
        rows=rows,
        totals=totals,
        total_types={"net_margin_pct": "percent"},
        notes=[
            f"Each line is shown as a percentage of {base_label}: {'income' if statement != 'balance_sheet' else 'the total of all asset accounts'}. "
            "Blank when that base is zero.",
            "Leaf accounts only; capital accounts (such as Shareholders Funds) count as equity even where the chart "
            "files them under Liabilities.",
            (
                "Profit and loss: income accounts less expense accounts for the period; year-end closing vouchers are left out so "
                "a closed year still shows its result."
                if statement != "balance_sheet"
                else "Balance sheet: balances on the 'as on' date. Profit for the year not yet closed to an equity account is "
                "shown on its own line so that assets equal liabilities plus equity."
            ),
        ],
        chart=ChartHint(kind="bar", x="account_name", y=["percent"]),
        **period,
    )
