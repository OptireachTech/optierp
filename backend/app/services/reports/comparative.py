"""E2 Comparative Statements: profit & loss or balance sheet over several consecutive periods."""

import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ValidationError
from app.schemas.report_envelope import Column, DrillLink, ReportResult
from app.services.reports import common, financials
from app.services.reports.common import ZERO, money
from app.services.reports.registry import Param, register_report

_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def _label(basis: str, p: common.Period) -> str:
    if basis == "month":
        return f"{_MONTHS[p.from_date.month - 1]} {p.from_date.year}"
    if basis == "quarter":
        start, end = p.from_date, common.containing_period("quarter", p.from_date).to_date
        return f"{_MONTHS[start.month - 1]}–{_MONTHS[end.month - 1]} {end.year}"
    fy = common.indian_fy(p.from_date)
    return f"FY {fy.from_date.year}-{str(fy.to_date.year)[2:]}"


def _change(values: list[Decimal]) -> tuple[Decimal | None, Decimal | None]:
    if len(values) < 2:
        return None, None
    last, before = values[-1], values[-2]
    pct = common.pct_change(last, before)
    return money(last - before), None if pct is None else money(pct)


@register_report(
    id="comparative-statements",
    title="Comparative Statements",
    description="Profit & loss or balance sheet side by side for consecutive months, quarters or "
    "financial years, with the change between the last two.",
    category="Profitability",
    permission=("GL Entry", "report"),
    params=(
        Param("statement", "Statement", "str", default="profit_loss", choices=("profit_loss", "balance_sheet")),
        Param("basis", "Period", "str", default="quarter", choices=common.PeriodBasis),
        Param("periods", "How many periods", "int", default=4),
        Param("to_date", "Up to", "date"),
    ),
)
async def comparative_statements(
    db: AsyncSession,
    company_id: uuid.UUID,
    *,
    statement: str = "profit_loss",
    basis: str = "quarter",
    periods: int = 4,
    to_date: date | None = None,
) -> ReportResult:
    if not 2 <= periods <= 12:
        raise ValidationError("periods must be between 2 and 12")
    to_date = to_date or date.today()
    spans = common.trailing_periods(to_date, basis, periods)
    labels = [_label(basis, p) for p in spans]
    accounts = await financials.account_map(db, company_id)

    if statement == "balance_sheet":
        per_period = [await financials.gl_balances(db, company_id, to_date=p.to_date) for p in spans]
        sections = (("Assets", "Asset", 1), ("Liabilities", "Liability", -1), ("Equity", "Equity", -1))
    else:
        per_period = [
            await financials.gl_balances(
                db, company_id, from_date=p.from_date, to_date=p.to_date, exclude_closing=True
            )
            for p in spans
        ]
        sections = (("Income", "Income", -1), ("Expenses", "Expense", 1))

    keys = [f"c{i}" for i in range(len(spans))]
    rows: list[dict] = []
    totals_by_section: dict[str, list[Decimal]] = {}
    for title, root, sign in sections:
        ids = sorted(
            {
                i for balances in per_period for i in balances
                if (a := accounts.get(i)) and not a.is_group and financials.balance_class(a, accounts) == root
            },
            key=lambda i: (accounts[i].path, accounts[i].account_name),
        )
        section_total = [ZERO] * len(spans)
        for account_id in ids:
            values = [balances.get(account_id, ZERO) * sign for balances in per_period]
            if all(v == ZERO for v in values):
                continue
            section_total = [t + v for t, v in zip(section_total, values)]
            parent = accounts.get(accounts[account_id].parent_account_id)
            change, change_pct = _change(values)
            rows.append(
                {
                    "section": title,
                    "account_id": str(account_id),
                    "account_name": accounts[account_id].account_name,
                    "group": parent.account_name if parent else None,
                    **{k: money(v) for k, v in zip(keys, values)},
                    "change": change,
                    "change_pct": change_pct,
                }
            )
        totals_by_section[title] = section_total

    def total_row(section: str, name: str, values: list[Decimal]) -> dict:
        change, change_pct = _change(values)
        return {
            "section": section, "account_id": None, "account_name": name, "group": None,
            **{k: money(v) for k, v in zip(keys, values)}, "change": change, "change_pct": change_pct,
        }

    summary: dict[str, list[Decimal]] = {}
    if statement == "balance_sheet":
        assets, liabilities, equity = (totals_by_section[s] for s in ("Assets", "Liabilities", "Equity"))
        # Profit not yet transferred to equity by a year-end closing keeps the sheet balanced.
        unclosed = [a - li - e for a, li, e in zip(assets, liabilities, equity)]
        if any(v != ZERO for v in unclosed):
            rows.append(total_row("Equity", "Profit / loss not yet closed to equity", unclosed))
        net_worth = [a - li for a, li in zip(assets, liabilities)]
        rows.append(total_row("Totals", "Total assets", assets))
        rows.append(total_row("Totals", "Total liabilities", liabilities))
        rows.append(total_row("Totals", "Net worth (assets − liabilities)", net_worth))
        summary = {"total_assets": assets, "total_liabilities": liabilities, "net_worth": net_worth}
    else:
        income, expenses = totals_by_section["Income"], totals_by_section["Expenses"]
        profit = [i - e for i, e in zip(income, expenses)]
        rows.append(total_row("Result", "Total income", income))
        rows.append(total_row("Result", "Total expenses", expenses))
        rows.append(total_row("Result", "Net profit", profit))
        summary = {"total_income": income, "total_expenses": expenses, "net_profit": profit}

    totals: dict = {}
    for name, values in summary.items():
        totals[name] = money(values[-1])
        totals[f"{name}_previous"] = money(values[-2])
    lead = next(iter(summary))
    lead_pct = common.pct_change(summary[lead][-1], summary[lead][-2])
    totals[f"{lead}_change_pct"] = None if lead_pct is None else money(lead_pct)

    notes = [
        "Each column is a separate run of the same ledger query for that period; a column equals the "
        "single-period statement for the same dates.",
    ]
    if statement == "balance_sheet":
        notes.append("Each column is the balance on the last day of its period (the newest on the 'Up to' date).")
        notes.append(
            "Capital accounts (such as Shareholders Funds) are shown under Equity even where the chart of accounts "
            "files them under Liabilities."
        )
    else:
        notes.append(
            "Income and expense accounts only (leaf accounts); year-end closing vouchers are left out so a "
            "closed year still shows its result."
        )
    notes.append(
        f"The newest column runs from {spans[-1].from_date:%d-%m-%Y} to {spans[-1].to_date:%d-%m-%Y}; earlier "
        "columns are whole periods, so a part-period is not like for like."
    )
    notes.append("Change = newest column − the one before; Change % = change ÷ |earlier column| × 100.")

    return ReportResult(
        id="comparative-statements",
        title=f"Comparative {'Balance Sheet' if statement == 'balance_sheet' else 'Profit & Loss'}",
        from_date=spans[0].from_date,
        to_date=spans[-1].to_date,
        filters={"statement": statement, "basis": basis, "periods": periods},
        columns=[
            Column(key="section", label="Section"),
            Column(key="account_name", label="Account"),
            Column(key="group", label="Group"),
            *[Column(key=k, label=label, type="money") for k, label in zip(keys, labels)],
            Column(key="change", label="Change", type="money"),
            Column(key="change_pct", label="Change %", type="percent"),
        ],
        rows=rows,
        totals=totals,
        total_types={k: "percent" for k in totals if k.endswith("_change_pct")},
        notes=notes,
        drill=[DrillLink(label="General Ledger", report_id="general-ledger", id_key="account_id")],
    )
