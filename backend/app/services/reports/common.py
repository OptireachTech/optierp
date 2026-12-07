"""Shared building blocks for analytics reports: periods, safe maths and named formulas.

Every ratio is defined here once, with the text that goes into a report's ``notes`` so the
assistant can cite it and a user can check it. All maths is Decimal; division goes through
``safe_div`` so an empty denominator gives ``None`` ("no data"), never 0 or an exception.
"""

import calendar
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Iterable, Sequence

ZERO = Decimal("0")
HUNDRED = Decimal("100")
_CENT = Decimal("0.01")


def money(value: Decimal | int | float | str) -> Decimal:
    """Round to 2 places (half up) for display columns; sums are kept unrounded until then."""
    rounded = Decimal(value).quantize(_CENT, rounding=ROUND_HALF_UP)
    # A rounded or multiplied-by-minus-one zero is "-0.00", which the screen would print as "-₹0.00".
    return rounded if rounded != ZERO else Decimal("0.00")


def safe_div(numerator: Decimal, denominator: Decimal) -> Decimal | None:
    if denominator == ZERO:
        return None
    return numerator / denominator


def pct(part: Decimal, whole: Decimal) -> Decimal | None:
    """``part`` as a percentage of ``whole`` (None when ``whole`` is zero)."""
    ratio = safe_div(part, whole)
    return None if ratio is None else ratio * HUNDRED


def pct_change(current: Decimal, previous: Decimal) -> Decimal | None:
    """Growth from ``previous`` to ``current`` as a percentage.

    None when there is no base to compare with. A move away from a negative base is
    measured against its absolute value, so a loss shrinking reads as positive."""
    if previous == ZERO:
        return None
    return (current - previous) / abs(previous) * HUNDRED


def moving_average(values: Sequence[Decimal], window: int) -> list[Decimal | None]:
    """Trailing average; None until ``window`` values are available."""
    if window < 1:
        raise ValueError("window must be at least 1")
    out: list[Decimal | None] = []
    for i in range(len(values)):
        if i + 1 < window:
            out.append(None)
        else:
            chunk = values[i + 1 - window : i + 1]
            out.append(sum(chunk, ZERO) / window)
    return out


# --- periods ----------------------------------------------------------------------------


@dataclass(frozen=True)
class Period:
    from_date: date
    to_date: date

    @property
    def days(self) -> int:
        return (self.to_date - self.from_date).days + 1


def month_of(d: date) -> Period:
    return Period(d.replace(day=1), d.replace(day=calendar.monthrange(d.year, d.month)[1]))


def previous_month(d: date) -> Period:
    return month_of(d.replace(day=1) - timedelta(days=1))


def indian_fy(d: date) -> Period:
    """The April–March financial year containing ``d``."""
    start_year = d.year if d.month >= 4 else d.year - 1
    return Period(date(start_year, 4, 1), date(start_year + 1, 3, 31))


def _shift_year(d: date, years: int) -> date:
    try:
        return d.replace(year=d.year + years)
    except ValueError:  # 29 Feb into a non-leap year
        return d.replace(year=d.year + years, day=28)


def same_period_last_year(p: Period) -> Period:
    return Period(_shift_year(p.from_date, -1), _shift_year(p.to_date, -1))


def previous_period(p: Period) -> Period:
    """The period of the same length that ends the day before ``p`` starts."""
    end = p.from_date - timedelta(days=1)
    return Period(end - timedelta(days=p.days - 1), end)


@dataclass(frozen=True)
class Comparison:
    """A period set against the one before it and against the same dates a year earlier."""

    current: Period
    previous: Period
    last_year: Period


def comparison(p: Period) -> Comparison:
    return Comparison(current=p, previous=previous_period(p), last_year=same_period_last_year(p))


PeriodBasis = ("month", "quarter", "year")


