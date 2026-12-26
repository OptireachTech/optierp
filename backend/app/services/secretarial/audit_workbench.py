"""The secretarial audit workbench (workbench plan 3.1).

A CS in practice audits one company for one financial year and reports in Form MR-3 (s.204(1); Rule 9
of the Companies (Appointment and Remuneration of Managerial Personnel) Rules, 2014) or certifies the
annual return in Form MGT-8 (s.92(2); Rule 11(2) of the Companies (Management and Administration) Rules,
2014). Both forms were read from the Gazette text on 26 December 2026.

The workbench does three things:

* **Builds the checklist from the records.** Every board and general meeting held in the year (notice,
  quorum, minutes), the number of board meetings against s.173, every calendar row that fell due (filed on
  time, late, or not at all, with its SRN), the registers, the Board's size and changes, allotments and
  their return, charges, s.186 entries, deposits. Each check carries what the records show and the
  evidence: the meeting, the filing and its SRN, the register entry. A question the records cannot
  answer is put to the auditor as an *open* check, never answered for them; one the records half answer
  is *cannot tell*, with the reason.
* **Keeps the auditor's verdict.** Building again refreshes what the records show and keeps the
  auditor's verdict and note. A check the records no longer produce is kept if the auditor spoke to it.
* **Drafts the report** from the published MR-3 or MGT-8 template (a draft until a CS publishes it), with
  the observations where each form asks for them: MR-3 after "subject to the following observations",
  MGT-8 at the item each one is about.

The questions and the areas are this module's working papers, not statutory text. The report's words are
the template's.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError, ValidationError
from app.core.security import CurrentUser
from app.models.secretarial import (
    SecretarialAppointment,
    SecretarialAudit,
    SecretarialAuditCheck,
    SecretarialAuditObservation,
    SecretarialAuditor,
    SecretarialCapitalEvent,
    SecretarialCharge,
    SecretarialCircular,
    SecretarialComplianceItem,
    SecretarialEntity,
    SecretarialFiling,
    SecretarialMeeting,
    SecretarialMember,
    SecretarialPerson,
    SecretarialRelatedParty,
)
from app.models.secretarial.audit import CHECK_RESULTS, OBSERVATION_KINDS
from app.models.secretarial.capital import SecretarialS186Entry
from app.services.secretarial import applicability as applicability_engine
from app.services.audit import log_audit
from app.services.secretarial import blocks as block_lib
from app.services.secretarial import documents as document_service
from app.services.secretarial.common import enforce_entity_access, fy_period, get_entity, india_time, parse_fy, scope_entities

_DOCTYPE = "Secretarial Audit"

PACKS = {"mr3": "secretarial-audit-mr3", "mgt8": "annual-return-certificate-mgt8"}
RULE_CODES = {"mr3": "MR-3", "mgt8": "MGT-8"}
TITLES = {"mr3": "Secretarial Audit Report (MR-3)", "mgt8": "Certificate on the Annual Return (MGT-8)"}

HELD = ("held", "minutes_draft", "minutes_signed", "closed")
COMPLIED, NOT_COMPLIED, CANNOT_TELL, NOT_APPLICABLE, OPEN = CHECK_RESULTS

MR3_AREAS: dict[str, str] = {
    "board": "Board of Directors: constitution and changes",
    "meetings": "Meetings, notices and minutes",
    "filings": "Forms and returns",
    "registers": "Registers and records",
    "capital": "Securities, charges, loans and investments",
    "other_laws": "Laws in items (ii) to (vi) of the report",
    "standards": "Secretarial Standards",
    "systems": "Systems and processes",
}
# The certificate's own words, shortened: item A, then items 1 to 18 of part B (Form MGT-8).
MGT8_AREAS: dict[str, str] = {
    "A": "A. The annual return states the facts correctly and adequately",
    "B1": "1. Status under the Act",
    "B2": "2. Registers and records",
    "B3": "3. Forms and returns",
    "B4": "4. Meetings, notices, minutes and circular resolutions",
    "B5": "5. Closure of the register of members",
    "B6": "6. Advances and loans to directors (s.185)",
    "B7": "7. Contracts with related parties (s.188)",
    "B8": "8. Issue, allotment, transfer of securities; capital",
    "B9": "9. Rights kept in abeyance pending transfer",
    "B10": "10. Dividend; transfers to IEPF (s.125)",
    "B11": "11. Financial statements and the Board's report (s.134)",
    "B12": "12. Directors, KMP and their remuneration",
    "B13": "13. Auditors (s.139)",
    "B14": "14. Approvals from authorities",
    "B15": "15. Deposits",
    "B16": "16. Borrowings and charges",
    "B17": "17. Loans, guarantees, security and investments (s.186)",
    "B18": "18. Alteration of the memorandum or articles",
}
AREAS = {"mr3": MR3_AREAS, "mgt8": MGT8_AREAS}
KIND_LABELS = {
    "observation": "Observation",
    "qualification": "Qualification",
    "reservation": "Reservation",
    "adverse_remark": "Adverse remark",
}


@dataclass
class Check:
    code: str
    question: str
    law_ref: str | None
    result: str
    finding: str
    mr3: str | None = None
    mgt8: str | None = None
    evidence: list[dict[str, Any]] = field(default_factory=list)


# Questions the records were never going to answer. Each is put to the auditor as an open check.
_MANUAL: list[Check] = [
    Check("manual.annual_return", "Does the annual return (MGT-7 or MGT-7A) state the facts as at the close of the year correctly and adequately?",
          "s.92(2); Form MGT-8, A", OPEN, "Compare the return as filed with the registers at the year end.", mgt8="A"),
    Check("manual.closure", "Was the register of members or of other security holders closed during the year, and was notice given?",
          "s.91", OPEN, "The records do not hold closures of the register.", mgt8="B5"),
    Check("manual.abeyance", "Were rights to dividend, rights shares or bonus shares kept in abeyance pending registration of a transfer, as the Act requires?",
          "s.126", OPEN, "The records do not hold rights kept in abeyance.", mgt8="B9"),
    Check("manual.dividend", "Was any dividend declared or paid, and were unpaid or unclaimed amounts transferred to the IEPF as s.125 requires?",
          "s.123, s.124, s.125", OPEN, "Check the dividend register and the IEPF transfers.", mgt8="B10"),
    Check("manual.financial_statements", "Were the audited financial statements signed as s.134 requires, and is the Board's report as s.134(3), (4) and (5) require?",
          "s.134", OPEN, "Check the signed statements and the Board's report; the Board's report builder lists the s.134(3) items.", mgt8="B11"),
    Check("manual.remuneration", "Was the remuneration of directors and KMP within the Act, with the approvals it needs?",
          "s.197, s.198; Schedule V", OPEN, "The records do not hold remuneration.", mgt8="B12", mr3="board"),
    Check("manual.approvals", "Were the approvals needed from the Central Government, Tribunal, Regional Director, Registrar or a court obtained?",
          "Form MGT-8, item 14", OPEN, "The records do not hold approvals from authorities.", mgt8="B14"),
    Check("manual.moa_aoa", "Were the memorandum or articles altered during the year, with a special resolution and its filing?",
          "s.13, s.14", OPEN, "Check the general meeting minutes and the MGT-14 rows under forms and returns.", mgt8="B18"),
    Check("manual.s185", "Were any advances or loans given to directors or to persons, firms or companies referred to in s.185?",
          "s.185", OPEN, "Check the s.186 register and the loan ledgers for parties related to a director.", mgt8="B6", mr3="capital"),
    Check("manual.other_laws", "Has the company complied with the laws in items (ii) to (vi) of the report, so far as they apply to it?",
          "Form MR-3, items (ii) to (vi)", OPEN,
          "SCRA, the Depositories Act, FEMA (FDI, ODI and ECB), the SEBI regulations and the laws specifically applicable: "
          "list the last in the report's item (vi).", mr3="other_laws"),
    Check("manual.standards", "Were the Secretarial Standards SS-1 and SS-2 followed?",
          "s.118(10); SS-1, SS-2", OPEN, "The notice and minutes checks above cover their timing; check the rest of the standards.", mr3="standards"),
    Check("manual.dissent", "Were decisions carried by majority, with dissenting members' views captured in the minutes?",
          "Form MR-3", OPEN, "The minutes record dissents where they were entered; check the minute book.", mr3="meetings"),
    Check("manual.systems", "Are there adequate systems and processes, for the company's size and operations, to monitor and ensure compliance?",
          "Form MR-3", OPEN, "A judgement for the auditor.", mr3="systems"),
]


def _d(day: date | None) -> str:
    return day.strftime("%d %b %Y") if day else "—"


def _held_on(m: SecretarialMeeting) -> date | None:
    return india_time(m.held_at).date() if m.held_at else None


def _ev(kind: str, ref: Any, label: str, on: date | None = None) -> dict[str, Any]:
    return {"kind": kind, "id": str(ref) if ref is not None else None, "label": label, "date": on.isoformat() if on else None}


# --- The checks ---------------------------------------------------------------------------------


async def _meetings(db: AsyncSession, entity: SecretarialEntity, start: date, end: date) -> list[SecretarialMeeting]:
    rows = (
        await db.execute(
            select(SecretarialMeeting)
            .where(
                SecretarialMeeting.entity_id == entity.id,
                SecretarialMeeting.status.in_(HELD),
                SecretarialMeeting.held_at.is_not(None),
            )
            .order_by(SecretarialMeeting.held_at)
        )
    ).scalars().all()
    return list(rows)


def _meeting_label(m: SecretarialMeeting) -> str:
    kinds = {"board": "Board meeting", "committee": "Committee meeting", "agm": "AGM", "egm": "EGM", "partners": "Partners' meeting"}
    serial = f" no. {m.serial_no}" if m.serial_no else ""
    return f"{kinds.get(m.meeting_type, 'Meeting')}{serial} of {_d(_held_on(m))}"


def _board_count(entity: SecretarialEntity, board: list[SecretarialMeeting], before: SecretarialMeeting | None,
                 start: date, end: date, regime: str) -> Check:
    """s.173(1): four a year, no more than 120 days between two; s.173(5): one in each half of the
    calendar year, at least ninety days apart, for an OPC, a small or a dormant company."""
    dates = [d for d in (_held_on(m) for m in board) if d is not None]
    evidence = [_ev("meeting", m.id, _meeting_label(m), _held_on(m)) for m in board]
    if regime == "two":
        halves: list[tuple[date, date]] = []
        year = start.year
        while date(year, 1, 1) <= end:
            for h_start, h_end in ((date(year, 1, 1), date(year, 6, 30)), (date(year, 7, 1), date(year, 12, 31))):
                if h_end >= start and h_start <= end:
                    halves.append((h_start, h_end))
            year += 1
        problems, unsure = [], []
        for h_start, h_end in halves:
            inside = [d for d in dates if h_start <= d <= h_end]
            whole = h_start >= start and h_end <= end
            label = f"{_d(h_start)} to {_d(h_end)}"
            if not inside:
                (problems if whole else unsure).append(
                    f"no board meeting in the half-year {label}" + ("" if whole else " within this financial year; the rest of the half is in the adjoining year")
                )
        # "the gap between the two meetings is not less than ninety days": the two are one in each half of
        # the same calendar year, so the widest such pair is the one that counts.
        for year in sorted({d.year for d in dates}):
            first = [d for d in dates if d.year == year and d.month <= 6]
            second = [d for d in dates if d.year == year and d.month >= 7]
            if first and second and (max(second) - min(first)).days < 90:
                problems.append(f"only {(max(second) - min(first)).days} days between the meetings of "
                                f"{_d(min(first))} and {_d(max(second))}")
        result = NOT_COMPLIED if problems else (CANNOT_TELL if unsure else COMPLIED)
        finding = f"{len(dates)} board meeting(s) held in the year." + (" " + "; ".join(problems + unsure) + "." if problems or unsure else
                  " One in each half of the calendar year, at least ninety days apart.")
        return Check("board.count", "Were enough board meetings held, at the intervals the Act allows?",
                     "s.173(5) (one in each half of the calendar year, at least 90 days apart)", result, finding,
                     mr3="meetings", mgt8="B4", evidence=evidence)

    if regime == "opc_sole":
        return Check("board.count", "Were enough board meetings held, at the intervals the Act allows?",
                     "proviso to s.173(5); s.122(4)", NOT_APPLICABLE,
                     f"A One Person Company with one director: the proviso to s.173(5) takes it out of the meeting rule "
                     f"and s.174. Its decisions are resolutions entered in the minute book, signed and dated (s.122(4)); "
                     f"{len(dates)} are recorded for the year.",
                     mr3="meetings", mgt8="B4", evidence=evidence)
    if regime == "section8":
        return Check("board.count", "Were enough board meetings held, at the intervals the Act allows?",
                     "s.173(1), as modified for section 8 companies", CANNOT_TELL,
                     f"{len(dates)} board meeting(s) held in the year. A section 8 company has its own rule for board "
                     "meetings under the exemption notification of 5 June 2015; check the dates against it.",
                     mr3="meetings", mgt8="B4", evidence=evidence)
    problems = []
    if len(dates) < 4:
        problems.append(f"{len(dates)} board meeting(s) held; s.173(1) asks for at least four")
    previous = _held_on(before) if before else None
    chain = ([previous] if previous else []) + dates
    for a, b in zip(chain, chain[1:]):
        if (b - a).days > 120:
            problems.append(f"{(b - a).days} days between the meetings of {_d(a)} and {_d(b)}")
    if dates and (end - dates[-1]).days > 120:
        problems.append(f"{(end - dates[-1]).days} days from the last meeting ({_d(dates[-1])}) to the year end")
    if regime == "unknown":
        result = CANNOT_TELL
        finding = (f"{len(dates)} board meeting(s) held in the year. Whether the company is small (one meeting in each half "
                   "of the calendar year will do, s.173(5)) cannot be told: its paid-up capital or the preceding year's turnover is not entered."
                   + (" Against four a year: " + "; ".join(problems) + "." if problems else " Four or more were held, at most 120 days apart."))
    else:
        result = NOT_COMPLIED if problems else COMPLIED
        finding = f"{len(dates)} board meeting(s) held in the year." + (
            " " + "; ".join(problems) + "." if problems else " At least four, never more than 120 days apart.")
    if not previous and dates:
        finding += " No earlier meeting is recorded, so the gap before the first meeting of the year is not checked."
    return Check("board.count", "Were enough board meetings held, at the intervals the Act allows?",
                 "s.173(1) (four a year; not more than 120 days between two)", result, finding,
                 mr3="meetings", mgt8="B4", evidence=evidence)


def _notice(m: SecretarialMeeting) -> Check:
    held = _held_on(m)
    general = m.meeting_type in ("agm", "egm")
    law = "s.101(1) (21 clear days)" if general else "s.173(3) (7 days)"
    label = _meeting_label(m)
    if m.shorter_notice:
        why = ("the consent of the members the proviso to s.101(1) asks for" if general else
               "an independent director present, or the decisions ratified by one (proviso to s.173(3))")
        return Check(f"meeting.notice:{m.id}", f"{label}: was the notice given in time?", law, OPEN,
                     f"Held at shorter notice. Check for {why}.", mr3="meetings", mgt8="B4",
                     evidence=[_ev("meeting", m.id, label, held)])
    if m.notice_sent_on is None:
        return Check(f"meeting.notice:{m.id}", f"{label}: was the notice given in time?", law, CANNOT_TELL,
                     "The date the notice was sent is not recorded.", mr3="meetings", mgt8="B4",
                     evidence=[_ev("meeting", m.id, label, held)])
    late = m.notice_due_on is not None and m.notice_sent_on > m.notice_due_on
    finding = f"Notice sent on {_d(m.notice_sent_on)}" + (
        f", after the last day for it ({_d(m.notice_due_on)})." if late else
        (f", by the last day for it ({_d(m.notice_due_on)})." if m.notice_due_on else "."))
    return Check(f"meeting.notice:{m.id}", f"{label}: was the notice given in time?", law,
                 NOT_COMPLIED if late else (COMPLIED if m.notice_due_on else CANNOT_TELL), finding,
                 mr3="meetings", mgt8="B4", evidence=[_ev("meeting", m.id, label, held)])


def _quorum(m: SecretarialMeeting) -> Check:
    label = _meeting_label(m)
    law = "s.103" if m.meeting_type in ("agm", "egm") else "s.174"
    result = {True: COMPLIED, False: NOT_COMPLIED}.get(m.quorum_met, CANNOT_TELL)
    finding = {True: "Quorum recorded as present.", False: "Recorded as held without a quorum."}.get(
        m.quorum_met, "Whether a quorum was present is not recorded.")
    return Check(f"meeting.quorum:{m.id}", f"{label}: was a quorum present?", law, result, finding,
                 mr3="meetings", mgt8="B4", evidence=[_ev("meeting", m.id, label, _held_on(m))])


def _minutes(m: SecretarialMeeting, today: date) -> Check:
    label = _meeting_label(m)
    law = "s.118(1); SS-1 para 7.6 and SS-2 (signed within 30 days)"
    due = m.minutes_signed_due_on
    if m.minutes_signed_on:
        late = due is not None and m.minutes_signed_on > due
        result = NOT_COMPLIED if late else (COMPLIED if due else CANNOT_TELL)
        finding = f"Minutes signed on {_d(m.minutes_signed_on)}" + (
            f", after the last day ({_d(due)})." if late else (f", by the last day ({_d(due)})." if due else "."))
        if m.minutes_entry_no:
            finding += f" Entry no. {m.minutes_entry_no} in the minute book."
    elif due and due < today:
        result, finding = NOT_COMPLIED, f"Minutes not recorded as signed; they were due by {_d(due)}."
    else:
        result, finding = OPEN, "Minutes not yet signed" + (f"; due by {_d(due)}." if due else ".")
    return Check(f"meeting.minutes:{m.id}", f"{label}: were the minutes recorded and signed in time?", law, result, finding,
                 mr3="meetings", mgt8="B4", evidence=[_ev("meeting", m.id, label, _held_on(m))])


async def _circulars(db: AsyncSession, entity: SecretarialEntity, start: date, end: date,
                     board: list[SecretarialMeeting]) -> list[Check]:
    rows = (
        await db.execute(
            select(SecretarialCircular).where(
                SecretarialCircular.entity_id == entity.id,
                SecretarialCircular.status.in_(("passed", "ratified")),
                SecretarialCircular.decided_at.is_not(None),
            )
        )
    ).scalars().all()
    out = []
    for c in rows:
        decided = india_time(c.decided_at).date()
        if not start <= decided <= end:
            continue
        label = f"Circular resolution {c.reference_no or c.title} passed on {_d(decided)}"
        later = [m for m in board if (_held_on(m) or date.min) > decided]
        if c.ratified_on or c.ratified_meeting_id:
            result, finding = COMPLIED, f"Noted at the board meeting of {_d(c.ratified_on)}." if c.ratified_on else "Noted at a later board meeting."
        elif later:
            result, finding = NOT_COMPLIED, f"Not recorded as noted at the next board meeting ({_meeting_label(later[0])})."
        else:
            result, finding = OPEN, "No board meeting held since; it is to be noted at the next one."
        out.append(Check(f"circular:{c.id}", f"{label}: was it noted at the next board meeting and recorded in the minutes?",
                         "s.175(2)", result, finding, mr3="meetings", mgt8="B4",
                         evidence=[_ev("circular", c.id, label, decided)]))
    return out


async def _calendar(db: AsyncSession, entity: SecretarialEntity, start: date, end: date, today: date) -> list[Check]:
    """Every calendar row that fell due in the year. Two rows for one obligation (an MGT-14 raised by
    the minutes and another by an allotment, say) are listed as two: the auditor can mark one not
    applicable with a note."""
    rows = (
        await db.execute(
            select(SecretarialComplianceItem)
            .where(
                SecretarialComplianceItem.entity_id == entity.id,
                SecretarialComplianceItem.due_on >= start,
                SecretarialComplianceItem.due_on <= end,
                SecretarialComplianceItem.status != "not_applicable",
            )
            .order_by(SecretarialComplianceItem.due_on, SecretarialComplianceItem.title)
        )
    ).scalars().all()
    out = []
    for item in rows:
        name = item.form_code or item.rule_code.split(":")[0]
        label = f"{item.title} (due {_d(item.due_on)})"
        done_on = item.filed_on or item.completed_on
        evidence = [_ev("compliance_item", item.id, label, item.due_on)]
        if item.status == "waived":
            result, finding = NOT_APPLICABLE, f"Waived: {item.waived_reason or 'no reason recorded'}."
        elif item.status in ("filed", "completed"):
            if done_on is None:
                result, finding = CANNOT_TELL, f"Marked {item.status}, but the date is not recorded."
            elif done_on > item.due_on:
                result = NOT_COMPLIED
                finding = f"{'Filed' if item.status == 'filed' else 'Done'} on {_d(done_on)}, {(done_on - item.due_on).days} days late."
            else:
                result, finding = COMPLIED, f"{'Filed' if item.status == 'filed' else 'Done'} on {_d(done_on)}."
            if item.srn:
                finding += f" SRN {item.srn}."
                evidence.append(_ev("srn", None, item.srn, item.filed_on))
            elif item.status == "filed":
                finding += " No SRN recorded."
        elif item.due_on < today:
            result, finding = NOT_COMPLIED, f"Not recorded as filed or done; it was due on {_d(item.due_on)}."
        else:
            result, finding = OPEN, f"Not yet due ({_d(item.due_on)})."
        out.append(Check(f"item:{item.id}", f"{name}: {item.title}", item.act_section, result, finding,
                         mr3="filings", mgt8="B3", evidence=evidence))
    return out


async def _allotments(db: AsyncSession, entity: SecretarialEntity, start: date, end: date, today: date) -> list[Check]:
    events = (
        await db.execute(
            select(SecretarialCapitalEvent).where(
                SecretarialCapitalEvent.entity_id == entity.id,
                SecretarialCapitalEvent.status == "allotted",
                SecretarialCapitalEvent.allotted_on >= start,
                SecretarialCapitalEvent.allotted_on <= end,
            )
        )
    ).scalars().all()
    out = []
    for e in events:
        filing = await db.scalar(
            select(SecretarialFiling).where(
                or_(SecretarialFiling.id == e.filing_id, SecretarialFiling.capital_event_id == e.id),
                SecretarialFiling.form_code == "PAS-3",
            ).limit(1)
        )
        label = f"{e.title} (allotted {_d(e.allotted_on)})"
        evidence = [_ev("capital_event", e.id, label, e.allotted_on)]
        if filing is None:
            result, finding = CANNOT_TELL, "No return of allotment (PAS-3) is linked."
        else:
            evidence.append(_ev("filing", filing.id, f"PAS-3{' SRN ' + filing.srn if filing.srn else ''}", filing.filed_on))
            if filing.filed_on and filing.due_on and filing.filed_on > filing.due_on:
                result, finding = NOT_COMPLIED, f"PAS-3 filed on {_d(filing.filed_on)}, after the last day ({_d(filing.due_on)})."
            elif filing.filed_on:
                result, finding = COMPLIED, f"PAS-3 filed on {_d(filing.filed_on)}" + (f", SRN {filing.srn}." if filing.srn else ".")
            elif filing.due_on and filing.due_on < today:
                result, finding = NOT_COMPLIED, f"PAS-3 not recorded as filed; it was due on {_d(filing.due_on)}."
            else:
                result, finding = OPEN, "PAS-3 prepared, not yet filed" + (f"; due {_d(filing.due_on)}." if filing.due_on else ".")
        out.append(Check(f"allotment:{e.id}", f"{label}: was the return of allotment filed in time?",
                         "s.39(4); Rule 12 of the Companies (Prospectus and Allotment of Securities) Rules, 2014", result, finding,
                         mr3="capital", mgt8="B8", evidence=evidence))
    return out


async def _registers(db: AsyncSession, entity: SecretarialEntity, start: date, end: date) -> list[Check]:
    out = []
    members = (
        await db.execute(
            select(SecretarialMember.id, SecretarialMember.member_name, SecretarialMember.holding_as_on).where(
                SecretarialMember.entity_id == entity.id, SecretarialMember.shares_held > 0
            )
        )
    ).all()
    out.append(Check(
        "register.members", "Is the register of members kept, with its entries made in time?", "s.88(1)(a)",
        OPEN if members else CANNOT_TELL,
        f"{len(members)} member(s) with shares on the register. Whether each entry was made in time is for the auditor."
        if members else "The register of members holds no entries.",
        mr3="registers", mgt8="B2",
        evidence=[_ev("member", m.id, m.member_name, m.holding_as_on) for m in members[:20]],
    ))
    directors = (
        await db.execute(
            select(SecretarialAppointment.id, SecretarialPerson.full_name, SecretarialAppointment.appointed_on)
            .join(SecretarialPerson, SecretarialPerson.id == SecretarialAppointment.person_id)
            .where(
                SecretarialAppointment.entity_id == entity.id,
                SecretarialAppointment.role_type.in_(("director", "kmp", "secretary")),
                or_(SecretarialAppointment.appointed_on.is_(None), SecretarialAppointment.appointed_on <= end),
                or_(SecretarialAppointment.ceased_on.is_(None), SecretarialAppointment.ceased_on >= start),
            )
        )
    ).all()
    out.append(Check(
        "register.directors", "Is the register of directors and key managerial personnel kept?", "s.170(1)",
        OPEN if directors else CANNOT_TELL,
        f"{len(directors)} director or KMP appointment(s) recorded for the year." if directors else
        "No director or KMP is recorded for the year.",
        mr3="registers", mgt8="B2",
        evidence=[_ev("appointment", a.id, a.full_name, a.appointed_on) for a in directors[:20]],
    ))
    return out


async def _board(db: AsyncSession, entity: SecretarialEntity, start: date, end: date) -> list[Check]:
    rows = (
        await db.execute(
            select(SecretarialAppointment, SecretarialPerson.full_name)
            .join(SecretarialPerson, SecretarialPerson.id == SecretarialAppointment.person_id)
            .where(SecretarialAppointment.entity_id == entity.id, SecretarialAppointment.role_type == "director")
        )
    ).all()
    at_end = [(a, n) for a, n in rows if (a.appointed_on is None or a.appointed_on <= end) and (a.ceased_on is None or a.ceased_on > end)]
    minimum = {"opc": 1, "private": 2, "public": 3}.get(entity.entity_class or "")
    out = []
    if minimum is None:
        size = Check("board.size", "Did the Board have the minimum number of directors?", "s.149(1)(a)", CANNOT_TELL,
                     f"{len(at_end)} director(s) in office at the year end. The minimum depends on whether the company is "
                     f"public or private, which its class ({entity.entity_class or 'not recorded'}) does not settle.",
                     mr3="board", mgt8="B12")
    else:
        short = len(at_end) < minimum
        size = Check("board.size", "Did the Board have the minimum number of directors?", "s.149(1)(a)",
                     NOT_COMPLIED if short else COMPLIED,
                     f"{len(at_end)} director(s) in office at the year end; the minimum for a "
                     f"{'One Person Company' if entity.entity_class == 'opc' else entity.entity_class + ' company'} is {minimum}.",
                     mr3="board", mgt8="B12")
    size.evidence = [_ev("appointment", a.id, n, a.appointed_on) for a, n in at_end]
    out.append(size)

    changes = [(a, n) for a, n in rows if (a.appointed_on and start <= a.appointed_on <= end) or (a.ceased_on and start <= a.ceased_on <= end)]
    if changes:
        lines = []
        for a, n in changes:
            if a.appointed_on and start <= a.appointed_on <= end:
                lines.append(f"{n} appointed on {_d(a.appointed_on)}")
            if a.ceased_on and start <= a.ceased_on <= end:
                lines.append(f"{n} ceased on {_d(a.ceased_on)}")
        out.append(Check("board.changes", "Were the changes in the Board made as the Act requires, with their filings?",
                         "s.152, s.161, s.168, s.170(2)", OPEN,
                         "; ".join(lines) + ". Their DIR-12 rows are under forms and returns; check the resolutions and consents.",
                         mr3="board", mgt8="B12",
                         evidence=[_ev("appointment", a.id, n, a.appointed_on or a.ceased_on) for a, n in changes]))
    else:
        out.append(Check("board.changes", "Were the changes in the Board made as the Act requires, with their filings?",
                         "s.152, s.161, s.168, s.170(2)", NOT_APPLICABLE, "No director was appointed or ceased during the year.",
                         mr3="board", mgt8="B12"))
    return out


async def _auditors(db: AsyncSession, entity: SecretarialEntity, start: date, end: date) -> Check:
    rows = (
        await db.execute(
            select(SecretarialAuditor).where(
                SecretarialAuditor.entity_id == entity.id,
                or_(SecretarialAuditor.appointed_on.is_(None), SecretarialAuditor.appointed_on <= end),
                or_(SecretarialAuditor.ceased_on.is_(None), SecretarialAuditor.ceased_on >= start),
            )
        )
    ).scalars().all()
    if not rows:
        return Check("auditors", "Was a statutory auditor in office, appointed as s.139 requires?", "s.139", CANNOT_TELL,
                     "No auditor is recorded in office during the year.", mgt8="B13")
    lines = []
    for a in rows:
        line = f"{a.firm_name}" + (f", appointed {_d(a.appointed_on)}" if a.appointed_on else "")
        if a.term_from_fy or a.term_to_fy:
            line += f", term {a.term_from_fy or '?'} to {a.term_to_fy or '?'}"
        if a.adt1_filed_on:
            line += f", ADT-1 filed {_d(a.adt1_filed_on)}"
        lines.append(line)
    return Check("auditors", "Was a statutory auditor in office, appointed as s.139 requires?", "s.139", OPEN,
                 "; ".join(lines) + ". Check the appointing resolution and the ADT-1 row under forms and returns.",
                 mgt8="B13", evidence=[_ev("auditor", a.id, a.firm_name, a.appointed_on) for a in rows])


async def _charges(db: AsyncSession, entity: SecretarialEntity, start: date, end: date) -> Check:
    rows = (
        await db.execute(select(SecretarialCharge).where(SecretarialCharge.entity_id == entity.id))
    ).scalars().all()
    moved = []
    for c in rows:
        for what, on in (("created", c.created_on), ("modified", c.modified_on), ("satisfied", c.satisfied_on)):
            if on and start <= on <= end:
                moved.append((c, what, on))
    if not moved:
        return Check("charges", "Were charges created, modified or satisfied during the year registered in time?",
                     "s.77, s.78, s.79, s.82", NOT_APPLICABLE, "No charge was created, modified or satisfied during the year.",
                     mr3="capital", mgt8="B16")
    no_srn = [f"{c.holder_name} ({what} {_d(on)})" for c, what, on in moved if not c.srn]
    finding = "; ".join(f"{c.holder_name}: {what} {_d(on)}" for c, what, on in moved) + "."
    if no_srn:
        finding += " No SRN recorded for " + ", ".join(no_srn) + "."
    finding += " The CHG-1 and CHG-4 rows are under forms and returns."
    return Check("charges", "Were charges created, modified or satisfied during the year registered in time?",
                 "s.77, s.78, s.79, s.82", CANNOT_TELL if no_srn else OPEN, finding, mr3="capital", mgt8="B16",
                 evidence=[_ev("charge", c.id, f"{c.holder_name}: {what}", on) for c, what, on in moved])


async def _s186(db: AsyncSession, entity: SecretarialEntity, start: date, end: date) -> list[Check]:
    rows = (
        await db.execute(
            select(SecretarialS186Entry).where(
                SecretarialS186Entry.entity_id == entity.id,
                SecretarialS186Entry.made_on >= start,
                SecretarialS186Entry.made_on <= end,
            ).order_by(SecretarialS186Entry.made_on)
        )
    ).scalars().all()
    out = []
    for e in rows:
        label = f"{e.entry_type.capitalize()} to {e.party_name} of {e.amount:,.2f} on {_d(e.made_on)}"
        verdict = (e.limit_check or {}).get("verdict")
        problems = []
        if not e.board_meeting_id:
            problems.append("no board meeting is linked; s.186(5) needs a resolution passed at a board meeting with the consent of all directors present")
        if verdict in (None, "unknown"):
            problems.append("the s.186(2) ceiling could not be worked out when it was entered")
        if verdict == "exempt":
            finding, result = "Entered as exempt from s.186.", OPEN
        elif problems:
            finding, result = "; ".join(problems).capitalize() + ".", CANNOT_TELL
        else:
            finding = "Approved at a linked board meeting; " + ("within the s.186(2) ceiling." if verdict == "within" else
                                                               "within the amount a special resolution under s.186(3) approves.")
            result = COMPLIED
        out.append(Check(f"s186:{e.id}", f"{label}: was it within s.186 and approved as it requires?", "s.186(2), (3), (5)",
                         result, finding, mr3="capital", mgt8="B17", evidence=[_ev("s186", e.id, label, e.made_on)]))
    if not rows:
        out.append(Check("s186.none", "Were loans, guarantees, security or investments under s.186 made within its limits?",
                         "s.186", OPEN, "No s.186 entry is recorded for the year. Check the books for any that were not entered.",
                         mr3="capital", mgt8="B17"))
    return out


async def _related_parties(db: AsyncSession, entity: SecretarialEntity, end: date) -> Check:
    count = await db.scalar(
        select(func.count()).select_from(SecretarialRelatedParty).where(
            SecretarialRelatedParty.entity_id == entity.id,
            or_(SecretarialRelatedParty.valid_from.is_(None), SecretarialRelatedParty.valid_from <= end),
        )
    ) or 0
    return Check("related_parties", "Were contracts and arrangements with related parties made as s.188 requires?",
                 "s.188; s.189", OPEN,
                 (f"{count} related part{'y' if count == 1 else 'ies'} recorded. Check the contracts with them, the approvals and AOC-2."
                  if count else "No related party is recorded; check whether the register under s.189 is complete."),
                 mgt8="B7", mr3="capital")


def _deposits(facts: dict[str, Any], fy: str) -> Check:
    value = facts.get("deposits")
    if value is None:
        return Check("deposits", "Were deposits accepted, renewed or repaid as the Act requires?", "s.73 to s.76", CANNOT_TELL,
                     f"Deposits are not entered in the financial figures for {fy}.", mr3="capital", mgt8="B15")
    if Decimal(str(value)) == 0:
        return Check("deposits", "Were deposits accepted, renewed or repaid as the Act requires?", "s.73 to s.76", COMPLIED,
                     f"Nil deposits in the financial figures for {fy}.", mr3="capital", mgt8="B15")
    return Check("deposits", "Were deposits accepted, renewed or repaid as the Act requires?", "s.73 to s.76", OPEN,
                 f"Deposits of {Decimal(str(value)):,.2f} in the financial figures for {fy}: check them against s.73 to s.76 and the DPT-3 rows.",
                 mr3="capital", mgt8="B15")


def _status(entity: SecretarialEntity) -> Check:
    words = {"private": "a private company", "public": "a public company", "opc": "a One Person Company",
             "section8": "a section 8 company", "nidhi": "a Nidhi company"}
    described = words.get(entity.entity_class or "", f"a company of class '{entity.entity_class}'")
    return Check("status", "Was the company's status under the Act as the annual return states?", "Form MGT-8, item 1", OPEN,
                 f"Recorded as {described}" + (", listed" if entity.is_listed else "") +
                 (f"; CIN {entity.cin}." if entity.cin else "; no CIN recorded."),
                 mgt8="B1")


async def _regime(db: AsyncSession, entity: SecretarialEntity, fy: str) -> tuple[str, dict[str, Any]]:
    """Four board meetings a year, or one in each half (s.173(5)); and the year's figures."""
    from app.services.secretarial import compliance as compliance_service

    view = await compliance_service.year_view(db, entity, fy)
    if entity.entity_class == "opc":
        return "two", view.facts
    if entity.entity_class == "section8":
        return "section8", view.facts
    # BOARD-MEETINGS-4 is the rule that says "cannot tell" when the size figures are missing;
    # BOARD-MEETINGS-2 shows four meetings in that case.
    verdict = compliance_service.size_verdict(
        "BOARD-MEETINGS-4", entity, view.facts, view.in_group, period_end=view.period_end,
        prev_facts=view.prev_facts, first_year=view.first_year,
    )
    V = applicability_engine.Verdict
    if verdict is None:
        return "four", view.facts
    return {V.APPLIES: "four", V.NOT_APPLICABLE: "two"}.get(verdict[0], "unknown"), view.facts


