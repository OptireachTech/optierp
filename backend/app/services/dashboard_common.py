"""What every Home card is computed from, and small helpers the card modules share.

Kept apart from ``dashboard.py`` so the card modules (``dashboard_ops``, ``dashboard_compliance``,
``dashboard_series``) can import it without importing the catalogue that imports them.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import CurrentUser
from app.services.reports import common
from app.services.reports.export import indian_grouping

Perms = dict[str, set[str]]
# (value, previous value, detail). A card may also put "_series" (a DashboardSeries-shaped dict),
# "_tone" and "_summary" in detail; the builder lifts them out before answering.
CardResult = tuple[Decimal | None, Decimal | None, dict[str, Any]]

DUE_SOON_DAYS = 7
MONTH_ABBR = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


@dataclass(frozen=True)
class Ctx:
    db: AsyncSession
    company_id: uuid.UUID
    user: CurrentUser
    today: date
    cur: common.Period
    prev: common.Period
    compare: bool
    owner: bool = False
    perms: Perms = field(default_factory=dict)
    period_name: str = "month"
    persona: str = ""  # the persona whose Home is being built (dashboard_personas)

    def can(self, doctype: str, action: str = "read") -> bool:
        """Whether the caller holds ``action`` on ``doctype`` here (an owner holds everything).
        Cards use it to leave out a detail the caller may not read, not to decide the card."""
        return self.owner or action in self.perms.get(doctype, ())


# --- text ------------------------------------------------------------------------------------


def inr(value: Decimal | float | int | None) -> str:
    """₹12,34,567 (whole rupees, Indian grouping) for a summary line."""
    if value is None:
        return "₹0"
    return f"₹{indian_grouping(Decimal(value).quantize(Decimal('1')), places=0)}"


def qty(value: Decimal | float | int | None) -> str:
    """A quantity without trailing zeros: 12, 12.5, 1,200."""
    d = Decimal(value or 0)
    if d == d.to_integral_value():
        return indian_grouping(d, places=0)
    return indian_grouping(d, places=2).rstrip("0").rstrip(".")


def plural(n: int | Decimal, one: str, many: str | None = None) -> str:
    n = int(n)
    if many is None:
        many = one[:-1] + "ies" if one.endswith("y") and one[-2:-1] not in "aeiou" else one + "s"
    return f"{n} {one if n == 1 else many}"


def join(parts: list[str], empty: str) -> str:
    parts = [p for p in parts if p]
    return " · ".join(parts) if parts else empty


def deadline_tone(overdue: int, soon: int) -> str:
    """Red when something is late, amber when something falls due within the week, else green."""
    return "critical" if overdue else "warning" if soon else "good"


def due_status(days_left: int) -> str:
    return "Overdue" if days_left < 0 else "Due within 7 days" if days_left <= DUE_SOON_DAYS else "Upcoming"


# --- months ----------------------------------------------------------------------------------


def month_key(d: date) -> str:
    return f"{d.year:04d}-{d.month:02d}"


def month_label(year: int, month: int) -> str:
    return f"{MONTH_ABBR[month - 1]} {year % 100:02d}"


def months_back(today: date, count: int = 12) -> list[tuple[int, int]]:
    """``count`` (year, month) pairs ending with the month of ``today``, oldest first."""
    index = today.year * 12 + today.month - 1
    return [((i // 12), (i % 12) + 1) for i in range(index - count + 1, index + 1)]


def months_ahead(today: date, count: int = 12) -> list[tuple[int, int]]:
    """``count`` (year, month) pairs starting with the month of ``today``."""
    index = today.year * 12 + today.month - 1
    return [((i // 12), (i % 12) + 1) for i in range(index, index + count)]


def series(basis: str, fmt: str, months: list[tuple[int, int]], values: dict[tuple[int, int], Any]) -> dict:
    """A DashboardSeries-shaped dict; months with nothing read zero."""
    return {
        "basis": basis,
        "format": fmt,
        "points": [
            {"month": f"{y:04d}-{m:02d}", "label": month_label(y, m), "value": Decimal(values.get((y, m), 0) or 0)}
            for (y, m) in months
        ],
    }
