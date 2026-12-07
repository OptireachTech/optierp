"""E9 Budget vs Actual by month, with a straight-line forecast to the end of the financial year.

Budgets are the submitted ones for the year (annual amount per income or expense account). A budget that has a
Monthly Distribution is spread by its percentages; one without is spread evenly. Actuals come from the ledger.
"""

import calendar
import uuid
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import extract, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError, ValidationError
from app.models.accounts import Account, Budget, BudgetAccount, FiscalYear, GLEntry
from app.models.selling import MonthlyDistribution
from app.schemas.report_envelope import ChartHint, Column, ReportResult
from app.services.reports.common import HUNDRED, ZERO, money
from app.services.reports.registry import Param, register_report

_MONTHS = 12
_EVEN = [Decimal(1) / _MONTHS] * _MONTHS


def _shares(md: MonthlyDistribution | None) -> list[Decimal]:
    """Each month's share of the annual amount (adds to 1). Even when there is no usable distribution."""
    if md is None:
        return _EVEN
    pcts = [Decimal(getattr(md, f"month_{i}")) for i in range(1, _MONTHS + 1)]
    total = sum(pcts, ZERO)
    return _EVEN if total <= ZERO else [p / total for p in pcts]


def _month_index(fy: FiscalYear, year: int, month: int) -> int:
    """0 for the first month of the financial year."""
    return (year - fy.year_start_date.year) * 12 + (month - fy.year_start_date.month)


