"""Data sheets for the event forms: DIR-12, INC-22, CHG-1, CHG-4, MGT-14, PAS-3 and SH-7.

The annual sheets (``form_data``) read a financial year. An event form reads one occurrence: the
appointment, the move, the charge, the resolution or the allotment that raised it. A calendar row
raised by an event keeps the first eight characters of its source's id in its code
(``events.event_code``), and a filing prepared from a capital event carries the event's id, so the
sheet finds the record it is about. A row raised by hand has no source: the sheet says so and lists
what to enter, instead of guessing which record was meant.

Law read on 25 December 2026, each on the text as amended:

* DIR-12: s.170(2) and Rule 18 of the Appointment Rules, within thirty days of the appointment or
  change; s.168(1), (2) and Rule 15 for a resignation, which takes effect from the later of the day the
  notice is received and the day the notice names.
* INC-22: s.12(4), within thirty days of the change; s.12(5) (a special resolution to move outside the
  local limits of the city, town or village; the Regional Director's confirmation to move to another
  Registrar within the State).
* CHG-1: s.77(1), within thirty days of creation, signed by the company and the charge holder; the
  first proviso, clause (b), lets the Registrar allow sixty days on additional fees, and the second
  proviso, clause (b), a further sixty days on ad valorem fees. CHG-9 for debentures (Rule 3(1)).
* CHG-4: s.82(1), within thirty days of payment or satisfaction in full; its proviso lets the
  Registrar allow up to three hundred days on additional fees. s.82(2), proviso: no show-cause notice
  goes to the holder when the form is signed by the holder.
* MGT-14: s.117(1) and (3), within thirty days, with the explanatory statement under s.102; s.117(3)(g)
  does not apply to a private company (G.S.R. 464(E) of 5 June 2015) that is not in default in filing
  its financial statements or annual return (as amended on 13 June 2017).
* PAS-3: s.39(4) and Rule 12(1) of the Prospectus and Allotment Rules, within thirty days; s.42(8),
  within fifteen days for a private placement, and for a preferential issue on the reading that Rule
  13(1) of the Share Capital Rules ("should also comply with conditions laid down in section 42") takes
  s.42(8) with it. Rule 12(2): the list of allottees with names, addresses,
  occupations and numbers; Rule 12(3)-(5): the contract and a registered valuer's report for
  consideration other than cash; Rule 12(7): the valuer's report for a preferential issue by an unlisted
  company. Rule 14(1): a special resolution for each private placement offer.
* SH-7: s.64(1) and Rule 15 of the Share Capital Rules, within thirty days of the alteration, with the
  altered memorandum.
"""

from __future__ import annotations

import re
import uuid
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import String, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.secretarial import (
    SecretarialAgendaItem,
    SecretarialAppointment,
    SecretarialCapitalEvent,
    SecretarialCharge,
    SecretarialComplianceItem,
    SecretarialEntity,
    SecretarialFiling,
    SecretarialMeeting,
    SecretarialMember,
    SecretarialPerson,
)
from app.services.secretarial.common import india_time

FORMS = ("DIR-12", "INC-22", "CHG-1", "CHG-4", "MGT-14", "PAS-3", "SH-7")

# The note an INC-22 row carries, so the sheet can show where the office moved from. Written by
# ``events.on_registered_office_change``; read back here.
PREVIOUS_OFFICE = "Previous address: "
PREVIOUS_OFFICE_END = "; recorded when the address was changed."

# s.42(8): a private placement's return of allotment is due in fifteen days; Rule 12(1) gives thirty
# for every other allotment.
PRIVATE_PLACEMENT_DAYS = 15
ALLOTMENT_DAYS = 30

_ALLOTMENT_BASIS = {
    "right_issue": "Rights issue, s.62(1)(a)",
    "private_placement": "Private placement, s.42 read with s.62(1)(c)",
    "preferential_allotment": "Preferential allotment, s.62(1)(c)",
    "bonus_issue": "Bonus issue, s.63",
    "esop_exercise": "Employee stock option exercised, s.62(1)(b)",
}