async def _directors_at(db: AsyncSession, entity: SecretarialEntity, on: date) -> int:
    return await db.scalar(
        select(func.count()).select_from(SecretarialAppointment).where(
            SecretarialAppointment.entity_id == entity.id,
            SecretarialAppointment.role_type == "director",
            or_(SecretarialAppointment.appointed_on.is_(None), SecretarialAppointment.appointed_on <= on),
            or_(SecretarialAppointment.ceased_on.is_(None), SecretarialAppointment.ceased_on > on),
        )
    ) or 0


async def collect(db: AsyncSession, entity: SecretarialEntity, fy: str, kind: str, *, today: date | None = None) -> list[Check]:
    """Every check for this kind of audit, in the order the report reads."""
    today = today or date.today()
    start, end = fy_period(fy, entity.fy_end_mmdd)
    meetings = await _meetings(db, entity, start, end)
    in_year = [m for m in meetings if start <= (_held_on(m) or date.min) <= end]
    board = [m for m in in_year if m.meeting_type == "board"]
    before = next((m for m in reversed(meetings) if m.meeting_type == "board" and (_held_on(m) or date.max) < start), None)
    regime, facts = await _regime(db, entity, fy)
    if entity.entity_class == "opc" and await _directors_at(db, entity, end) <= 1:
        regime = "opc_sole"

    checks: list[Check] = [_status(entity)]
    checks += await _registers(db, entity, start, end)
    checks += await _board(db, entity, start, end)
    checks.append(_board_count(entity, board, before, start, end, regime))
    for m in in_year:
        if m.meeting_type not in ("board", "agm", "egm", "committee"):
            continue
        # A sole director's decisions are resolutions entered in the minute book (s.122(4)): no notice
        # to give, and s.174 does not apply (proviso to s.173(5)).
        sole = regime == "opc_sole" and m.meeting_type == "board"
        if not sole:
            checks.append(_notice(m))
            if m.meeting_type != "committee":
                checks.append(_quorum(m))
        checks.append(_minutes(m, today))
    checks += await _circulars(db, entity, start, end, board)
    checks += await _calendar(db, entity, start, end, today)
    checks += await _allotments(db, entity, start, end, today)
    checks.append(await _charges(db, entity, start, end))
    checks += await _s186(db, entity, start, end)
    checks.append(await _related_parties(db, entity, end))
    checks.append(_deposits(facts or {}, fy))
    checks.append(await _auditors(db, entity, start, end))
    checks += [Check(**{**c.__dict__, "evidence": []}) for c in _MANUAL]

    area_attr = "mr3" if kind == "mr3" else "mgt8"
    kept = [c for c in checks if getattr(c, area_attr)]
    order = list(AREAS[kind])
    kept.sort(key=lambda c: order.index(getattr(c, area_attr)))
    return kept