def _month_start(fy: FiscalYear, index: int) -> date:
    total = fy.year_start_date.year * 12 + fy.year_start_date.month - 1 + index
    return date(total // 12, total % 12 + 1, 1)


def _days_in(month_start: date) -> int:
    return calendar.monthrange(month_start.year, month_start.month)[1]


def _favourable(is_income: bool, budget: Decimal, actual: Decimal) -> Decimal:
    """Positive = good: under budget for expenses, ahead of target for income."""
    return actual - budget if is_income else budget - actual


@register_report(
    id="budget-vs-actual-monthly",
    title="Budget vs Actual by Month",
    description="Submitted budgets against what the ledger shows, month by month through the financial year, "
    "with a straight-line forecast of where each account will finish.",
    category="Profitability",
    permission=("GL Entry", "report"),
    params=(
        Param("as_of", "As on", "date"),
        Param("fiscal_year_id", "Financial year (default: the one containing the date)", "uuid"),
        Param("view", "Show", "str", default="month", choices=("month", "account")),
        Param("budget_type", "Budget type (month view)", "str", default="expense", choices=("expense", "income")),
    ),
)
async def budget_vs_actual_monthly(
    db: AsyncSession,
    company_id: uuid.UUID,
    *,
    as_of: date | None = None,
    fiscal_year_id: uuid.UUID | None = None,
    view: str = "month",
    budget_type: str = "expense",
) -> ReportResult:
    as_of = as_of or date.today()
    if fiscal_year_id is not None:
        fy = await db.get(FiscalYear, fiscal_year_id)
        if fy is None or fy.company_id != company_id:
            raise NotFoundError("Fiscal year not found")
        as_of = min(max(as_of, fy.year_start_date - timedelta(days=1)), fy.year_end_date)
    else:
        fy = (
            await db.execute(
                select(FiscalYear).where(
                    FiscalYear.company_id == company_id,
                    FiscalYear.year_start_date <= as_of,
                    FiscalYear.year_end_date >= as_of,
                )
            )
        ).scalars().first()
        if fy is None:
            raise ValidationError("No financial year covers that date; pass fiscal_year_id")
    wanted_root = "Income" if budget_type == "income" else "Expense"

    # --- budgets: annual amount and monthly shares per account --------------------------------
    pairs = (
        await db.execute(
            select(Budget.monthly_distribution_id, BudgetAccount.account_id, BudgetAccount.budget_amount)
            .join(BudgetAccount, BudgetAccount.budget_id == Budget.id)
            .where(
                Budget.company_id == company_id,
                Budget.fiscal_year_id == fy.id,
                Budget.docstatus == 1,
            )
        )
    ).all()
    distributions = {
        md.id: md
        for md in (
            await db.execute(
                select(MonthlyDistribution).where(
                    MonthlyDistribution.id.in_({p[0] for p in pairs if p[0] is not None})
                )
            )
        ).scalars()
    } if any(p[0] is not None for p in pairs) else {}
    annual: dict[uuid.UUID, Decimal] = defaultdict(Decimal)
    planned: dict[uuid.UUID, list[Decimal]] = defaultdict(lambda: [ZERO] * _MONTHS)
    for md_id, account_id, amount in pairs:
        amount = Decimal(amount)
        annual[account_id] += amount
        for i, share in enumerate(_shares(distributions.get(md_id))):
            planned[account_id][i] += amount * share

    accounts = {
        a.id: a
        for a in (
            await db.execute(select(Account).where(Account.company_id == company_id, Account.id.in_(list(annual))))
        ).scalars()
    } if annual else {}

    # --- actuals by account and month ---------------------------------------------------------
    spent: dict[uuid.UUID, list[Decimal]] = defaultdict(lambda: [ZERO] * _MONTHS)
    if annual and as_of >= fy.year_start_date:
        y, m = extract("year", GLEntry.posting_date), extract("month", GLEntry.posting_date)
        for account_id, yy, mm, debit, credit in (
            await db.execute(
                select(GLEntry.account_id, y, m, func.sum(GLEntry.debit), func.sum(GLEntry.credit))
                .where(
                    GLEntry.company_id == company_id,
                    GLEntry.account_id.in_(list(annual)),
                    GLEntry.posting_date >= fy.year_start_date,
                    GLEntry.posting_date <= as_of,
                )
                .group_by(GLEntry.account_id, y, m)
            )
        ).all():
            i = _month_index(fy, int(yy), int(mm))
            if 0 <= i < _MONTHS:
                is_income = accounts[account_id].root_type == "Income"
                spent[account_id][i] += (Decimal(credit) - Decimal(debit)) if is_income else (Decimal(debit) - Decimal(credit))

    # --- time elapsed ---------------------------------------------------------------------------
    fy_days = (fy.year_end_date - fy.year_start_date).days + 1
    elapsed = max((as_of - fy.year_start_date).days + 1, 0)
    elapsed_fraction = [ZERO] * _MONTHS  # how much of each month has passed by as_of
    for i in range(_MONTHS):
        start = _month_start(fy, i)
        days = _days_in(start)
        if as_of >= start.replace(day=days):
            elapsed_fraction[i] = Decimal(1)
        elif as_of >= start:
            elapsed_fraction[i] = Decimal((as_of - start).days + 1) / days

    def budget_to_date(account_id: uuid.UUID) -> Decimal:
        return sum((planned[account_id][i] * elapsed_fraction[i] for i in range(_MONTHS)), ZERO)

    def projected(actual: Decimal) -> Decimal | None:
        return None if elapsed == 0 else actual * fy_days / elapsed

    notes = [
        "Budget: the submitted budgets for the year. A budget with a Monthly Distribution is spread by its "
        "percentages; one without is spread evenly over the 12 months. Budgets set against a cost centre are "
        "compared with the account's total in the ledger, as in the Budget Variance report.",
        "Actual = ledger postings to the account from the start of the year to the 'as on' date "
        "(expenses: debits − credits; income: credits − debits).",
        "Variance is favourable (positive) when expenses are under budget or income is ahead of target.",
        "Forecast = actual so far × days in the year ÷ days elapsed: a straight line that ignores seasonality "
        "and any bills not yet booked, so treat it as a pace check, not a prediction.",
    ]
    if not annual:
        notes.insert(0, "No submitted budget exists for this financial year.")

    if view == "account":
        rows = []
        for account_id in sorted(annual, key=lambda a: accounts[a].account_name):
            account = accounts[account_id]
            is_income = account.root_type == "Income"
            actual = sum(spent[account_id], ZERO)
            planned_td = budget_to_date(account_id)
            forecast = projected(actual)
            if forecast is None:
                status = "Year not started"
            elif is_income:
                status = "Projected shortfall" if forecast < annual[account_id] else "On track"
            else:
                status = "Projected overspend" if forecast > annual[account_id] else "On track"
            variance = _favourable(is_income, planned_td, actual)
            rows.append(
                {
                    "account_id": str(account_id),
                    "account_name": account.account_name,
                    "type": account.root_type,
                    "annual_budget": money(annual[account_id]),
                    "budget_to_date": money(planned_td),
                    "actual_to_date": money(actual),
                    "variance": money(variance),
                    "variance_pct": None if planned_td == ZERO else money(variance / planned_td * HUNDRED),
                    "forecast_year_end": None if forecast is None else money(forecast),
                    "forecast_variance": None if forecast is None else money(
                        _favourable(is_income, annual[account_id], forecast)),
                    "status": status,
                }
            )
        columns = [
            Column(key="account_name", label="Account"),
            Column(key="type", label="Type"),
            Column(key="annual_budget", label="Annual budget", type="money"),
            Column(key="budget_to_date", label="Budget to date", type="money"),
            Column(key="actual_to_date", label="Actual to date", type="money"),
            Column(key="variance", label="Variance", type="money"),
            Column(key="variance_pct", label="Variance %", type="percent"),
            Column(key="forecast_year_end", label="Forecast for year", type="money"),
            Column(key="forecast_variance", label="Forecast variance", type="money"),
            Column(key="status", label="Status"),
        ]
        totals = {
            "accounts": len(rows),
            "projected_overspend": sum(1 for r in rows if r["status"] == "Projected overspend"),
            "projected_shortfall": sum(1 for r in rows if r["status"] == "Projected shortfall"),
        }
        total_types = {k: "int" for k in totals}
        chart = ChartHint(kind="bar", x="account_name", y=["budget_to_date", "actual_to_date"])
    else:
        ids = [a for a in annual if accounts[a].root_type == wanted_root]
        is_income = wanted_root == "Income"
        rows, cum_budget, cum_actual, cum_projected = [], ZERO, ZERO, ZERO
        total_budget = sum((annual[a] for a in ids), ZERO)
        actual_total = sum((sum(spent[a], ZERO) for a in ids), ZERO)
        rate = None if elapsed == 0 else actual_total / elapsed  # per day, for the months still to come
        for i in range(_MONTHS):
            start = _month_start(fy, i)
            budget = sum((planned[a][i] for a in ids), ZERO)
            actual = sum((spent[a][i] for a in ids), ZERO)
            fraction = elapsed_fraction[i]
            if fraction == 1:
                outlook, state = actual, "Actual"
            elif rate is None:
                outlook, state = None, "Not started"
            else:
                days_left = _days_in(start) * (1 - fraction)
                outlook = actual + rate * days_left
                state = "Part month + forecast" if fraction > 0 else "Forecast"
            cum_budget += budget
            cum_actual += actual
            if outlook is not None:
                cum_projected += outlook
            rows.append(
                {
                    "month": start,
                    "budget": money(budget),
                    "actual": money(actual) if fraction > 0 else None,
                    "variance": money(_favourable(is_income, budget * fraction, actual)) if fraction > 0 else None,
                    "forecast": None if outlook is None else money(outlook),
                    "cumulative_budget": money(cum_budget),
                    "cumulative_actual": money(cum_actual) if fraction > 0 else None,
                    "cumulative_forecast": None if outlook is None else money(cum_projected),
                    "basis": state,
                }
            )
        forecast_total = None if rate is None else cum_projected
        columns = [
            Column(key="month", label="Month", type="date"),
            Column(key="budget", label="Budget", type="money"),
            Column(key="actual", label="Actual", type="money"),
            Column(key="variance", label="Variance", type="money"),
            Column(key="forecast", label="Actual / forecast", type="money"),
            Column(key="cumulative_budget", label="Cumulative budget", type="money"),
            Column(key="cumulative_actual", label="Cumulative actual", type="money"),
            Column(key="cumulative_forecast", label="Cumulative forecast", type="money"),
            Column(key="basis", label="Basis"),
        ]
        planned_td = sum((budget_to_date(a) for a in ids), ZERO)
        totals = {
            "annual_budget": money(total_budget),
            "budget_to_date": money(planned_td),
            "actual_to_date": money(actual_total),
            "variance_to_date": money(_favourable(is_income, planned_td, actual_total)),
            "forecast_year_end": None if forecast_total is None else money(forecast_total),
            "forecast_variance": None if forecast_total is None else money(
                _favourable(is_income, total_budget, forecast_total)),
        }
        total_types = {}
        notes.append(f"This view shows {wanted_root.lower()} budgets only; switch 'Budget type' to see the other, "
                     "or use the account view for both.")
        chart = ChartHint(kind="line", x="month", y=["cumulative_budget", "cumulative_actual", "cumulative_forecast"])

    return ReportResult(
        id="budget-vs-actual-monthly",
        title="Budget vs Actual by Month",
        from_date=fy.year_start_date,
        to_date=fy.year_end_date,
        as_of=as_of,
        filters={"fiscal_year": fy.year, "view": view, "budget_type": budget_type},
        columns=columns,
        rows=rows,
        totals=totals,
        total_types=total_types,
        notes=notes,
        chart=chart,
    )