def _field(label: str, value: Any, source: str, *, required: bool = True, note: str | None = None) -> dict[str, Any]:
    from app.services.secretarial.form_data import _field as field

    return field(label, value, source, required=required, note=note)


def _section(title: str, fields: list[dict[str, Any]]) -> dict[str, Any]:
    return {"title": title, "fields": fields}


def _address(value: dict[str, Any] | None) -> str | None:
    if not value:
        return None
    return ", ".join(str(value[k]) for k in ("line1", "line2", "city", "state", "pincode", "country") if value.get(k)) or None


def _money(value: Decimal | float | None) -> float | None:
    return None if value is None else float(value)


def source_key(rule_code: str) -> tuple[date | None, str | None]:
    """(event date, first eight hex characters of the source id) from an event row's code."""
    m = re.match(r"^[^:]+:(\d{8})(?:-([0-9a-f]{1,8}))?", rule_code or "")
    if not m:
        return None, None
    try:
        when = date(int(m.group(1)[:4]), int(m.group(1)[4:6]), int(m.group(1)[6:]))
    except ValueError:
        when = None
    return when, m.group(2)


async def _by_prefix(db: AsyncSession, model, entity_id: uuid.UUID, prefix: str | None, *, column=None):
    """The rows of ``model`` for this entity whose id starts with ``prefix`` (hex, dashes removed)."""
    if not prefix:
        return []
    entity_col = column if column is not None else model.entity_id
    stmt = select(model).where(
        entity_col == entity_id,
        func.replace(cast(model.id, String), "-", "").like(f"{prefix}%"),
    )
    return list((await db.execute(stmt)).scalars().all())


def _unlinked(form: str, what: str) -> dict[str, Any]:
    return _section("Source", [
        _field(what, None, "Not linked", note=(
            f"This {form} row was put on the calendar by hand, so no record is linked to it. Enter the "
            "values from the resolution or the instrument, or raise the row from the record itself."
        )),
    ])


# --- DIR-12 -------------------------------------------------------------------------------------