# --- The audit ----------------------------------------------------------------------------------


async def _audit(db: AsyncSession, audit_id: uuid.UUID, company_id: uuid.UUID) -> SecretarialAudit:
    row = await db.get(SecretarialAudit, audit_id)
    if row is None or row.company_id != company_id:
        raise NotFoundError("Audit not found")
    await enforce_entity_access(db, row.entity_id, company_id, "Audit")
    return row


async def applicability(db: AsyncSession, entity: SecretarialEntity, fy: str, kind: str) -> dict[str, Any]:
    """Whether the law requires this audit of the company for the year: r.9(1) for MR-3, r.11(2) for MGT-8."""
    from app.services.secretarial import compliance as compliance_service

    view = await compliance_service.year_view(db, entity, fy)
    verdict = compliance_service.size_verdict(
        RULE_CODES[kind], entity, view.facts, view.in_group, period_end=view.period_end,
        prev_facts=view.prev_facts, first_year=view.first_year,
    )
    if verdict is None:
        return {"verdict": "unknown", "reasons": ["the size tests do not decide this company"]}
    return {"verdict": verdict[0], "reasons": verdict[1]}


async def create(db: AsyncSession, user: CurrentUser, *, entity_id: uuid.UUID, fy: str, kind: str, **values: Any) -> SecretarialAudit:
    assert user.company_id is not None
    if kind not in PACKS:
        raise ValidationError("An audit is an MR-3 secretarial audit or an MGT-8 certificate", field="kind")
    parse_fy(fy)
    entity = await get_entity(db, entity_id, user.company_id)
    if entity.kind != "company":
        raise ValidationError("MR-3 and MGT-8 are for companies", field="entity_id")
    existing = await db.scalar(
        select(SecretarialAudit).where(
            SecretarialAudit.entity_id == entity.id, SecretarialAudit.fy == fy, SecretarialAudit.kind == kind
        )
    )
    if existing is not None:
        raise ValidationError(f"There is already a {TITLES[kind]} for {fy}; open it instead", field="fy")
    audit = SecretarialAudit(
        company_id=user.company_id, entity_id=entity.id, fy=fy, kind=kind, status="in_progress",
        is_firm=bool(values.get("is_firm")), owner=user.id, modified_by=user.id,
        **{k: v for k, v in values.items() if k in EDITABLE and k != "is_firm" and v is not None},
    )
    db.add(audit)
    await db.flush()
    await build(db, user, audit)
    await log_audit(db, doctype=_DOCTYPE, document_id=audit.id, action="INSERT", user_id=user.id,
                    company_id=user.company_id, data_after={"entity_id": str(entity.id), "fy": fy, "kind": kind})
    return audit


