"""Shared helpers for the Secretarial module: entity lookup and financial-year maths.

The FY helpers are the fiddly part. An Indian FY label like ``2025-26`` means
1 Apr 2025 → 31 Mar 2026 for the default 31-March year end, but the module supports
other year ends (a foreign-held subsidiary may align with its parent under s.2(41)),
so nothing here hardcodes March.
"""

from __future__ import annotations

import calendar
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError, ValidationError
from app.core.security import current_user_var
from app.models.secretarial import SecretarialEntity, UserEntityAccess


# --- Indian time ------------------------------------------------------------------
#
# A meeting's time is stored as an instant (UTC). Its notice, minutes and attendance sheet
# must state the Indian wall-clock time, and its SS-1/SS-2 dates run on the Indian date:
# formatting the stored value directly printed 11:00 a.m. as "5:30 AM". India has one time
# zone and no daylight saving, so a fixed offset is exact.
IST = timezone(timedelta(hours=5, minutes=30), "IST")


def india_time(at: datetime) -> datetime:
    """The instant as Indian wall-clock time. A naive value is taken as already Indian."""
    return at.astimezone(IST) if at.tzinfo is not None else at


# --- Entity-level access (plan §8.1) --------------------------------------------
#
# Roles are company-scoped, so an engagement over one subsidiary would otherwise
# expose the client's whole group. `user_entity_access` narrows that, and these two
# helpers are the only places the narrowing is applied:
#
#   get_entity()     — the single-record path. 37 call sites across the module all
#                      funnel through it, so enforcement here cannot be forgotten by
#                      a new caller.
#   scope_entities() — the list path, which get_entity cannot cover because a list
#                      with no entity filter never names one. One line per list
#                      query, deliberately explicit so it is greppable in review.
#
# Both read the acting user from a contextvar set by `get_tenant_db`, rather than
# taking it as an argument, because a signature change across 37 call sites is a
# change where the one that gets missed is silently the one that matters.


async def accessible_entity_ids(
    db: AsyncSession, company_id: uuid.UUID
) -> frozenset[uuid.UUID] | None:
    """The entities the current user may see in this tenant, or ``None`` for "all".

    ``None`` rather than "every id" on purpose: the common case is an unrestricted
    in-house user, and returning a set there would mean materialising every entity
    id on every request to express "no restriction at all".
    """
    user = current_user_var.get()
    if user is None:
        # No request context: a background job, a seed script, or a service called
        # directly from a test. Those run as the system and are not narrowed.
        return None
    rows = (
        await db.execute(
            select(UserEntityAccess.entity_id).where(
                UserEntityAccess.user_id == user.id,
                UserEntityAccess.company_id == company_id,
            )
        )
    ).scalars().all()
    return frozenset(rows) if rows else None


async def scope_entities(db: AsyncSession, stmt: Any, column: Any, company_id: uuid.UUID) -> Any:
    """Narrow a list query to the caller's permitted entities. No-op when unrestricted."""
    allowed = await accessible_entity_ids(db, company_id)
    if allowed is None:
        return stmt
    return stmt.where(column.in_(allowed))


async def enforce_entity_access(
    db: AsyncSession, entity_id: uuid.UUID | None, company_id: uuid.UUID, what: str = "Record"
) -> None:
    """The record-level half of plan §8.1: refuse a row that belongs to an entity the
    caller was not granted.

    ``get_entity`` covers a request that names an *entity*, and ``scope_entities``
    covers a *list*. Neither covers a request that names a **row by its own id** —
    ``GET /meetings/{id}``, ``/documents/{id}``, ``/filings/{id}`` — which fetches the
    row directly and would otherwise check only the tenant. A delegated user confined
    to one subsidiary could then read a sibling's minutes by id. UUIDs are hard to
    guess, but "hard to guess" is not an access control, and ids leak through logs,
    emails and shared links.

    Reads as *not found*, matching ``get_entity``: to a firm engaged for one
    subsidiary, the existence of the others is itself undisclosed. A row with no
    entity (practice-level work) names no client's records and is always visible.
    """
    if entity_id is None:
        return
    allowed = await accessible_entity_ids(db, company_id)
    if allowed is not None and entity_id not in allowed:
        raise NotFoundError(f"{what} not found")


async def get_entity(
    db: AsyncSession, entity_id: uuid.UUID, company_id: uuid.UUID
) -> SecretarialEntity:
    """Fetch an entity, enforcing tenant ownership explicitly as well as via RLS,
    and then entity-level access on top (plan §8.1).

    An entity the caller is not granted reads as **not found** rather than
    forbidden: to a delegated firm engaged for one subsidiary, the existence of the
    others is itself information the client did not share.
    """
    entity = await db.get(SecretarialEntity, entity_id)
    if entity is None or entity.company_id != company_id:
        raise NotFoundError("Secretarial entity not found")
    allowed = await accessible_entity_ids(db, company_id)
    if allowed is not None and entity_id not in allowed:
        raise NotFoundError("Secretarial entity not found")
    return entity


async def list_entity_ids(db: AsyncSession, company_id: uuid.UUID) -> list[uuid.UUID]:
    stmt = select(SecretarialEntity.id).where(
        SecretarialEntity.company_id == company_id,
        SecretarialEntity.status == "active",
    )
    stmt = await scope_entities(db, stmt, SecretarialEntity.id, company_id)
    return list((await db.execute(stmt)).scalars().all())