async def _dir12(db: AsyncSession, entity: SecretarialEntity, when: date | None, prefix: str | None) -> list[dict[str, Any]]:
    rows = await _by_prefix(db, SecretarialAppointment, entity.id, prefix)
    if len(rows) != 1:
        return [_unlinked("DIR-12", "The appointment or cessation this return is for")]
    seat = rows[0]
    person = await db.get(SecretarialPerson, seat.person_id)
    ceased = seat.ceased_on is not None and seat.ceased_on == when
    is_director = seat.role_type == "director"
    sections = [_section("The change", [
        _field("Nature of the change", "Cessation" if ceased else "Appointment", "Directors & KMP"),
        _field("Date of " + ("cessation" if ceased else "appointment"), seat.ceased_on if ceased else seat.appointed_on, "Directors & KMP",
               note=("A resignation takes effect from the later of the day the company received the notice and the "
                     "day the notice names (s.168(2)); use that date." if ceased else None)),
        _field("Designation", seat.designation or seat.role_type.replace("_", " "), "Directors & KMP"),
        _field("Category (executive, non-executive, independent, nominee)", seat.designation if seat.designation else None,
               "Directors & KMP", required=is_director,
               note="Read from the designation; the form asks it as a choice." if is_director else None),
    ])]
    if ceased:
        sections[0]["fields"].append(_field("Reason for cessation (resignation, death, removal, disqualification)",
                                            seat.cessation_reason, "Directors & KMP"))
    else:
        sections[0]["fields"].append(_field("Mode of appointment (additional, at a general meeting, casual vacancy, nominee)",
                                            seat.appointment_mode, "Directors & KMP"))
    sections[0]["fields"].append(_field(
        "Date of the resolution", None, "Not recorded",
        note=("The board or general meeting resolution; for a resignation, the date the notice was received."),
    ))
    if person is not None:
        sections.append(_section("The person", [
            _field("DIN" if is_director else "DIN or PAN", person.din if is_director else (person.din or person.pan),
                   "Directors & KMP", note=None if is_director else "A KMP who is not a director is identified by PAN."),
            _field("Name", person.full_name, "Directors & KMP"),
            _field("Father's name", person.fathers_name, "Directors & KMP", required=not ceased),
            _field("Date of birth", person.date_of_birth, "Directors & KMP", required=not ceased),
            _field("Nationality", person.nationality, "Directors & KMP", required=not ceased),
            _field("Occupation", person.occupation, "Directors & KMP", required=False),
            _field("Residential address", _address(person.address), "Directors & KMP", required=not ceased),
            _field("E-mail", person.email, "Directors & KMP", required=not ceased),
            _field("Membership number (company secretary)", None, "Not recorded",
                   required=seat.role_type == "secretary" and not ceased,
                   note="A company secretary's ICSI membership number.") if seat.role_type == "secretary" else
            _field("DIR-3 KYC status", person.kyc_status, "KYC tracker", required=False,
                   note="A DIN marked deactivated for want of KYC cannot be appointed until KYC is filed."),
        ]))
    if not ceased and is_director:
        sections.append(_section("Consents and declarations", [
            _field("Consent to act (DIR-2) received", None, "Attachment", note="s.152(5); Rule 8 of the Appointment Rules."),
            _field("Declaration of non-disqualification (DIR-8)", None, "Attachment", note="s.164; Rule 14(1)."),
            _field("Disclosure of interest (MBP-1)", None, "Attachment", required=False, note="s.184(1), at the first board meeting."),
        ]))
    return sections


# --- INC-22 -------------------------------------------------------------------------------------


def previous_office(notes: str | None) -> str | None:
    if not notes or PREVIOUS_OFFICE not in notes:
        return None
    tail = notes.split(PREVIOUS_OFFICE, 1)[1]
    return tail.split(PREVIOUS_OFFICE_END, 1)[0].strip() or None


async def _inc22(entity: SecretarialEntity, when: date | None, notes: str | None) -> list[dict[str, Any]]:
    before = previous_office(notes)
    return [_section("The new registered office", [
        _field("New address", _address(entity.registered_office), "Company details",
               note="The address held now. If it has changed again since, use the address of this move."),
        _field("Previous address", before, "Calendar row" if before else "Not recorded",
               note=None if before else "Recorded only for moves made after this sheet was added."),
        _field("Date of the change", when, "Calendar row"),
        _field("E-mail of the registered office", entity.email, "Company details"),
        _field("Within the local limits of the same city, town or village", None, "Not recorded",
               note=("If not, a special resolution is needed first (s.12(5)), filed in MGT-14; a move to another "
                     "Registrar's jurisdiction within the State also needs the Regional Director's confirmation.")),
        _field("Date of the board resolution (or the special resolution)", None, "Not recorded"),
        _field("Proof of the office: ownership or lease, the owner's no-objection, a recent utility bill", None, "Attachment"),
    ])]


# --- CHG-1 / CHG-4 ------------------------------------------------------------------------------