EDITABLE = ("auditor_name", "is_firm", "membership_no", "cp_no", "udin", "place", "report_date",
            "other_laws", "stock_exchanges", "specific_events", "notes")


async def update(db: AsyncSession, user: CurrentUser, audit_id: uuid.UUID, values: dict[str, Any]) -> SecretarialAudit:
    assert user.company_id is not None
    audit = await _audit(db, audit_id, user.company_id)
    for key, value in values.items():
        if key in EDITABLE:
            setattr(audit, key, value)
    if "status" in values:
        if values["status"] not in ("in_progress", "reported", "cancelled"):
            raise ValidationError("Not an audit status", field="status")
        audit.status = values["status"]
    audit.modified_by = user.id
    await db.flush()
    return audit


async def build(db: AsyncSession, user: CurrentUser, audit: SecretarialAudit, *, today: date | None = None) -> dict[str, int]:
    """(Re)build the checks from the records, keeping what the auditor said."""
    entity = await db.get(SecretarialEntity, audit.entity_id)
    assert entity is not None
    fresh = await collect(db, entity, audit.fy, audit.kind, today=today)
    area_attr = "mr3" if audit.kind == "mr3" else "mgt8"
    existing = {
        c.code: c
        for c in (await db.execute(select(SecretarialAuditCheck).where(SecretarialAuditCheck.audit_id == audit.id))).scalars()
    }
    added = refreshed = dropped = 0
    seen = set()
    for seq, c in enumerate(fresh, start=1):
        seen.add(c.code)
        row = existing.get(c.code)
        if row is None:
            row = SecretarialAuditCheck(company_id=audit.company_id, audit_id=audit.id, code=c.code, owner=user.id)
            db.add(row)
            added += 1
        else:
            refreshed += 1
        row.seq = seq
        row.area = getattr(c, area_attr)
        row.question = c.question
        row.law_ref = c.law_ref
        row.records_result = c.result
        row.finding = c.finding
        row.evidence = c.evidence
        row.in_records = True
        row.modified_by = user.id
    tail = len(fresh)
    for code, row in existing.items():
        if code in seen:
            continue
        linked = await db.scalar(
            select(SecretarialAuditObservation.id).where(SecretarialAuditObservation.check_id == row.id).limit(1)
        )
        if row.result is None and not row.auditor_note and not linked:
            await db.delete(row)
            dropped += 1
        else:
            tail += 1
            row.seq = tail
            row.in_records = False
    audit.built_at = datetime.now(UTC)
    await db.flush()
    return {"added": added, "refreshed": refreshed, "dropped": dropped}