# --- Financial year -------------------------------------------------------------


def add_months(anchor: date, months: int) -> date:
    """Shift by whole months, clamping the day to the target month's length.

    31 Jan + 1 month is 28/29 Feb, not an error — the statutory phrasing is always
    "within N months", which is read this way.
    """
    total = anchor.month - 1 + months
    year = anchor.year + total // 12
    month = total % 12 + 1
    day = min(anchor.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def parse_fy(fy: str) -> int:
    """``"2025-26"`` → 2025 (the year the financial year starts in)."""
    try:
        start_year = int(fy.split("-")[0])
    except (ValueError, IndexError) as exc:
        raise ValidationError(f"Financial year must look like '2025-26', got {fy!r}", field="fy") from exc
    if not 1900 <= start_year <= 2200:
        raise ValidationError(f"Implausible financial year {fy!r}", field="fy")
    return start_year


def fy_label(start_year: int) -> str:
    return f"{start_year}-{str(start_year + 1)[-2:]}"


def fy_period(fy: str, fy_end_mmdd: str = "0331") -> tuple[date, date]:
    """Start and end dates of ``fy`` for an entity with the given year end.

    A year end in Jan–Mar closes in the *following* calendar year (the Indian
    default); an Apr–Dec year end closes in the same year as the label.
    """
    start_year = parse_fy(fy)
    month, day = int(fy_end_mmdd[:2]), int(fy_end_mmdd[2:])
    end_year = start_year + 1 if month <= 3 else start_year
    day = min(day, calendar.monthrange(end_year, month)[1])
    period_end = date(end_year, month, day)
    period_start = add_months(period_end, -12) + timedelta(days=1)
    return period_start, period_end


def current_fy(on: date, fy_end_mmdd: str = "0331") -> str:
    """The financial year that ``on`` falls inside."""
    month, day = int(fy_end_mmdd[:2]), int(fy_end_mmdd[2:])
    this_year_end = date(on.year, month, min(day, calendar.monthrange(on.year, month)[1]))
    # Which calendar year does the FY containing `on` close in?
    end_year = on.year if on <= this_year_end else on.year + 1
    # And the label is keyed to the year it *opened* in.
    return fy_label(end_year - 1 if month <= 3 else end_year)


def agm_due_date(period_end: date, *, is_first_fy: bool = False) -> date:
    """s.96 — AGM within 6 months of FY close, 9 months for the first AGM."""
    return add_months(period_end, 9 if is_first_fy else 6)


def compute_due_date(
    formula: dict | None,
    *,
    period_start: date,
    period_end: date,
    is_first_fy: bool = False,
    agm_held_on: date | None = None,
) -> date | None:
    """Resolve a rule's ``due_formula`` into a concrete date.

    ``agm_held_on`` is the date the AGM was actually held. Where it is known, AGM-linked
    deadlines (AOC-4, MGT-7, ADT-1, the Board's report) count from it; otherwise from the
    last date the Act allowed, which is the most the calendar can know in advance.

    Supported shapes (all optional keys combine, applied in this order):

        {"anchor": "fy_end"|"fy_start"|"agm_due", "offset_days": N}
        {"anchor": "fy_end", "offset_months": N}
        {"anchor": "fy_end", "month": 10, "day": 30}   -> that date in the closing year

    Returning ``None`` (no formula, or an event-based rule with no event yet) means
    "cannot be scheduled", and the caller skips the row rather than inventing a date.
    """
    if not formula:
        return None

    anchor_name = formula.get("anchor", "fy_end")
    if anchor_name == "fy_start":
        anchor = period_start
    elif anchor_name == "agm_due":
        anchor = agm_held_on or agm_due_date(period_end, is_first_fy=is_first_fy)
    elif anchor_name == "fy_end":
        anchor = period_end
    else:
        # Event-based rules are instantiated when the event happens, not by the
        # FY sweep.
        return None

    month, day = formula.get("month"), formula.get("day")
    if month and day:
        year = anchor.year
        clamped = min(int(day), calendar.monthrange(year, int(month))[1])
        anchor = date(year, int(month), clamped)

    if formula.get("offset_months"):
        anchor = add_months(anchor, int(formula["offset_months"]))
    if formula.get("offset_days"):
        anchor = anchor + timedelta(days=int(formula["offset_days"]))
    return anchor


def is_applicable(applicability: dict | None, entity: SecretarialEntity) -> bool:
    """Phase-1 applicability: a static filter over entity attributes.

    Phase 4 replaces this with a predicate AST evaluated against ledger-derived
    financial facts. Keeping the column and the call site identical now means that
    upgrade touches one function, not every rule.
    """
    if not applicability:
        return True

    kinds = applicability.get("kinds")
    if kinds and entity.kind not in kinds:
        return False

    classes = applicability.get("classes")
    if classes and entity.entity_class not in classes:
        return False

    excluded = applicability.get("exclude_classes")
    if excluded and entity.entity_class in excluded:
        return False

    listed = applicability.get("listed")
    if listed is not None and bool(entity.is_listed) != bool(listed):
        return False

    return True