async def _charge(db: AsyncSession, entity: SecretarialEntity, form: str, when: date | None, prefix: str | None) -> list[dict[str, Any]]:
    rows = await _by_prefix(db, SecretarialCharge, entity.id, prefix)
    if len(rows) != 1:
        return [_unlinked(form, "The charge this form is for")]
    c = rows[0]
    debentures = "debenture" in (c.charge_type or "").lower()
    holder = _section("Charge holder", [
        _field("Name", c.holder_name, "Register of charges"),
        _field("Address, e-mail, and CIN or PAN of the holder", None, "Not recorded",
               note="From the sanction letter or the instrument; the holder signs the form too."),
    ])
    if form == "CHG-4":
        return [
            _section("Charge satisfied", [
                _field("Charge ID", c.charge_id_no, "Register of charges",
                       note="Issued by the Registrar when the charge was registered (CHG-2)."),
                _field("SRN of the CHG-1 that registered it", c.srn, "Register of charges", required=False),
                _field("Date of creation", c.created_on, "Register of charges"),
                _field("Amount secured", _money(c.amount_secured), "Register of charges"),
                _field("Date of payment or satisfaction in full", c.satisfied_on, "Register of charges"),
                _field("Last day with the Registrar's leave on additional fees",
                       (c.satisfied_on + timedelta(days=300)) if c.satisfied_on else None, "s.82(1), proviso", required=False,
                       note="Due in thirty days; the Registrar may allow up to three hundred days on additional fees."),
                _field("Letter of satisfaction (no dues) from the holder", None, "Attachment",
                       note="If the holder also signs the form, the Registrar sends no show-cause notice (s.82(2), proviso)."),
            ]),
            holder,
        ]
    modification = c.modified_on is not None and c.modified_on == when
    created = c.modified_on if modification else c.created_on
    sections = [
        _section("The charge", [
            _field("Form", "CHG-9 (debentures)" if debentures else "CHG-1", "Register of charges",
                   note="Rule 3(1): CHG-9 for a charge securing debentures, CHG-1 for every other charge."),
            _field("Creation or modification", "Modification" if modification else "Creation", "Register of charges"),
            _field("Charge ID (for a modification)", c.charge_id_no, "Register of charges", required=modification),
            _field("Date of the instrument", created, "Register of charges"),
            _field("Type of charge", c.charge_type, "Register of charges"),
            _field("Amount secured", _money(c.amount_secured), "Register of charges"),
            _field("Property charged", c.property_description, "Register of charges"),
            _field("Rate of interest, terms of repayment, margin", None, "Not recorded",
                   note="From the sanction letter or the loan agreement."),
            _field("Last day on additional fees", (created + timedelta(days=60)) if created else None,
                   "s.77(1), first proviso (b)", required=False,
                   note=("Due in thirty days. The Registrar may allow sixty days on additional fees, then a further sixty "
                         "on ad valorem fees (second proviso (b)); after that, condonation under s.87.")),
        ]),
        holder,
        _section("Instrument", [
            _field("Copy of the instrument creating or modifying the charge", None, "Attachment"),
        ]),
    ]
    return sections


# --- MGT-14 -------------------------------------------------------------------------------------


def _mgt14_clause(item: SecretarialAgendaItem, entity: SecretarialEntity, row_title: str | None) -> tuple[str | None, str]:
    """The clause of s.117(3) the resolution falls under, and where that answer came from."""
    if item.resolution_kind == "special":
        return "s.117(3)(a): special resolution", "Agenda"
    m = re.search(r"s\.117\(3\)\([a-h]\)", row_title or "")
    if m:
        read = "read from the wording of the resolution" in (row_title or "") or "read from its wording" in (row_title or "")
        return m.group(0) + ("; read from the wording, confirm" if read else ""), "Calendar row"
    if (item.title or "").lower().find("managing director") >= 0:
        return "s.117(3)(c): appointment or terms of a managing director, confirm", "Agenda title"
    return None, "Not recorded"