async def rebuild(db: AsyncSession, user: CurrentUser, audit_id: uuid.UUID) -> dict[str, int]:
    assert user.company_id is not None
    audit = await _audit(db, audit_id, user.company_id)
    return await build(db, user, audit)


async def review_check(db: AsyncSession, user: CurrentUser, audit_id: uuid.UUID, check_id: uuid.UUID, *,
                       result: str | None, note: str | None) -> SecretarialAuditCheck:
    assert user.company_id is not None
    audit = await _audit(db, audit_id, user.company_id)
    row = await db.get(SecretarialAuditCheck, check_id)
    if row is None or row.audit_id != audit.id:
        raise NotFoundError("Check not found")
    if result is not None and result not in CHECK_RESULTS:
        raise ValidationError("Not a verdict", field="result")
    if result in (NOT_COMPLIED, CANNOT_TELL) and not (note or row.auditor_note or row.finding):
        raise ValidationError("Say why", field="note")
    row.result = result
    row.auditor_note = note
    row.reviewed_at = datetime.now(UTC)
    row.reviewed_by = user.id
    row.modified_by = user.id
    await db.flush()
    return row


async def _next_seq(db: AsyncSession, audit_id: uuid.UUID) -> int:
    last = await db.scalar(
        select(func.max(SecretarialAuditObservation.seq)).where(SecretarialAuditObservation.audit_id == audit_id)
    )
    return (last or 0) + 1


