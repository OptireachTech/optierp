"""Recurring commitments as dated payments: when does each one fall due inside a window?"""

import calendar
import uuid
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.accounts import RecurringCommitment

_MONTHS_PER_STEP = {"Monthly": 1, "Quarterly": 3, "Half-yearly": 6, "Yearly": 12}


def _add_months(start: date, months: int) -> date:
    """``start`` moved forward by whole months, keeping its day of the month (clamped to a shorter month)."""
    index = start.year * 12 + start.month - 1 + months
    year, month = index // 12, index % 12 + 1
    return date(year, month, min(start.day, calendar.monthrange(year, month)[1]))


def occurrences(
    start: date, end: date | None, frequency: str, window_from: date, window_to: date
) -> list[date]:
    """Due dates of one commitment that fall within ``window_from`` to ``window_to`` (both included).

    The first due date is ``start``; weekly ones follow every 7 days, the others every 1, 3, 6 or 12 months on the
    same day of the month. Nothing falls after ``end`` when one is set."""
    last = window_to if end is None else min(window_to, end)
    out: list[date] = []
    if frequency == "Weekly":
        due = start
        if due < window_from:
            due += timedelta(days=-(-(window_from - start).days // 7) * 7)  # skip whole weeks, rounding up
        while due <= last:
            out.append(due)
            due += timedelta(days=7)
        return out
    if frequency not in _MONTHS_PER_STEP:
        raise ValueError(f"Unknown frequency {frequency!r}")
    step, k = _MONTHS_PER_STEP[frequency], 0
    while (due := _add_months(start, k * step)) <= last:
        if due >= window_from:
            out.append(due)
        k += 1
    return out


@dataclass(frozen=True)
class Commitment:
    id: uuid.UUID
    title: str
    kind: str
    amount: Decimal
    frequency: str
    due_dates: tuple[date, ...]


async def due_commitments(
    db: AsyncSession, company_id: uuid.UUID, window_from: date, window_to: date
) -> list[Commitment]:
    """Every enabled commitment with at least one due date in the window, with those dates."""
    rows = (
        await db.execute(
            select(RecurringCommitment)
            .where(
                RecurringCommitment.company_id == company_id,
                RecurringCommitment.disabled.is_(False),
                RecurringCommitment.start_date <= window_to,
            )
            .order_by(RecurringCommitment.title)
        )
    ).scalars()
    out = []
    for c in rows:
        dates = occurrences(c.start_date, c.end_date, c.frequency, window_from, window_to)
        if dates:
            out.append(Commitment(c.id, c.title, c.kind, Decimal(c.amount), c.frequency, tuple(dates)))
    return out