async def _mgt14(db: AsyncSession, entity: SecretarialEntity, prefix: str | None, *, row_title: str | None,
                 capital_event: SecretarialCapitalEvent | None) -> list[dict[str, Any]]:
    items: list[SecretarialAgendaItem] = []
    if prefix:
        found = (await db.execute(
            select(SecretarialAgendaItem)
            .join(SecretarialMeeting, SecretarialMeeting.id == SecretarialAgendaItem.meeting_id)
            .where(
                SecretarialMeeting.entity_id == entity.id,
                func.replace(cast(SecretarialAgendaItem.id, String), "-", "").like(f"{prefix}%"),
            )
        )).scalars().all()
        items = list(found)
    elif capital_event is not None and capital_event.general_meeting_id:
        items = list((await db.execute(
            select(SecretarialAgendaItem)
            .where(SecretarialAgendaItem.meeting_id == capital_event.general_meeting_id,
                   SecretarialAgendaItem.resolution_kind == "special")
            .order_by(SecretarialAgendaItem.seq)
        )).scalars().all())
    if not items:
        return [_unlinked("MGT-14", "The resolution being filed")]
    sections = []
    for item in items:
        meeting = await db.get(SecretarialMeeting, item.meeting_id)
        held = india_time(meeting.held_at).date() if meeting and meeting.held_at else None
        is_gm = meeting is not None and meeting.meeting_type in ("agm", "egm")
        clause, clause_src = _mgt14_clause(item, entity, row_title)
        votes = item.votes or {}
        fields = [
            _field("Resolution", item.title, "Agenda"),
            _field("Kind of resolution", (item.resolution_kind or "").replace("_", " ") or None, "Agenda"),
            _field("Clause of s.117(3)", clause, clause_src),
            _field("Meeting", f"{meeting.meeting_type.upper()} held on {held:%d %b %Y}" if meeting and held else None, "Meetings"),
            _field("Date of passing", held, "Meetings"),
            _field("Text of the resolution", item.resolution_text, "Agenda",
                   note="Filed as a certified true copy, signed by a director or the company secretary."),
        ]
        if is_gm:
            fields += [
                _field("Date the notice was sent", meeting.notice_sent_on if meeting else None, "Meetings", required=False),
                _field("Explanatory statement (s.102)", item.explanatory_statement, "Agenda",
                       required=item.business == "special" or item.resolution_kind == "special",
                       note="Filed with the resolution, s.117(1)."),
                _field("How it was voted on", (votes.get("method") or "").replace("_", " ") or None, "Agenda: votes",
                       required=item.resolution_kind == "special"),
                _field("Votes for", votes.get("votes_for"), "Agenda: votes", required=item.resolution_kind == "special",
                       note="A special resolution needs at least three times as many votes for as against (s.114(2))."),
                _field("Votes against", votes.get("votes_against"), "Agenda: votes", required=item.resolution_kind == "special"),
            ]
        fields.append(_field("Altered memorandum or articles, where altered", None, "Attachment", required=False))
        sections.append(_section(f"Resolution {item.seq}: {item.title}"[:120], fields))
    return sections


# --- PAS-3 and SH-7 -----------------------------------------------------------------------------


async def _meeting_date(db: AsyncSession, meeting_id: uuid.UUID | None) -> date | None:
    if meeting_id is None:
        return None
    m = await db.get(SecretarialMeeting, meeting_id)
    if m is None:
        return None
    return india_time(m.held_at).date() if m.held_at else None


def pas3_due(event: SecretarialCapitalEvent) -> tuple[date | None, str]:
    """When the return of allotment is due, and why."""
    if event.allotted_on is None:
        return None, "Not allotted yet."
    if event.event_type == "private_placement":
        return event.allotted_on + timedelta(days=PRIVATE_PLACEMENT_DAYS), "Fifteen days from the allotment (s.42(8))."
    if event.event_type == "preferential_allotment":
        # Rule 13(1) of the Share Capital Rules: a preferential issue "should also comply with conditions
        # laid down in section 42", read as taking s.42(8) with it (as the capital module dates the filing).
        return event.allotted_on + timedelta(days=PRIVATE_PLACEMENT_DAYS), (
            "Fifteen days from the allotment: Rule 13(1) of the Share Capital Rules makes a preferential issue comply "
            "with s.42, including s.42(8)."
        )
    return event.allotted_on + timedelta(days=ALLOTMENT_DAYS), "Thirty days from the allotment (Rule 12(1))."