async def add_observation(db: AsyncSession, user: CurrentUser, audit_id: uuid.UUID, values: dict[str, Any]) -> SecretarialAuditObservation:
    """An observation for the report. From a check, it takes the check's area, finding and law unless given."""
    assert user.company_id is not None
    audit = await _audit(db, audit_id, user.company_id)
    check = None
    if values.get("check_id"):
        check = await db.get(SecretarialAuditCheck, values["check_id"])
        if check is None or check.audit_id != audit.id:
            raise NotFoundError("Check not found")
    area = values.get("area") or (check.area if check else None)
    if area not in AREAS[audit.kind]:
        raise ValidationError(f"Not an area of the {RULE_CODES[audit.kind]}: {area}", field="area")
    kind = values.get("kind") or "observation"
    if kind not in OBSERVATION_KINDS:
        raise ValidationError("Not a kind of observation", field="kind")
    body = (values.get("body") or (check.auditor_note or check.finding if check else "") or "").strip()
    if not body:
        raise ValidationError("Write the observation", field="body")
    row = SecretarialAuditObservation(
        company_id=audit.company_id, audit_id=audit.id, check_id=check.id if check else None,
        seq=await _next_seq(db, audit.id), area=area, kind=kind, body=body,
        law_ref=values.get("law_ref") or (check.law_ref if check else None),
        management_response=values.get("management_response"),
        include_in_report=values.get("include_in_report", True),
        owner=user.id, modified_by=user.id,
    )
    db.add(row)
    await db.flush()
    return row


