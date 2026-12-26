"""One list of every serving director and where their DIR-3 KYC stands.

A practice that looks after forty companies has the same director on several boards. This
lists each person once, with the companies they sit on, and says what is recorded: the KYC
status, the date the last DIR-3 KYC was filed, and when the next one is due.

The due date follows Rule 12A of the Companies (Appointment and Qualification of Directors) Rules,
2014, as substituted by G.S.R. 943(E) of 31 December 2025, in force from 31 March 2026 (Gazette text
checked 25 December 2026): "Every individual who holds a Director Identification Number as on the
31st March of a financial year, shall file KYC intimation in Form No. DIR-3 KYC Web ... on or before
the 30th June of the immediately following every third consecutive financial year." A filing made in
a financial year is the filing for the year that ended just before it, so the next is due three
years on: for a director who filed in 2025, 30 June 2028, as MCA has said. The calendar
(compliance.py) uses the same functions, so the tracker and the calendar never disagree. Before the
amendment the filing was annual, by 30 September; years ending before 31 March 2026 keep that rule.

Rule 12A(2) adds a filing within thirty days of a change of mobile number, email or residential
address (Rs 500 each, G.S.R. 300(E)). That is not the three-yearly filing and does not move its date,
so the date to record is the last KYC filing, not the last change. Each change is recorded on its own
(``SecretarialKycChange``) with the date it happened, and the tracker lists the filings still open.

**A new DIN.** The rule has no words for a DIN allotted part-way through a cycle. The module counts
the three consecutive financial years from the year of allotment, in which the DIN is first held on
a 31 March: a DIN allotted in FY 2025-26 is held on 31 March 2026, 2027 and 2028, so its first filing
is due by 30 June 2028, the same date as a director who filed in that year. One published reading
counts from the year after and gives 30 June 2029; MCA has issued no FAQ. The module shows the earlier
date, names the reading on the row and asks a CS to confirm (``allotment_reading``). A DIN allotted
before 1 April 2025 was under the annual rule, so its allotment date settles nothing: the last filing
is needed.
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import DuplicateError, NotFoundError, ValidationError
from app.core.security import CurrentUser
from app.models.secretarial import (
    SecretarialAppointment,
    SecretarialComplianceItem,
    SecretarialEntity,
    SecretarialKycChange,
    SecretarialPerson,
)
from app.services.audit import log_audit, serialize_document
from app.services.secretarial.common import scope_entities

_OPEN = ("upcoming", "due", "in_progress", "overdue")

# The first financial year judged under the amended Rule 12A.
TRIENNIAL_FROM = date(2026, 3, 31)
KYC_AMENDMENT = "Rule 12A as amended by G.S.R. 943(E) (in force from 31 March 2026)"
# A DIN allotted on or after this day is first held on a 31 March (2026 or later) under the amended rule.
NEW_DIN_FROM = date(2025, 4, 1)
# Rule 12A(2): "within a period of thirty days of such change".
CHANGE_DAYS = 30
CHANGE_RULE = "Rule 12A(2) as substituted by G.S.R. 943(E)"
PARTICULAR_LABELS = {
    "mobile": "personal mobile number",
    "email": "email address",
    "residential_address": "residential address",
}
_CHANGE_DOCTYPE = "Secretarial KYC Change"


def _fy_start_year(d: date) -> int:
    """The calendar year in which the April-March financial year holding ``d`` began."""
    return d.year if d.month >= 4 else d.year - 1


def kyc_regime(period_end: date) -> str:
    """``triennial`` for years ending on or after 31 March 2026, ``annual`` before."""
    return "triennial" if period_end >= TRIENNIAL_FROM else "annual"


def next_kyc_due(filed_on: date | None) -> date | None:
    """When the next DIR-3 KYC Web is due after one filed on ``filed_on``.

    A filing made in FY 2025-26 is the one for the year ended 31 March 2025; the next is for the year
    ending 31 March 2028, due by 30 June 2028."""
    if filed_on is None:
        return None
    return date(_fy_start_year(filed_on) + 3, 6, 30)


def kyc_covered_year(filed_on: date) -> int:
    """The calendar year of the 31 March that a filing made on ``filed_on`` was for."""
    return _fy_start_year(filed_on)


def kyc_due_in_year(filed_on: date, period_end: date) -> bool:
    """Is a fresh filing due for the year ending ``period_end``, given the last one?"""
    base, year = kyc_covered_year(filed_on), period_end.year
    return year > base and (year - base) % 3 == 0


def long_date(d: date) -> str:
    return f"{d.day} {d:%B %Y}"


def kyc_base(filed_on: date | None, allotted_on: date | None) -> tuple[date | None, str]:
    """The date the three-year count runs from, and what it is: ``filing``, ``allotment`` or ``none``.

    The last filing, unless the DIN was allotted after it and since 1 April 2025, when the allotment
    is the later event and starts the count (see the module docstring for the reading). A DIN
    allotted earlier was under the annual rule, so without a filing nothing can be worked out."""
    new_din = allotted_on is not None and allotted_on >= NEW_DIN_FROM
    if filed_on is not None and not (new_din and allotted_on > filed_on):
        return filed_on, "filing"
    if new_din:
        return allotted_on, "allotment"
    return None, "none"


def held_on_year_end(allotted_on: date | None, period_end: date) -> bool:
    """Was the DIN held on the 31 March that closes the year? Unknown allotment dates count as held."""
    return allotted_on is None or allotted_on <= period_end


def allotment_reading(allotted_on: date) -> str:
    """What the row says for a new DIN dated from its allotment: the date, how it was reached, and the
    other reading, so a CS can confirm it."""
    first = next_kyc_due(allotted_on)
    assert first is not None
    start = _fy_start_year(allotted_on)
    years = ", ".join(f"{start + i}-{(start + i + 1) % 100:02d}" for i in range(3))
    return (
        f"DIN allotted on {long_date(allotted_on)} and no DIR-3 KYC recorded since: the first DIR-3 KYC Web "
        f"is due by {long_date(first)}. This is the module's reading of {KYC_AMENDMENT}, which has no words "
        f"for a new DIN: the DIN is held on 31 March of {years}, three consecutive financial years. One "
        "published reading counts the three years from the year after allotment, which gives "
        f"{long_date(date(first.year + 1, 6, 30))}; MCA has issued no FAQ. The earlier date is shown so the "
        "filing is not missed. A CS to confirm"
    )


def due_basis(filed_on: date | None, allotted_on: date | None = None) -> str:
    base, kind = kyc_base(filed_on, allotted_on)
    if kind == "allotment":
        return allotment_reading(allotted_on)
    if base is None:
        if allotted_on is not None:
            return (
                f"DIN allotted on {long_date(allotted_on)}, when DIR-3 KYC was filed every year; the date of "
                "the last DIR-3 KYC filing is not recorded. Enter it to see when the next one is due "
                f"(once every three financial years under {KYC_AMENDMENT})"
            )
        return (
            "date of the last DIR-3 KYC filing not recorded; enter it to see when the next one is due "
            f"(once every three financial years under {KYC_AMENDMENT}). For a DIN allotted since "
            "1 April 2025 with no filing yet, the allotment date will do"
        )
    return (
        f"last DIR-3 KYC filed on {long_date(base)}; the next is due once three financial years "
        f"have passed, under {KYC_AMENDMENT}"
    )


# --- Rule 12A(2): a filing within thirty days of a change of particulars ------------------------


def change_due(changed_on: date) -> date:
    """Thirty days from the change, counted from the day after it."""
    return changed_on + timedelta(days=CHANGE_DAYS)


def describe_particulars(particulars: list[str]) -> str:
    return ", ".join(PARTICULAR_LABELS.get(p, p) for p in particulars)


def change_view(change: SecretarialKycChange, today: date) -> dict[str, Any]:
    return {
        "id": change.id,
        "changed_on": change.changed_on,
        "particulars": list(change.particulars),
        "particulars_label": describe_particulars(list(change.particulars)),
        "due_on": change.due_on,
        "filed_on": change.filed_on,
        "srn": change.srn,
        "notes": change.notes,
        "open": change.filed_on is None,
        "overdue": change.filed_on is None and change.due_on < today,
    }


async def _person_for_change(db: AsyncSession, person_id: uuid.UUID, user: CurrentUser) -> SecretarialPerson:
    from app.services.secretarial.persons import get_person

    assert user.company_id is not None
    return await get_person(db, person_id, user.company_id)


async def _change(db: AsyncSession, change_id: uuid.UUID, user: CurrentUser) -> SecretarialKycChange:
    change = await db.get(SecretarialKycChange, change_id)
    if change is None or change.company_id != user.company_id:
        raise NotFoundError("Change of particulars not found")
    await _person_for_change(db, change.person_id, user)  # the same entity scoping as the person
    return change


async def record_change(
    db: AsyncSession, user: CurrentUser, person_id: uuid.UUID, payload: Any
) -> dict[str, Any]:
    """Record a change of a DIN holder's mobile number, email or residential address, due for
    DIR-3 KYC Web within thirty days of it."""
    person = await _person_for_change(db, person_id, user)
    if not person.din:
        raise ValidationError(
            f"{person.full_name} has no DIN recorded; {CHANGE_RULE} applies to an individual holding a DIN",
            field="person_id",
        )
    today = date.today()
    if payload.changed_on > today:
        raise ValidationError("The date of the change cannot be in the future", field="changed_on")
    if person.din_allotted_on and payload.changed_on < person.din_allotted_on:
        raise ValidationError(
            f"The change is dated before the DIN was allotted ({long_date(person.din_allotted_on)})",
            field="changed_on",
        )
    clash = await db.scalar(
        select(SecretarialKycChange.id).where(
            SecretarialKycChange.person_id == person.id,
            SecretarialKycChange.changed_on == payload.changed_on,
        )
    )
    if clash is not None:
        raise DuplicateError(
            f"A change on {long_date(payload.changed_on)} is already recorded for {person.full_name}; "
            "add the other particulars to it instead"
        )
    particulars = list(dict.fromkeys(payload.particulars))
    change = SecretarialKycChange(
        company_id=user.company_id,
        person_id=person.id,
        changed_on=payload.changed_on,
        particulars=particulars,
        due_on=change_due(payload.changed_on),
        notes=payload.notes,
        owner=user.id,
        modified_by=user.id,
    )
    db.add(change)
    await db.flush()
    await log_audit(
        db, doctype=_CHANGE_DOCTYPE, document_id=change.id, action="INSERT", user_id=user.id,
        company_id=user.company_id, data_after=serialize_document(change),
    )
    await db.commit()
    return change_view(change, today)


async def file_change(
    db: AsyncSession, user: CurrentUser, change_id: uuid.UUID, payload: Any
) -> dict[str, Any]:
    """Record the DIR-3 KYC Web filed for a change: the date, and the SRN if there is one."""
    change = await _change(db, change_id, user)
    today = date.today()
    if payload.filed_on > today:
        raise ValidationError("The filing date cannot be in the future", field="filed_on")
    if payload.filed_on < change.changed_on:
        raise ValidationError(
            f"The filing is dated before the change it reports ({long_date(change.changed_on)})", field="filed_on"
        )
    before = serialize_document(change)
    change.filed_on = payload.filed_on
    change.srn = payload.srn
    change.modified_by = user.id
    await db.flush()
    await log_audit(
        db, doctype=_CHANGE_DOCTYPE, document_id=change.id, action="UPDATE", user_id=user.id,
        company_id=user.company_id, data_before=before, data_after=serialize_document(change),
    )
    await db.commit()
    return change_view(change, today)


async def delete_change(db: AsyncSession, user: CurrentUser, change_id: uuid.UUID) -> None:
    """Remove a change recorded by mistake. A change that has been filed is history and stays."""
    change = await _change(db, change_id, user)
    if change.filed_on is not None:
        raise ValidationError(
            "This change has been filed, so it stays on record; a filing cannot be un-recorded here",
            field="change_id",
        )
    before = serialize_document(change)
    await db.delete(change)
    await log_audit(
        db, doctype=_CHANGE_DOCTYPE, document_id=change_id, action="DELETE", user_id=user.id,
        company_id=user.company_id, data_before=before,
    )
    await db.commit()


async def tracker(
    db: AsyncSession,
    company_id: uuid.UUID,
    *,
    status: str | None = None,
    search: str | None = None,
) -> list[dict[str, Any]]:
    stmt = (
        select(SecretarialPerson, SecretarialEntity.entity_name, SecretarialEntity.id)
        .join(SecretarialAppointment, SecretarialAppointment.person_id == SecretarialPerson.id)
        .join(SecretarialEntity, SecretarialEntity.id == SecretarialAppointment.entity_id)
        .where(
            SecretarialPerson.company_id == company_id,
            SecretarialAppointment.ceased_on.is_(None),
            SecretarialAppointment.role_type.in_(("director", "designated_partner")),
        )
    )
    stmt = await scope_entities(db, stmt, SecretarialAppointment.entity_id, company_id)
    rows = (await db.execute(stmt)).all()

    people: dict[uuid.UUID, dict[str, Any]] = {}
    entity_ids: set[uuid.UUID] = set()
    for person, entity_name, entity_id in rows:
        base, base_kind = kyc_base(person.kyc_verified_on, person.din_allotted_on)
        entry = people.setdefault(
            person.id,
            {
                "person_id": person.id,
                "name": person.full_name,
                "din": person.din,
                "email": person.email,
                "kyc_status": person.kyc_status,
                "kyc_verified_on": person.kyc_verified_on,
                "din_allotted_on": person.din_allotted_on,
                "companies": [],
                "next_due": next_kyc_due(base),
                "next_due_from": base_kind,
                # A first filing dated from the allotment is the module's reading of the rule.
                "next_due_to_confirm": base_kind == "allotment",
                "next_due_basis": due_basis(person.kyc_verified_on, person.din_allotted_on),
                "calendar_due": None,
                "change_filings": [],
            },
        )
        entry["companies"].append(entity_name)
        entity_ids.add(entity_id)

    if entity_ids:
        due_rows = (
            await db.execute(
                select(
                    SecretarialComplianceItem.entity_id,
                    SecretarialComplianceItem.due_on,
                    SecretarialEntity.entity_name,
                )
                .join(SecretarialEntity, SecretarialEntity.id == SecretarialComplianceItem.entity_id)
                .where(
                    SecretarialComplianceItem.entity_id.in_(entity_ids),
                    SecretarialComplianceItem.rule_code.like("DIR-3-KYC%"),
                    SecretarialComplianceItem.status.in_(_OPEN),
                )
            )
        ).all()
        by_name: dict[str, date] = {}
        for _eid, due_on, name in due_rows:
            if name not in by_name or due_on < by_name[name]:
                by_name[name] = due_on
        for entry in people.values():
            # The earliest open DIR-3 KYC row on the calendars of the companies they sit on, shown
            # beside the person's own date so a row the calendar still holds is not missed.
            dues = [by_name[c] for c in entry["companies"] if c in by_name]
            entry["calendar_due"] = min(dues) if dues else None

    today = date.today()
    if people:
        changes = (
            await db.execute(
                select(SecretarialKycChange)
                .where(
                    SecretarialKycChange.company_id == company_id,
                    SecretarialKycChange.person_id.in_(list(people)),
                )
                .order_by(SecretarialKycChange.changed_on.desc())
            )
        ).scalars().all()
        for change in changes:
            people[change.person_id]["change_filings"].append(change_view(change, today))

    out = []
    for entry in people.values():
        open_changes = [c for c in entry["change_filings"] if c["open"]]
        entry["change_due"] = min((c["due_on"] for c in open_changes), default=None)
        entry["change_overdue"] = any(c["overdue"] for c in open_changes)
        entry["companies"] = sorted(set(entry["companies"]))
        entry["days_since_verified"] = (
            (today - entry["kyc_verified_on"]).days if entry["kyc_verified_on"] else None
        )
        entry["overdue"] = bool(entry["next_due"] and entry["next_due"] < today)
        out.append(entry)

    if status:
        out = [e for e in out if e["kyc_status"] == status]
    if search:
        needle = search.strip().lower()
        out = [
            e
            for e in out
            if needle in (e["name"] or "").lower()
            or needle in (e["din"] or "").lower()
            or needle in (e["email"] or "").lower()
            or any(needle in c.lower() for c in e["companies"])
        ]
    # An overdue filing of either kind first, then the unverified, then by the next date.
    out.sort(
        key=lambda e: (
            not (e["overdue"] or e["change_overdue"]),
            e["kyc_status"] == "verified",
            e["next_due"] or date.max,
            e["name"],
        )
    )
    return out