async def _pas3(db: AsyncSession, entity: SecretarialEntity, event: SecretarialCapitalEvent | None,
                due_on: date | None) -> list[dict[str, Any]]:
    if event is None:
        return [_unlinked("PAS-3", "The allotment this return is for")]
    due, why = pas3_due(event)
    board = await _meeting_date(db, event.board_meeting_id)
    general = await _meeting_date(db, event.general_meeting_id)
    special = event.event_type in ("private_placement", "preferential_allotment")
    sections = [_section("The allotment", [
        _field("Basis of the allotment", _ALLOTMENT_BASIS.get(event.event_type, event.event_type.replace("_", " ")), "Share capital: event"),
        _field("Date of allotment", event.allotted_on, "Share capital: event"),
        _field("Due date of this return", due, "Share capital: event",
               note=why + (f" The filing row says {due_on:%d %b %Y}; the date above is the one the law gives." if due and due_on and due_on != due else "")),
        _field("Date of the board resolution allotting", board, "Meetings" if board else "Meetings: no held board meeting linked"),
        _field("Date of the special resolution approving the issue", general,
               "Meetings" if general else "Meetings: no held general meeting linked",
               required=special,
               note=("Rule 14(1): a private placement needs a special resolution for each offer; s.62(1)(c) needs one for a "
                     "preferential issue." if special else None)),
        _field("Private placement offer letter (PAS-4) sent on", event.offer_on, "Share capital: event",
               required=event.event_type == "private_placement") if event.event_type == "private_placement" else
        _field("Offer opened on", event.offer_on, "Share capital: event", required=False),
    ])]
    sections.append(_section("Securities allotted", [
        _field("Class", event.share_class or "Equity", "Share capital: event"),
        _field("Number allotted", _money(event.shares_allotted), "Share capital: event"),
        _field("Nominal value per share", _money(event.face_value), "Share capital: event"),
        _field("Premium per share", _money(event.premium_per_share), "Share capital: event", required=False),
        _field("Total amount received", _money(event.total_amount), "Share capital: event",
               required=event.event_type != "bonus_issue"),
        _field("Consideration (cash, or other than cash)", "Not applicable: bonus" if event.event_type == "bonus_issue" else None,
               "Not recorded" if event.event_type != "bonus_issue" else "Share capital: event",
               note="For consideration other than cash, attach the stamped contract and a registered valuer's report (Rule 12(3)-(5))."),
        _field("Paid-up capital before", _money(event.paid_up_before), "Share capital: event"),
        _field("Paid-up capital after", _money(event.paid_up_after), "Share capital: event"),
        _field("Authorised capital", _money(event.authorised_capital), "Share capital: event"),
    ]))
    lines = []
    missing_address = 0
    for a in event.allottees or []:
        member = None
        if a.get("member_id"):
            try:
                member = await db.get(SecretarialMember, uuid.UUID(str(a["member_id"])))
            except ValueError:
                member = None
        address = _address(member.address) if member is not None and member.entity_id == entity.id else None
        missing_address += 0 if address else 1
        lines.append(f"{a.get('name') or 'no name'}: {Decimal(str(a.get('shares') or 0)):,.0f} shares"
                     + (f", {Decimal(str(a['amount'])):,.2f}" if a.get("amount") else "")
                     + f"; {address or 'address not recorded'}")
    sections.append(_section("List of allottees (Rule 12(2))", [
        _field("Allottees", lines or None, "Share capital: allottees and register of members",
               note=("Rule 12(2) asks for each allottee's name, address, occupation and number of securities, certified by "
                     "the signatory. " + (f"{missing_address} without an address on the register of members." if missing_address else ""))),
        _field("Valuation report of a registered valuer", None, "Attachment",
               required=event.event_type == "preferential_allotment" and not entity.is_listed,
               note="Rule 12(7): for a preferential issue by a company whose shares are not listed."),
    ]))
    return sections