async def update_observation(db: AsyncSession, user: CurrentUser, audit_id: uuid.UUID, observation_id: uuid.UUID,
                             values: dict[str, Any]) -> SecretarialAuditObservation:
    assert user.company_id is not None
    audit = await _audit(db, audit_id, user.company_id)
    row = await db.get(SecretarialAuditObservation, observation_id)
    if row is None or row.audit_id != audit.id:
        raise NotFoundError("Observation not found")
    if "area" in values and values["area"] not in AREAS[audit.kind]:
        raise ValidationError(f"Not an area of the {RULE_CODES[audit.kind]}", field="area")
    if "kind" in values and values["kind"] not in OBSERVATION_KINDS:
        raise ValidationError("Not a kind of observation", field="kind")
    if "body" in values and not (values["body"] or "").strip():
        raise ValidationError("Write the observation", field="body")
    for key in ("area", "kind", "body", "law_ref", "management_response", "include_in_report"):
        if key in values:
            setattr(row, key, values[key])
    row.modified_by = user.id
    await db.flush()
    return row


async def delete_observation(db: AsyncSession, user: CurrentUser, audit_id: uuid.UUID, observation_id: uuid.UUID) -> None:
    assert user.company_id is not None
    audit = await _audit(db, audit_id, user.company_id)
    row = await db.get(SecretarialAuditObservation, observation_id)
    if row is None or row.audit_id != audit.id:
        raise NotFoundError("Observation not found")
    await db.delete(row)
    await db.flush()


def _check_out(c: SecretarialAuditCheck) -> dict[str, Any]:
    return {
        "id": c.id, "seq": c.seq, "code": c.code, "area": c.area, "question": c.question, "law_ref": c.law_ref,
        "records_result": c.records_result, "finding": c.finding, "evidence": c.evidence, "in_records": c.in_records,
        "result": c.result, "effective_result": c.result or c.records_result, "auditor_note": c.auditor_note,
        "reviewed_at": c.reviewed_at,
    }


def _observation_out(o: SecretarialAuditObservation) -> dict[str, Any]:
    return {
        "id": o.id, "seq": o.seq, "check_id": o.check_id, "area": o.area, "kind": o.kind, "body": o.body,
        "law_ref": o.law_ref, "management_response": o.management_response, "include_in_report": o.include_in_report,
    }


def _audit_out(a: SecretarialAudit, entity_name: str | None) -> dict[str, Any]:
    return {
        "id": a.id, "entity_id": a.entity_id, "entity_name": entity_name, "fy": a.fy, "kind": a.kind,
        "title": TITLES[a.kind], "status": a.status, "auditor_name": a.auditor_name, "is_firm": a.is_firm,
        "membership_no": a.membership_no, "cp_no": a.cp_no, "udin": a.udin, "place": a.place,
        "report_date": a.report_date, "other_laws": a.other_laws, "stock_exchanges": a.stock_exchanges,
        "specific_events": a.specific_events, "built_at": a.built_at, "document_id": a.document_id, "notes": a.notes,
    }


