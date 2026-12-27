"""Which step of a reminder's schedule today is (docs/REMINDERS_AND_NOTIFICATIONS_PLAN.md §2, §8.4).

A stage is the key the delivery log uses so one step never goes twice to one person: ``before_7``,
``due`` (on the day), ``after_1``, ``after_8``. The rule is "the latest stage whose date has come",
so a missed run (server down) catches up with one stage, never two on the same day, and never sends
a "before" stage once the due date has passed.
"""

from __future__ import annotations

from datetime import date


def stage_for(
    due_on: date | None,
    today: date,
    *,
    before_days: list[int] | tuple[int, ...],
    after_days: list[int] | tuple[int, ...],
    repeat_every: int,
    max_sends: int = 8,
) -> str | None:
    """The stage due today for a record due on ``due_on``, or None when nothing is due.

    ``before_days`` holds days before the due date (0 = on the day). ``after_days`` holds the
    first reminder after the due date (the smallest counts); then every ``repeat_every`` days, at most
    ``max_sends`` after-due stages in all.
    """
    if due_on is None:
        return None
    delta = (due_on - today).days
    if delta > 0:
        reached = [d for d in before_days if d > 0 and d >= delta]
        return f"before_{min(reached)}" if reached else None
    if delta == 0:
        return "due" if 0 in before_days else None
    over = -delta
    if not after_days:
        return None
    first = min(after_days)
    if over < first:
        return None
    if repeat_every and repeat_every > 0 and max_sends > 1:
        k = min((over - first) // repeat_every, max_sends - 1)
        return f"after_{first + k * repeat_every}"
    return f"after_{first}"


def due_label(due_on: date | None, today: date) -> str | None:
    """The chip text: "Due in 3 days", "Due today", "7 days overdue"."""
    if due_on is None:
        return None
    delta = (due_on - today).days
    if delta > 1:
        return f"Due in {delta} days"
    if delta == 1:
        return "Due tomorrow"
    if delta == 0:
        return "Due today"
    return "1 day overdue" if delta == -1 else f"{-delta} days overdue"


def when_words(due_on: date, today: date) -> str:
    """"in 3 days", "tomorrow", "today", "7 days ago" for message text."""
    delta = (due_on - today).days
    if delta > 1:
        return f"in {delta} days"
    if delta == 1:
        return "tomorrow"
    if delta == 0:
        return "today"
    return "yesterday" if delta == -1 else f"{-delta} days ago"


def rupees(amount) -> str:
    """₹48,500 / ₹1,20,000.50 in the Indian grouping, without paise when whole."""
    from decimal import ROUND_HALF_UP, Decimal

    value = Decimal(str(amount or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    negative = value < 0
    value = abs(value)
    whole, _, paise = f"{value:.2f}".partition(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join(groups + [tail])
    text = f"₹{whole}" + ("" if paise == "00" else f".{paise}")
    return f"-{text}" if negative else text