async def _authorised_before(db: AsyncSession, event: SecretarialCapitalEvent) -> Decimal | None:
    return await db.scalar(
        select(SecretarialCapitalEvent.authorised_capital)
        .where(
            SecretarialCapitalEvent.entity_id == event.entity_id,
            SecretarialCapitalEvent.id != event.id,
            SecretarialCapitalEvent.status.in_(("approved", "allotted")),
            SecretarialCapitalEvent.authorised_capital.is_not(None),
            SecretarialCapitalEvent.creation < event.creation,
        )
        .order_by(SecretarialCapitalEvent.creation.desc())
        .limit(1)
    )


async def _sh7(db: AsyncSession, entity: SecretarialEntity, event: SecretarialCapitalEvent | None) -> list[dict[str, Any]]:
    if event is None:
        return [_unlinked("SH-7", "The alteration of capital this notice is for")]
    resolved = await _meeting_date(db, event.general_meeting_id)
    before = await _authorised_before(db, event)
    after = event.authorised_capital
    face = event.face_value
    return [_section("The alteration (s.61(1)(a))", [
        _field("Nature of the alteration", "Increase of authorised share capital", "Share capital: event"),
        _field("Date of the general meeting resolution", resolved,
               "Meetings" if resolved else "Meetings: no held general meeting linked",
               note="s.61(1) alters the memorandum at a general meeting, if the articles authorise it. An ordinary "
                    "resolution unless the articles ask for more; a special resolution is also filed in MGT-14."),
        _field("Authorised capital before", _money(before), "Capital events: earlier authorised capital",
               note=None if before is not None else "No earlier figure recorded; take it from the memorandum."),
        _field("Authorised capital after", _money(after), "Share capital: event"),
        _field("Class and nominal value", f"{event.share_class or 'Equity'} of {float(face):g} each" if face else None,
               "Share capital: event"),
        _field("Number of shares after", float(after / face) if after is not None and face else None, "Share capital: event",
               required=False),
        _field("Altered memorandum of association", None, "Attachment", note="Filed with the notice, s.64(1)."),
        _field("Stamp duty on the increase", None, "Not recorded", required=False,
               note="Paid under the State's stamp law with the form."),
    ])]


# --- entry point --------------------------------------------------------------------------------


async def sections(
    db: AsyncSession,
    entity: SecretarialEntity,
    form: str,
    *,
    item: SecretarialComplianceItem | None,
    filing: SecretarialFiling | None,
) -> list[dict[str, Any]]:
    """The sections of the data sheet for one event form."""
    from app.services.secretarial.form_data import _company_block
    from app.services.secretarial.common import fy_period

    when, prefix = source_key(item.rule_code) if item is not None else (None, None)
    event = None
    if filing is not None and filing.capital_event_id is not None:
        event = await db.get(SecretarialCapitalEvent, filing.capital_event_id)
    elif item is not None and form in ("PAS-3", "SH-7"):
        found = await _by_prefix(db, SecretarialCapitalEvent, entity.id, prefix)
        event = found[0] if len(found) == 1 else None
    fy = (item.fy if item is not None else filing.fy if filing is not None else None)
    start, end = fy_period(fy, entity.fy_end_mmdd) if fy else (when or date.today(), when or date.today())
    out = [await _company_block(entity, start, end)]
    if form == "DIR-12":
        out += await _dir12(db, entity, when, prefix)
    elif form == "INC-22":
        out += await _inc22(entity, when, item.notes if item is not None else None)
    elif form in ("CHG-1", "CHG-4"):
        out += await _charge(db, entity, form, when, prefix)
    elif form == "MGT-14":
        out += await _mgt14(db, entity, prefix, row_title=item.title if item is not None else None, capital_event=event)
    elif form == "PAS-3":
        out += await _pas3(db, entity, event, item.due_on if item is not None else filing.due_on if filing is not None else None)
    else:
        out += await _sh7(db, entity, event)
    return out