async def detail(db: AsyncSession, company_id: uuid.UUID, audit_id: uuid.UUID) -> dict[str, Any]:
    audit = await _audit(db, audit_id, company_id)
    entity = await db.get(SecretarialEntity, audit.entity_id)
    checks = (
        await db.execute(select(SecretarialAuditCheck).where(SecretarialAuditCheck.audit_id == audit.id).order_by(SecretarialAuditCheck.seq))
    ).scalars().all()
    observations = (
        await db.execute(
            select(SecretarialAuditObservation).where(SecretarialAuditObservation.audit_id == audit.id).order_by(SecretarialAuditObservation.seq)
        )
    ).scalars().all()
    counts = {r: 0 for r in CHECK_RESULTS}
    for c in checks:
        counts[c.result or c.records_result] += 1
    unreviewed = sum(1 for c in checks if c.result is None and c.records_result in (NOT_COMPLIED, CANNOT_TELL, OPEN))
    return {
        **_audit_out(audit, entity.entity_name if entity else None),
        "areas": [{"code": k, "label": v} for k, v in AREAS[audit.kind].items()],
        "applicability": await applicability(db, entity, audit.fy, audit.kind) if entity else None,
        "counts": counts,
        "awaiting_auditor": unreviewed,
        "checks": [_check_out(c) for c in checks],
        "observations": [_observation_out(o) for o in observations],
        "template": await _template_state(db, company_id, audit.kind),
    }


async def list_audits(db: AsyncSession, company_id: uuid.UUID, *, entity_id: uuid.UUID | None = None) -> list[dict[str, Any]]:
    stmt = (
        select(SecretarialAudit, SecretarialEntity.entity_name)
        .join(SecretarialEntity, SecretarialEntity.id == SecretarialAudit.entity_id)
        .where(SecretarialAudit.company_id == company_id)
    )
    stmt = await scope_entities(db, stmt, SecretarialAudit.entity_id, company_id)
    if entity_id:
        stmt = stmt.where(SecretarialAudit.entity_id == entity_id)
    rows = (await db.execute(stmt.order_by(SecretarialAudit.fy.desc(), SecretarialAudit.kind))).all()
    return [_audit_out(a, name) for a, name in rows]


# --- The draft report ---------------------------------------------------------------------------


async def _template_state(db: AsyncSession, company_id: uuid.UUID, kind: str) -> dict[str, Any]:
    try:
        pack = await document_service.get_usable_pack(db, company_id, PACKS[kind])
    except Exception as exc:  # NotFoundError, or the "not yet published" ValidationError
        return {"usable": False, "version": None, "reason": getattr(exc, "message", None) or str(exc)}
    return {"usable": True, "version": pack.version, "reason": None}


def _voice(is_firm: bool) -> dict[str, str]:
    return {"we_cap": "We", "we": "we", "our": "our", "us": "us"} if is_firm else {"we_cap": "I", "we": "I", "our": "my", "us": "me"}


def _fy_end_text(entity: SecretarialEntity, fy: str) -> str:
    _, end = fy_period(fy, entity.fy_end_mmdd)
    return end.strftime("%d %B %Y").lstrip("0")


async def generate(db: AsyncSession, user: CurrentUser, audit_id: uuid.UUID) -> tuple[Any, list[str]]:
    """Draft the report from the published template. Returns the document and the blanks left in it.

    A value the auditor has not filled in is left out, so the document engine prints it as [name] and
    refuses to issue the document until it is filled; the answer names each one. The observations
    marked for the report go where the form asks for them."""
    assert user.company_id is not None
    audit = await _audit(db, audit_id, user.company_id)
    entity = await get_entity(db, audit.entity_id, user.company_id)
    pack = await document_service.get_usable_pack(db, user.company_id, PACKS[audit.kind])

    wanted = {"auditor_name": "Name of the signatory", "cp_no": "C.P. No.", "udin": "UDIN",
              "place": "Place", "report_date": "Date"}
    if audit.kind == "mr3":
        wanted.update({"membership_no": "ACS/FCS No.", "other_laws": "Other laws (item (vi))",
                       "specific_events": "Specific events during the audit period"})
        if entity.is_listed:
            wanted["stock_exchanges"] = "Stock exchange(s)"
    missing = [label for name, label in wanted.items() if not getattr(audit, name)]
    values: dict[str, Any] = {
        "fy_end_text": _fy_end_text(entity, audit.fy),
        **{name: getattr(audit, name) for name in EDITABLE if name in wanted and getattr(audit, name)},
        **_voice(audit.is_firm),
    }
    if audit.report_date:
        values["report_date"] = audit.report_date.strftime("%d %B %Y").lstrip("0")
    if audit.kind == "mr3" and not entity.is_listed and not audit.stock_exchanges:
        values["stock_exchanges"] = "no"
    observations = (
        await db.execute(
            select(SecretarialAuditObservation)
            .where(SecretarialAuditObservation.audit_id == audit.id, SecretarialAuditObservation.include_in_report.is_(True))
            .order_by(SecretarialAuditObservation.seq)
        )
    ).scalars().all()

    def para(o: SecretarialAuditObservation, n: int | None = None) -> dict[str, Any]:
        lead = f"{n}. " if n is not None else ""
        kind = "" if o.kind == "observation" else f"{KIND_LABELS[o.kind]}: "
        law = f" ({o.law_ref})" if o.law_ref else ""
        return {"type": "paragraph", "text": f"{lead}{kind}{o.body}{law}"}

    context = await document_service.build_context(db, entity, values)
    body: list[dict[str, Any]] = []
    annex: list[dict[str, Any]] = []
    if audit.kind == "mr3":
        if observations:
            body = [para(o, n) for n, o in enumerate(observations, start=1)]
            annex = [
                {"type": "page_break"},
                {"type": "heading", "level": 3, "text": "Annexure: para-wise details of the audit findings"},
                {"type": "table", "columns": ["No.", "Area", "Finding", "Provision"],
                 "rows": [[str(n), MR3_AREAS.get(o.area, o.area), f"{KIND_LABELS[o.kind]}: {o.body}", o.law_ref or ""]
                          for n, o in enumerate(observations, start=1)]},
            ]
        else:
            body = [{"type": "paragraph", "text": "Nil."}]
    else:
        by_area: dict[str, list[SecretarialAuditObservation]] = {}
        for o in observations:
            by_area.setdefault(o.area, []).append(o)
        # Item A is in the letter above the slot; its remarks follow it, then part B opens.
        body += [para(o) for o in by_area.get("A", [])]
        body += block_lib.resolve(block_lib.validate_tree(pack.fragments["part_b"], where=f"{pack.code}.part_b"), context)
        for i in range(1, 19):
            body += block_lib.resolve(block_lib.validate_tree(pack.fragments[f"item_{i}"], where=f"{pack.code}.item_{i}"), context)
            body += [para(o) for o in by_area.get(f"B{i}", [])]

    doc = await document_service.generate(
        db,
        user,
        entity_id=entity.id,
        pack_code=PACKS[audit.kind],
        fragment="letter",
        form_data={**values, "secretarial_audit": {"audit_id": str(audit.id), "kind": audit.kind, "fy": audit.fy}},
        extra_blocks=body,
        annex_blocks=annex,
        title=f"{TITLES[audit.kind]} for FY {audit.fy}",
        source_doctype=_DOCTYPE,
        source_id=audit.id,
        document_date=audit.report_date,
        commit=False,
    )
    audit.document_id = doc.id
    audit.modified_by = user.id
    await db.flush()
    return doc, missing
