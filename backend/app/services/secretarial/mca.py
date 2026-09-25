"""Getting MCA data in, without depending on the MCA.

Plan §11 cuts captcha-relay scraping outright — it is fragile, ToS-sensitive, and
**no core flow may depend on MCA availability**. What is left is the part that
actually matters to a practice on a Tuesday: the data exists, it is sitting in a
spreadsheet or on a screen the user is looking at, and re-typing it for forty
clients is the job nobody wants.

So this module is a *seam*, not an integration. Three ways in, one thing out:

    parse_company_master()  a company-master sheet, however its columns are worded
    parse_director_data()   the MCA "Director Data" export — one DIN, every company
                            it is associated with, with dates
    (manual)                somebody reads the portal and types it. Always available,
                            which is what makes "no core flow depends on the MCA"
                            true rather than aspirational.

``source`` on the snapshot has a third value, ``provider``, which nothing writes
yet: it is where a licensed data source drops in, so adding one is configuration
rather than a migration.

Everything lands as a snapshot: an append-only, timestamped
record of *what a source said at a point in time*, with its provenance attached.
That matters more than it sounds. MCA master data goes stale, disagrees with the
company's own records, and is occasionally wrong; a snapshot lets a firm say "this
is what the portal showed on 14 August" rather than silently overwriting a register
somebody maintains by hand. Applying a snapshot to the real records is therefore a
separate, deliberate step (``apply_company_master``, ``apply_director_data``), and
it never deletes anything.

The header matching is forgiving on purpose. The MCA's exports have changed column
wording several times, and a firm that has to rename columns before importing will
go back to re-typing.
"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError, ValidationError
from app.core.security import CurrentUser
from app.models.secretarial import (
    SecretarialAppointment,
    SecretarialEntity,
    SecretarialMcaSnapshot,
    SecretarialPerson,
)
from app.services.audit import log_audit, serialize_document
from app.services.migration.sources import workbook as wb
from app.services.pagination import paginate
from app.services.secretarial.common import get_entity

_DOCTYPE = "Secretarial MCA Snapshot"

SNAPSHOT_KINDS = ("company_master", "director_data")
SOURCES = ("manual", "excel", "provider")

# A CIN is 21 characters: L/U, 5-digit industry code, 2-letter state, 4-digit year,
# 3-letter ownership class, 6-digit registration number.
_CIN = re.compile(r"^[LU]\d{5}[A-Z]{2}\d{4}[A-Z]{3}\d{6}$")
_LLPIN = re.compile(r"^[A-Z]{3}-?\d{4}$")
_DIN = re.compile(r"^\d{8}$")


# --- Header vocabulary --------------------------------------------------------------
#
# Matched against ``workbook.normalise_header``, which folds to lowercase, replaces
# punctuation and underscores with spaces, and collapses runs of them: "Date of
# Appointment", "DATE_OF_APPOINTMENT" and "Date Of Appointment." all become
# "date of appointment". So these aliases are written in that form — spaces and all.
#
# Generous on purpose. The MCA's export wording has changed several times and firms
# hand-edit these files; a practice that has to rename columns before importing will
# go back to re-typing, which is the thing this whole module exists to stop.

_COMPANY_HEADERS: dict[str, tuple[str, ...]] = {
    "cin": ("cin", "cin fcrn", "company cin", "cin llpin", "corporate identity number", "llpin"),
    "entity_name": (
        "company name",
        "name of company",
        "company llp name",
        "entity name",
        "name",
    ),
    "incorporated_on": (
        "date of incorporation",
        "incorporation date",
        "date of registration",
        "registration date",
    ),
    "registered_office": (
        "registered address",
        "registered office address",
        "registered office",
        "address",
    ),
    "email": ("email id", "email", "email address", "e mail id"),
    "entity_class": ("company class", "class of company", "class"),
    "status": ("company status", "status for efiling", "status"),
    "authorised_capital": ("authorised capital", "authorized capital", "authorised capital rs"),
    "paid_up_capital": ("paid up capital", "paid up capital rs"),
}

_DIRECTOR_HEADERS: dict[str, tuple[str, ...]] = {
    "din": ("din", "din dpin", "dpin", "din pan", "director identification number"),
    "full_name": ("director name", "name of director", "full name", "name"),
    "cin": ("cin", "company cin", "cin llpin", "cin fcrn", "llpin"),
    "entity_name": ("company name", "name of company", "company llp name"),
    "designation": ("designation", "role", "position"),
    "appointed_on": (
        "date of appointment",
        "appointment date",
        "beginning date",
        "date of appointment in current designation",
        "date of appointment in company",
    ),
    "ceased_on": (
        "date of cessation",
        "cessation date",
        "end date",
        "date of cessation of directorship",
    ),
}


def _pick(row: dict[str, Any], names: tuple[str, ...]) -> Any:
    for name in names:
        value = row.get(name)
        if value not in (None, ""):
            return value
    return None


def _iso(value: Any) -> str | None:
    """A date as an ISO string, for storing in JSONB.

    A ``date`` is not JSON-serialisable, and a snapshot payload is JSONB — so the
    parsers normalise on the way in and ``_as_date`` reads the ISO form back out.
    Normalising at capture rather than at apply also means the stored row is the
    same shape whatever the file's date format was, which is what makes a snapshot
    readable years later by someone who no longer has the file.
    """
    parsed = _as_date(value)
    return parsed.isoformat() if parsed else None


def _as_date(value: Any) -> date | None:
    """MCA exports carry dates as text in several shapes, and openpyxl hands back a
    datetime when the cell was typed. Anything unparseable becomes None rather than
    an exception — one malformed cell must not lose the other 300 rows."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    for fmt in ("%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d", "%d %b %Y", "%d-%b-%Y", "%d.%m.%Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def _clean(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def normalise_cin(value: Any) -> str | None:
    text = _clean(value)
    if not text:
        return None
    text = text.upper().replace(" ", "")
    return text if _CIN.match(text) or _LLPIN.match(text) else text


def normalise_din(value: Any) -> str | None:
    """DINs are eight digits and Excel loves to eat the leading zero of one."""
    text = _clean(value)
    if not text:
        return None
    text = text.upper().replace(" ", "")
    if text.endswith(".0"):  # a DIN Excel decided was a float
        text = text[:-2]
    if text.isdigit():
        text = text.zfill(8)
    return text if _DIN.match(text) else text


# --- Parsing ------------------------------------------------------------------------


def parse_company_master(raw: bytes, *, file_name: str | None = None) -> list[dict[str, Any]]:
    """Company master rows out of any sheet that looks like one."""
    book = wb.read(raw, file_name=file_name)
    out: list[dict[str, Any]] = []
    for sheet in book.sheets:
        if not sheet.overlap(set(_COMPANY_HEADERS["cin"]) | set(_COMPANY_HEADERS["entity_name"])):
            continue
        for row in sheet.rows:
            cin = normalise_cin(_pick(row, _COMPANY_HEADERS["cin"]))
            name = _clean(_pick(row, _COMPANY_HEADERS["entity_name"]))
            if not (cin or name):
                continue
            out.append(
                {
                    "cin": cin,
                    "entity_name": name,
                    "incorporated_on": _iso(_pick(row, _COMPANY_HEADERS["incorporated_on"])),
                    "registered_office": _clean(
                        _pick(row, _COMPANY_HEADERS["registered_office"])
                    ),
                    "email": _clean(_pick(row, _COMPANY_HEADERS["email"])),
                    "entity_class": _clean(_pick(row, _COMPANY_HEADERS["entity_class"])),
                    "status": _clean(_pick(row, _COMPANY_HEADERS["status"])),
                    "_sheet": sheet.name,
                }
            )
    return out


def parse_director_data(raw: bytes, *, file_name: str | None = None) -> list[dict[str, Any]]:
    """Rows out of an MCA "Director Data" export.

    One row per (DIN, company): the association, its designation, and the dates. This
    is the file that makes the cross-entity person graph real — the thing plan §2.4
    keyed persons by DIN for in the first place.
    """
    book = wb.read(raw, file_name=file_name)
    out: list[dict[str, Any]] = []
    for sheet in book.sheets:
        if not sheet.overlap(set(_DIRECTOR_HEADERS["din"])):
            continue
        for row in sheet.rows:
            din = normalise_din(_pick(row, _DIRECTOR_HEADERS["din"]))
            if not din:
                continue
            out.append(
                {
                    "din": din,
                    "full_name": _clean(_pick(row, _DIRECTOR_HEADERS["full_name"])),
                    "cin": normalise_cin(_pick(row, _DIRECTOR_HEADERS["cin"])),
                    "entity_name": _clean(_pick(row, _DIRECTOR_HEADERS["entity_name"])),
                    "designation": _clean(_pick(row, _DIRECTOR_HEADERS["designation"])),
                    "appointed_on": _iso(_pick(row, _DIRECTOR_HEADERS["appointed_on"])),
                    "ceased_on": _iso(_pick(row, _DIRECTOR_HEADERS["ceased_on"])),
                    "_sheet": sheet.name,
                }
            )
    return out


# --- Snapshots ----------------------------------------------------------------------


async def save_snapshot(
    db: AsyncSession,
    user: CurrentUser,
    *,
    kind: str,
    source: str,
    payload: list[dict[str, Any]] | dict[str, Any],
    entity_id: uuid.UUID | None = None,
    cin: str | None = None,
    din: str | None = None,
    file_name: str | None = None,
    note: str | None = None,
) -> SecretarialMcaSnapshot:
    """Record what a source said, and when. Append-only.

    Never applied automatically. MCA data goes stale, disagrees with a register
    somebody maintains by hand, and is occasionally wrong — so a snapshot lets a
    firm say "this is what the portal showed on 14 August" rather than silently
    overwriting their own records.
    """
    assert user.company_id is not None
    if kind not in SNAPSHOT_KINDS:
        raise ValidationError(f"Unknown snapshot kind '{kind}'", field="kind")
    if source not in SOURCES:
        raise ValidationError(f"Unknown source '{source}'", field="source")
    if entity_id is not None:
        await get_entity(db, entity_id, user.company_id)

    rows = payload if isinstance(payload, list) else [payload]
    snapshot = SecretarialMcaSnapshot(
        company_id=user.company_id,
        entity_id=entity_id,
        kind=kind,
        source=source,
        cin=normalise_cin(cin),
        din=normalise_din(din),
        payload={"rows": rows},
        row_count=len(rows),
        file_name=file_name,
        note=note,
        captured_at=datetime.now(UTC),
        owner=user.id,
        modified_by=user.id,
    )
    db.add(snapshot)
    await db.flush()
    await log_audit(
        db,
        doctype=_DOCTYPE,
        document_id=snapshot.id,
        action="INSERT",
        user_id=user.id,
        company_id=user.company_id,
        data_after=serialize_document(snapshot),
    )
    await db.commit()
    return snapshot


async def get_snapshot(
    db: AsyncSession, snapshot_id: uuid.UUID, company_id: uuid.UUID
) -> SecretarialMcaSnapshot:
    row = await db.get(SecretarialMcaSnapshot, snapshot_id)
    if row is None or row.company_id != company_id:
        raise NotFoundError("Snapshot not found")
    return row


async def list_snapshots(
    db: AsyncSession,
    company_id: uuid.UUID,
    *,
    entity_id: uuid.UUID | None = None,
    kind: str | None = None,
    page: int = 1,
    page_size: int = 50,
) -> tuple[list[SecretarialMcaSnapshot], int]:
    stmt = select(SecretarialMcaSnapshot).where(SecretarialMcaSnapshot.company_id == company_id)
    if entity_id:
        stmt = stmt.where(SecretarialMcaSnapshot.entity_id == entity_id)
    if kind:
        stmt = stmt.where(SecretarialMcaSnapshot.kind == kind)
    return await paginate(
        db, stmt.order_by(SecretarialMcaSnapshot.captured_at.desc()), page, page_size
    )


# --- Applying ------------------------------------------------------------------------

_CLASS_WORDS = {
    "private": "private",
    "publiccompany": "public",
    "public": "public",
    "onepersoncompany": "opc",
    "opc": "opc",
    "section8": "section8",
    "nidhi": "nidhi",
    "producer": "producer",
}


def _entity_class(value: str | None) -> str | None:
    if not value:
        return None
    folded = re.sub(r"[^a-z0-9]", "", value.lower())
    for key, mapped in _CLASS_WORDS.items():
        if key in folded:
            return mapped
    return None


async def apply_company_master(
    db: AsyncSession,
    user: CurrentUser,
    snapshot_id: uuid.UUID,
    *,
    entity_id: uuid.UUID,
    overwrite: bool = False,
) -> dict[str, Any]:
    """Fill an entity's blanks from a snapshot.

    ``overwrite=False`` by default, and that default is the whole point: a firm that
    has already typed the registered office correctly should not have it replaced by
    whatever the portal last said. Only empty fields are filled, and what was
    skipped is reported so the difference is visible rather than silent.
    """
    assert user.company_id is not None
    snapshot = await get_snapshot(db, snapshot_id, user.company_id)
    if snapshot.kind != "company_master":
        raise ValidationError(
            f"That snapshot is {snapshot.kind}, not a company master", field="snapshot_id"
        )
    entity = await get_entity(db, entity_id, user.company_id)
    rows = (snapshot.payload or {}).get("rows") or []
    if not rows:
        raise ValidationError("That snapshot has no rows in it")

    # The row whose CIN matches this entity. A file may hold many companies (a Director Data or
    # portfolio export does), so "the first row" is not a fallback -- it is another company's
    # details landing on this one, and with ``overwrite`` replacing its name and CIN. The only
    # fallback is a single-row file (a hand-typed capture, say) that does not contradict the
    # entity's own registration number; anything else is refused with the reason.
    own = entity.cin or entity.llpin
    row = next((r for r in rows if r.get("cin") and r["cin"] == own), None)
    if row is None:
        only = rows[0] if len(rows) == 1 else None
        if only is not None and not (own and only.get("cin") and only["cin"] != own):
            row = only
        else:
            raise ValidationError(
                f"None of the {len(rows)} compan{'y' if len(rows) == 1 else 'ies'} in this file "
                f"has {entity.entity_name}'s registration number ({own or 'not recorded'}), so "
                "nothing was applied. Choose the client the file is about.",
                field="entity_id",
            )

    before = serialize_document(entity)
    applied: list[str] = []
    skipped: list[str] = []

    def put(field: str, value: Any) -> None:
        if value in (None, ""):
            return
        current = getattr(entity, field, None)
        if current not in (None, "") and not overwrite:
            if str(current) != str(value):
                skipped.append(field)
            return
        setattr(entity, field, value)
        applied.append(field)

    put("entity_name", _clean(row.get("entity_name")))
    put("cin", normalise_cin(row.get("cin")) if entity.kind == "company" else None)
    put("llpin", normalise_cin(row.get("cin")) if entity.kind == "llp" else None)
    put("incorporated_on", _as_date(row.get("incorporated_on")))
    put("email", _clean(row.get("email")))
    put("entity_class", _entity_class(row.get("entity_class")))
    office = _clean(row.get("registered_office"))
    if office and (not entity.registered_office or overwrite):
        # Kept as one line rather than guessed into fields. An address parsed wrongly
        # onto a statutory notice is worse than one that is simply long.
        entity.registered_office = {"line1": office}
        applied.append("registered_office")

    entity.modified_by = user.id
    snapshot.applied_at = datetime.now(UTC)
    snapshot.applied_by = user.id
    await db.flush()
    await log_audit(
        db,
        doctype="Secretarial Entity",
        document_id=entity.id,
        action="UPDATE",
        user_id=user.id,
        company_id=user.company_id,
        data_before=before,
        data_after=serialize_document(entity),
    )
    await db.commit()
    return {
        "entity_id": str(entity.id),
        "applied": applied,
        "skipped_because_already_set": sorted(set(skipped)),
    }


async def apply_director_data(
    db: AsyncSession,
    user: CurrentUser,
    snapshot_id: uuid.UUID,
    *,
    entity_id: uuid.UUID | None = None,
    create_missing_people: bool = True,
) -> dict[str, Any]:
    """Turn a Director Data snapshot into people and appointments.

    Matching is by DIN, which is the whole reason plan §2.4 keyed persons that way:
    the same person across twenty companies is one record, and that is what makes a
    batch MBP-1 possible later.

    Rows are matched to entities by CIN. A row naming a company this tenant does not
    hold is **reported, not created** — importing a director's other directorships
    would silently add entities nobody asked for, and a practice's client list is not
    something a spreadsheet gets to extend.

    Nothing is ceased or deleted. An appointment that exists and is not in the file
    is left alone: the file may simply be a partial export, and inferring a cessation
    from an absence is how a register starts lying.
    """
    assert user.company_id is not None
    snapshot = await get_snapshot(db, snapshot_id, user.company_id)
    if snapshot.kind != "director_data":
        raise ValidationError(
            f"That snapshot is {snapshot.kind}, not director data", field="snapshot_id"
        )
    rows = (snapshot.payload or {}).get("rows") or []

    entities = {
        (e.cin or e.llpin or "").upper(): e
        for e in (
            await db.execute(
                select(SecretarialEntity).where(SecretarialEntity.company_id == user.company_id)
            )
        )
        .scalars()
        .all()
        if (e.cin or e.llpin)
    }
    target = await get_entity(db, entity_id, user.company_id) if entity_id else None

    people_created = 0
    appointments_created = 0
    appointments_updated = 0
    unmatched_companies: set[str] = set()
    skipped_no_din = 0

    for row in rows:
        din = normalise_din(row.get("din"))
        if not din:
            skipped_no_din += 1
            continue

        entity = target
        if entity is None:
            cin = normalise_cin(row.get("cin"))
            entity = entities.get((cin or "").upper())
            if entity is None:
                unmatched_companies.add(row.get("entity_name") or cin or "(unnamed)")
                continue

        person = await db.scalar(
            select(SecretarialPerson).where(
                SecretarialPerson.company_id == user.company_id,
                SecretarialPerson.din == din,
            )
        )
        if person is None:
            if not create_missing_people:
                continue
            person = SecretarialPerson(
                company_id=user.company_id,
                din=din,
                full_name=_clean(row.get("full_name")) or f"DIN {din}",
                owner=user.id,
                modified_by=user.id,
            )
            db.add(person)
            await db.flush()
            people_created += 1
        elif not person.full_name and row.get("full_name"):
            person.full_name = _clean(row["full_name"])

        existing = await db.scalar(
            select(SecretarialAppointment).where(
                SecretarialAppointment.company_id == user.company_id,
                SecretarialAppointment.entity_id == entity.id,
                SecretarialAppointment.person_id == person.id,
                SecretarialAppointment.role_type.in_(("director", "designated_partner")),
            )
        )
        role_type = "designated_partner" if entity.kind == "llp" else "director"
        appointed = _as_date(row.get("appointed_on"))
        ceased = _as_date(row.get("ceased_on"))

        if existing is None:
            db.add(
                SecretarialAppointment(
                    company_id=user.company_id,
                    entity_id=entity.id,
                    person_id=person.id,
                    role_type=role_type,
                    designation=_clean(row.get("designation")),
                    appointed_on=appointed or date.today(),
                    ceased_on=ceased,
                    owner=user.id,
                    modified_by=user.id,
                )
            )
            appointments_created += 1
        else:
            # Only fill blanks. A date already recorded by whoever maintains the
            # register beats one out of a file whose vintage nobody is sure of.
            changed = False
            if appointed and not existing.appointed_on:
                existing.appointed_on = appointed
                changed = True
            if ceased and not existing.ceased_on:
                existing.ceased_on = ceased
                changed = True
            if row.get("designation") and not existing.designation:
                existing.designation = _clean(row["designation"])
                changed = True
            if changed:
                existing.modified_by = user.id
                appointments_updated += 1

    snapshot.applied_at = datetime.now(UTC)
    snapshot.applied_by = user.id
    await db.flush()
    await db.commit()
    return {
        "rows_read": len(rows),
        "people_created": people_created,
        "appointments_created": appointments_created,
        "appointments_updated": appointments_updated,
        "skipped_rows_without_a_din": skipped_no_din,
        # Reported rather than created: a practice's client list is not something a
        # spreadsheet gets to extend.
        "companies_not_on_your_list": sorted(unmatched_companies),
    }