def containing_period(basis: str, d: date) -> Period:
    """The whole calendar month, Indian-FY quarter (Apr–Jun …) or Indian FY that contains ``d``."""
    if basis == "month":
        return month_of(d)
    if basis == "quarter":
        first_month = (d.month - 1) // 3 * 3 + 1  # Indian FY quarters are the calendar quarters
        return Period(date(d.year, first_month, 1), month_of(date(d.year, first_month + 2, 1)).to_date)
    if basis == "year":
        return indian_fy(d)
    raise ValueError(f"basis must be one of {PeriodBasis}")


def trailing_periods(to_date: date, basis: str, count: int) -> list[Period]:
    """``count`` consecutive periods, oldest first. The newest runs from the start of its period
    to ``to_date``; earlier ones are complete, so a part-period is shorter than the rest."""
    if count < 1:
        raise ValueError("count must be at least 1")
    newest = containing_period(basis, to_date)
    out = [Period(newest.from_date, to_date)]
    for _ in range(count - 1):
        out.append(containing_period(basis, out[-1].from_date - timedelta(days=1)))
    return out[::-1]


def month_starts(p: Period) -> list[date]:
    """First day of every month the period touches, in order."""
    out, cur = [], p.from_date.replace(day=1)
    while cur <= p.to_date:
        out.append(cur)
        cur = (cur.replace(day=28) + timedelta(days=4)).replace(day=1)
    return out


# --- named formulas ---------------------------------------------------------------------


@dataclass(frozen=True)
class Formula:
    name: str
    text: str


DSO = Formula("DSO", "DSO = receivables ÷ credit sales × days in period")
DIO = Formula("DIO", "DIO = average inventory ÷ cost of goods sold × days in period")
DPO = Formula("DPO", "DPO = payables ÷ credit purchases × days in period")
CCC = Formula("CCC", "Cash conversion cycle = DSO + DIO − DPO")
INVENTORY_TURNOVER = Formula(
    "Inventory turnover", "Inventory turnover = cost of goods sold ÷ average inventory"
)
HHI = Formula(
    "HHI", "HHI = sum of squared revenue shares (in %) of each customer; 10,000 = one customer"
)


CURRENT_RATIO = Formula("Current ratio", "Current ratio = current assets ÷ current liabilities")
QUICK_RATIO = Formula("Quick ratio", "Quick ratio = (current assets − stock) ÷ current liabilities")
CASH_RATIO = Formula("Cash ratio", "Cash ratio = (cash + bank) ÷ current liabilities")
GROSS_MARGIN = Formula("Gross margin", "Gross margin % = (income − cost of goods sold) ÷ income × 100")
NET_MARGIN = Formula("Net margin", "Net margin % = net profit ÷ income × 100")
ROE = Formula("Return on equity", "Return on equity % = net profit ÷ net worth × 100 (net worth = assets − liabilities)")
ROA = Formula("Return on assets", "Return on assets % = net profit ÷ total assets × 100")
LIABILITIES_TO_EQUITY = Formula(
    "Liabilities to equity", "Liabilities to equity = total liabilities ÷ net worth (net worth = assets − liabilities)"
)
ASSET_TURNOVER = Formula("Asset turnover", "Asset turnover = income ÷ total assets")


def days_ratio(balance: Decimal, flow: Decimal, days: int) -> Decimal | None:
    """The shared shape of DSO / DIO / DPO: ``balance ÷ flow × days``."""
    ratio = safe_div(balance, flow)
    return None if ratio is None else ratio * days


def turnover(cogs: Decimal, average_inventory: Decimal) -> Decimal | None:
    return safe_div(cogs, average_inventory)


def hhi(amounts: Iterable[Decimal]) -> Decimal | None:
    """Herfindahl–Hirschman index on a set of amounts (0–10,000)."""
    values = [a for a in amounts if a > ZERO]
    total = sum(values, ZERO)
    if total == ZERO:
        return None
    return sum(((a / total * HUNDRED) ** 2 for a in values), ZERO)


def abc_class(share_before: Decimal) -> str:
    """ABC class from the cumulative share (in %) held by everything ranked above: A while that is under 80%, B under
    95%, C after. The row that crosses a line therefore still belongs to the higher class."""
    return "A" if share_before < 80 else "B" if share_before < 95 else "C"
