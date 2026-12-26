"""The annual filing review sheet.

Every year-end the same facts are needed four times over: the Board's report, the AGM
notice, MGT-7 and AOC-4. Pulled from four places, they disagree. This gathers them once,
for one entity and one financial year, from the records already kept here, and lays them
out so a Company Secretary can check them before drafting anything.

It is a *reading* of existing records, never a store of its own: nothing here can drift
from the registers because nothing here is saved. It also says what looks wrong
(``checks``) rather than quietly printing a gap.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.secretarial import (
    SecretarialAppointment,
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
    SecretarialShareTransferDetail,
)
from app.services.secretarial import compliance as compliance_service
from app.services.secretarial import financial_facts
from app.services.secretarial.common import fy_period, get_entity, parse_fy

# Meetings that count as held for the report.
_HELD = ("held", "minutes_draft", "minutes_signed", "closed")


def _d(value: date | datetime | None) -> str | None:
    if value is None:
        return None
    return (value.date() if isinstance(value, datetime) else value).isoformat()


def _num(value: Any) -> float | None:
    return None if value is None else float(Decimal(str(value)))


def _in(day: date | None, start: date, end: date) -> bool:
    return day is not None and start <= day <= end


def _office(entity: SecretarialEntity) -> str:
    office = entity.registered_office if isinstance(entity.registered_office, dict) else {}
    return ", ".join(str(office[k]) for k in ("line1", "line2", "city", "state", "pincode") if office.get(k))


async def build(db: AsyncSession, entity_id: uuid.UUID, company_id: uuid.UUID, fy: str) -> dict[str, Any]:
    entity = await get_entity(db, entity_id, company_id)
    parse_fy(fy)  # rejects a malformed label with a clear error
    start, end = fy_period(fy, entity.fy_end_mmdd)

    # ---- People ------------------------------------------------------------------
    people = (
        await db.execute(
            select(SecretarialAppointment, SecretarialPerson)
            .join(SecretarialPerson, SecretarialPerson.id == SecretarialAppointment.person_id)
            .where(SecretarialAppointment.entity_id == entity.id)
            .order_by(SecretarialAppointment.appointed_on)
        )
    ).all()

    def _person_row(a: SecretarialAppointment, p: SecretarialPerson) -> dict[str, Any]:
        return {
            "name": p.full_name,
            "din": p.din,
            "role": a.role_type,
            "designation": a.designation,
            "appointed_on": _d(a.appointed_on),
            "ceased_on": _d(a.ceased_on),
            "cessation_reason": a.cessation_reason,
            "kyc_status": p.kyc_status,
        }

    board_roles = ("director", "designated_partner", "partner")
    directors_at_end = [
        _person_row(a, p)
        for a, p in people
        if a.role_type in board_roles
        and a.appointed_on <= end
        and (a.ceased_on is None or a.ceased_on > end)
    ]
    kmp_at_end = [
        _person_row(a, p)
        for a, p in people
        if a.role_type in ("kmp", "secretary")
        and a.appointed_on <= end
        and (a.ceased_on is None or a.ceased_on > end)
    ]
    appointed_in_year = [_person_row(a, p) for a, p in people if _in(a.appointed_on, start, end)]
    ceased_in_year = [_person_row(a, p) for a, p in people if _in(a.ceased_on, start, end)]

    # ---- Auditors ----------------------------------------------------------------
    auditors = list(
        (
            await db.execute(
                select(SecretarialAuditor).where(SecretarialAuditor.entity_id == entity.id)
            )
        ).scalars()
    )
    auditors_out = [
        {
            "firm": a.firm_name,
            "frn": a.registration_no,
            "type": a.auditor_type,
            "appointed_on": _d(a.appointed_on),
            "ceased_on": _d(a.ceased_on),
            "term": f"{a.term_from_fy or ''} to {a.term_to_fy or ''}".strip(" to"),
            "adt1_filed_on": _d(a.adt1_filed_on),
            "in_office_at_year_end": (a.appointed_on is None or a.appointed_on <= end)
            and (a.ceased_on is None or a.ceased_on > end),
            "changed_in_year": _in(a.appointed_on, start, end) or _in(a.ceased_on, start, end),
        }
        for a in auditors
        if (a.appointed_on is None or a.appointed_on <= end)
    ]

    # ---- Members and capital ------------------------------------------------------
    members = list(
        (
            await db.execute(
                select(SecretarialMember).where(
                    SecretarialMember.entity_id == entity.id,
                    or_(SecretarialMember.joined_on.is_(None), SecretarialMember.joined_on <= end),
                    or_(SecretarialMember.ceased_on.is_(None), SecretarialMember.ceased_on > end),
                )
            )
        ).scalars()
    )
    total_shares = sum((Decimal(m.shares_held or 0) for m in members), Decimal(0))
    members_out = [
        {
            "name": m.member_name,
            "folio": m.folio_no,
            "share_class": m.share_class or "Equity",
            "shares": _num(m.shares_held),
            "pct": float((Decimal(m.shares_held or 0) / total_shares * 100).quantize(Decimal("0.01")))
            if total_shares
            else None,
        }
        for m in sorted(members, key=lambda m: Decimal(m.shares_held or 0), reverse=True)
    ]

    cap_events = list(
        (
            await db.execute(
                select(SecretarialCapitalEvent)
                .where(
                    SecretarialCapitalEvent.entity_id == entity.id,
                    SecretarialCapitalEvent.status != "cancelled",
                )
                .order_by(SecretarialCapitalEvent.creation)
            )
        ).scalars()
    )

    def _event_day(e: SecretarialCapitalEvent) -> date | None:
        return e.allotted_on or e.offer_on or e.record_on

    capital_events = [
        {
            "type": e.event_type,
            "title": e.title,
            "status": e.status,
            "date": _d(_event_day(e)),
            "shares_allotted": _num(e.shares_allotted),
            "total_amount": _num(e.total_amount),
            "authorised_capital": _num(e.authorised_capital),
        }
        for e in cap_events
        if _in(_event_day(e), start, end)
    ]

    transfers = list(
        (
            await db.execute(
                select(SecretarialShareTransferDetail)
                .where(
                    SecretarialShareTransferDetail.entity_id == entity.id,
                    SecretarialShareTransferDetail.status == "posted",
                    SecretarialShareTransferDetail.executed_on >= start,
                    SecretarialShareTransferDetail.executed_on <= end,
                )
                .order_by(SecretarialShareTransferDetail.executed_on)
            )
        ).scalars()
    )
    transfers_out = [
        {
            "date": _d(t.executed_on),
            "from": t.transferor_name,
            "to": t.transferee_name,
            "shares": _num(t.no_of_shares),
            "class": t.share_class,
        }
        for t in transfers
    ]

    # ---- Charges -----------------------------------------------------------------
    charges = list(
        (await db.execute(select(SecretarialCharge).where(SecretarialCharge.entity_id == entity.id))).scalars()
    )
    charges_out = [
        {
            "holder": c.holder_name,
            "type": c.charge_type,
            "amount": _num(c.amount_secured),
            "created_on": _d(c.created_on),
            "modified_on": _d(c.modified_on),
            "satisfied_on": _d(c.satisfied_on),
            "status": c.status,
            "happened": [
                label
                for label, day in (
                    ("created", c.created_on),
                    ("modified", c.modified_on),
                    ("satisfied", c.satisfied_on),
                )
                if _in(day, start, end)
            ],
        }
        for c in charges
        if any(_in(day, start, end) for day in (c.created_on, c.modified_on, c.satisfied_on))
        or (c.status != "satisfied" and (c.created_on is None or c.created_on <= end))
    ]

    # ---- Meetings ----------------------------------------------------------------
    meetings = list(
        (
            await db.execute(
                select(SecretarialMeeting)
                .where(
                    SecretarialMeeting.entity_id == entity.id,
                    SecretarialMeeting.status.in_(_HELD),
                    SecretarialMeeting.held_at.is_not(None),
                    SecretarialMeeting.held_at >= datetime.combine(start, datetime.min.time()).astimezone(),
                    SecretarialMeeting.held_at < datetime.combine(end, datetime.max.time()).astimezone(),
                )
                .order_by(SecretarialMeeting.held_at)
            )
        ).scalars()
    )

    def _meeting(m: SecretarialMeeting) -> dict[str, Any]:
        return {
            "type": m.meeting_type,
            "serial_no": m.serial_no,
            "date": _d(m.held_at),
            "venue": m.venue,
            "status": m.status,
            "minutes_entry_no": m.minutes_entry_no,
        }

    board = [_meeting(m) for m in meetings if m.meeting_type in ("board", "partners")]
    general = [_meeting(m) for m in meetings if m.meeting_type in ("agm", "egm")]
    committee = [_meeting(m) for m in meetings if m.meeting_type == "committee"]

    gaps: list[int] = []
    board_days = sorted(date.fromisoformat(b["date"]) for b in board)
    for earlier, later in zip(board_days, board_days[1:]):
        gaps.append((later - earlier).days)

    circulars = (
        await db.execute(
            select(SecretarialCircular).where(
                SecretarialCircular.entity_id == entity.id,
                SecretarialCircular.decided_at.is_not(None),
                SecretarialCircular.status.in_(("passed", "ratified")),
            )
        )
    ).scalars().all()
    circulars_in_year = [c for c in circulars if _in(c.decided_at.date(), start, end)]

    # ---- AGM, deadlines, filings --------------------------------------------------
    agm_held = await compliance_service.held_agm_date(db, entity, end)
    items = list(
        (
            await db.execute(
                select(SecretarialComplianceItem)
                .where(SecretarialComplianceItem.entity_id == entity.id, SecretarialComplianceItem.fy == fy)
                .order_by(SecretarialComplianceItem.due_on)
            )
        ).scalars()
    )
    key_codes = ("AGM", "AOC-4", "AOC-4-XBRL", "MGT-7", "MGT-7A", "ADT-1", "DIR-3-KYC", "DPT-3", "MSME-1")
    deadlines = [
        {
            "code": i.rule_code.split(":")[0],
            "title": i.title,
            "due_on": _d(i.due_on),
            "status": i.status,
            "srn": i.srn,
        }
        for i in items
        if i.rule_code.split(":")[0] in key_codes
    ]
    filings = list(
        (
            await db.execute(
                select(SecretarialFiling)
                .where(SecretarialFiling.entity_id == entity.id, SecretarialFiling.fy == fy)
                .order_by(SecretarialFiling.filed_on)
            )
        ).scalars()
    )
    filings_out = [
        {"form": f.form_code, "status": f.status, "filed_on": _d(f.filed_on), "srn": f.srn} for f in filings
    ]

    # ---- Money -------------------------------------------------------------------
    facts = await financial_facts.get_facts(db, entity, fy)
    # CSR (s.135(1)), the small company's turnover (s.2(85)(ii)) and internal audit (r.13) read the
    # immediately preceding financial year.
    from app.services.secretarial.compliance import prior_year_facts

    prev_facts, first_year = await prior_year_facts(db, entity, fy)

    # ---- The year in one list ----------------------------------------------------
    timeline: list[dict[str, Any]] = []
    for r in appointed_in_year:
        timeline.append({"date": r["appointed_on"], "what": f"{r['name']} appointed ({r['designation'] or r['role']})", "form": "DIR-12" if r["role"] in board_roles + ("kmp", "secretary") else None})
    for r in ceased_in_year:
        timeline.append({"date": r["ceased_on"], "what": f"{r['name']} ceased ({r['designation'] or r['role']})", "form": "DIR-12" if r["role"] in board_roles + ("kmp", "secretary") else None})
    for a in auditors_out:
        if a["changed_in_year"]:
            timeline.append({"date": a["appointed_on"] or a["ceased_on"], "what": f"Auditor {a['firm']}: {'appointed' if a['appointed_on'] and a['appointed_on'] >= start.isoformat() else 'ceased'}", "form": "ADT-1"})
    for e in capital_events:
        timeline.append({"date": e["date"], "what": e["title"], "form": {"capital_increase": "SH-7", "private_placement": "PAS-3", "right_issue": "PAS-3", "bonus": "PAS-3", "esop_exercise": "PAS-3"}.get(e["type"])})
    for t in transfers_out:
        timeline.append({"date": t["date"], "what": f"Transfer of {t['shares']:,.0f} shares, {t['from']} to {t['to']}", "form": None})
    for c in charges_out:
        for what in c["happened"]:
            day = c.get(f"{what}_on")
            timeline.append({"date": day, "what": f"Charge {what}: {c['holder']}", "form": "CHG-4" if what == "satisfied" else "CHG-1"})
    for m in general:
        timeline.append({"date": m["date"], "what": f"{m['type'].upper()} held", "form": None})
    timeline = sorted((t for t in timeline if t["date"]), key=lambda t: t["date"])

    # ---- What looks wrong --------------------------------------------------------
    checks: list[dict[str, str]] = []

    def flag(level: str, text: str) -> None:
        checks.append({"level": level, "text": text})

    is_company = entity.kind == "company"
    if is_company:
        if len(board) < 4:
            flag("warn", f"Only {len(board)} board meeting(s) held; s.173 needs at least four a year (OPCs and small companies have relaxations).")
        if gaps and max(gaps) > 120:
            flag("warn", f"Two board meetings are {max(gaps)} days apart; the limit is 120 days.")
        if not general or not any(g["type"] == "agm" for g in general):
            if agm_held:
                flag("info", f"The AGM for this year was held on {agm_held.isoformat()}, after the year closed.")
            else:
                flag("warn", "No AGM held for this year yet.")
        if len(directors_at_end) < (3 if entity.entity_class == "public" else 2):
            flag("warn", f"{len(directors_at_end)} director(s) at year end; a {entity.entity_class or 'private'} company needs at least {3 if entity.entity_class == 'public' else 2}.")
        if not any(a["type"] == "statutory" and a["in_office_at_year_end"] for a in auditors_out):
            flag("warn", "No statutory auditor in office at year end.")
    if not any(facts.get(f) is not None for f in financial_facts.FACT_FIELDS):
        flag("warn", "No financial figures recorded for this year; size tests (MGT-7A, XBRL, MR-3) will say cannot tell.")
    if not first_year and not any((prev_facts or {}).get(f) is not None for f in financial_facts.FACT_FIELDS):
        flag("warn", "No financial figures recorded for the preceding year; CSR (s.135(1)), the small company's turnover (s.2(85)) and internal audit (r.13) read that year, so they will say cannot tell.")
    if not members_out:
        flag("warn", "No members on the register at year end.")
    if any(d["kyc_status"] not in ("verified", "submitted") for d in directors_at_end):
        flag("info", "At least one director's DIR-3 KYC is not marked verified.")
    for item in deadlines:
        if item["status"] == "overdue":
            flag("warn", f"{item['code']} is overdue (was due {item['due_on']}).")

    return {
        "entity_id": entity.id,
        "fy": fy,
        "period_start": start.isoformat(),
        "period_end": end.isoformat(),
        "company": {
            "name": entity.entity_name,
            "kind": entity.kind,
            "class": entity.entity_class,
            "cin": entity.registration_no,
            "pan": entity.pan,
            "listed": entity.is_listed,
            "incorporated_on": _d(entity.incorporated_on),
            "fy_end": entity.fy_end_mmdd,
            "registered_office": _office(entity),
            "email": entity.email,
        },
        "agm": {
            "held_on": _d(agm_held),
            "due_by": next((i["due_on"] for i in deadlines if i["code"] == "AGM"), None),
        },
        "financials": {k: facts.get(k) for k in ("fy", "source", *financial_facts.FACT_FIELDS)},
        "financials_prev": (
            None if first_year
            else {k: (prev_facts or {}).get(k) for k in ("fy", "source", *financial_facts.FACT_FIELDS)}
        ),
        "first_year": first_year,
        "directors": directors_at_end,
        "kmp": kmp_at_end,
        "appointed_in_year": appointed_in_year,
        "ceased_in_year": ceased_in_year,
        "auditors": auditors_out,
        "members": {"total_shares": _num(total_shares), "rows": members_out},
        "capital_events": capital_events,
        "transfers": transfers_out,
        "charges": charges_out,
        "board_meetings": board,
        "general_meetings": general,
        "committee_meetings": committee,
        "board_meeting_gaps_days": gaps,
        "circular_resolutions_passed": len(circulars_in_year),
        "deadlines": deadlines,
        "filings": filings_out,
        "timeline": timeline,
        "checks": checks,
    }


# --- Word / PDF ----------------------------------------------------------------------


def _fmt(value: Any) -> str:
    if value is None or value == "":
        return "—"
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, float):
        return f"{value:,.2f}".rstrip("0").rstrip(".")
    return str(value)


def to_blocks(sheet: dict[str, Any]) -> list[dict[str, Any]]:
    """The sheet as the module's block tree, so Word, PDF and HTML all come free."""
    c = sheet["company"]
    out: list[dict[str, Any]] = []

    def h(text: str) -> None:
        out.append({"type": "heading", "level": 2, "text": text})

    def table(columns: list[str], rows: list[list[Any]], empty: str) -> None:
        if rows:
            out.append({"type": "table", "columns": columns, "rows": [[_fmt(v) for v in r] for r in rows]})
        else:
            out.append({"type": "paragraph", "text": empty})

    out.append(
        {
            "type": "paragraph",
            "text": f"Financial year {sheet['fy']} ({sheet['period_start']} to {sheet['period_end']}). "
            "Read from the records kept in this system; check each line before it goes into a report or form.",
        }
    )

    if sheet["checks"]:
        h("Check before you draft")
        out.append({"type": "list", "ordered": False, "items": [f"{k['level'].upper()}: {k['text']}" for k in sheet["checks"]]})

    h("Company")
    out.append(
        {
            "type": "key_values",
            "pairs": [
                ["Name", c["name"]],
                ["CIN / LLPIN", _fmt(c["cin"])],
                ["Class", _fmt(c["class"])],
                ["Listed", _fmt(c["listed"])],
                ["Incorporated on", _fmt(c["incorporated_on"])],
                ["Year ends", _fmt(c["fy_end"])],
                ["Registered office", _fmt(c["registered_office"])],
                ["Email", _fmt(c["email"])],
                ["AGM held on", _fmt(sheet["agm"]["held_on"])],
                ["AGM due by", _fmt(sheet["agm"]["due_by"])],
            ],
        }
    )

    f = sheet["financials"]
    p = sheet.get("financials_prev") or {}
    if sheet.get("financials_prev") is not None:
        money = [
            [k.replace("_", " ").capitalize(), f.get(k), p.get(k)] for k in financial_facts.FACT_FIELDS
        ]
        h("Financial figures")
        table(["Figure", f"FY {f.get('fy') or sheet['fy']}", f"FY {p.get('fy') or 'preceding'}"], money, "")
    else:
        money = [[k.replace("_", " ").capitalize(), f.get(k)] for k in financial_facts.FACT_FIELDS]
        h("Financial figures")
        table(["Figure", "Amount"], money, "")
    sources = [f"this year: {f['source']}" if f.get("source") else None,
               f"preceding year: {p['source']}" if p.get("source") else None]
    if any(sources):
        out.append({"type": "paragraph", "text": "Source: " + "; ".join(x for x in sources if x) + "."})
    if sheet.get("first_year"):
        out.append({"type": "paragraph", "text": "This is the company's first financial year, so there is no preceding year."})

    h("Directors and partners at year end")
    table(
        ["Name", "DIN", "Designation", "Appointed", "DIR-3 KYC"],
        [[d["name"], d["din"], d["designation"] or d["role"], d["appointed_on"], d["kyc_status"]] for d in sheet["directors"]],
        "None on record.",
    )
    h("Key managerial personnel and secretary")
    table(
        ["Name", "Designation", "Appointed"],
        [[d["name"], d["designation"] or d["role"], d["appointed_on"]] for d in sheet["kmp"]],
        "None on record.",
    )
    h("Appointments and cessations in the year")
    table(
        ["Date", "Name", "Change", "Designation", "Reason"],
        [[d["appointed_on"], d["name"], "Appointed", d["designation"] or d["role"], ""] for d in sheet["appointed_in_year"]]
        + [[d["ceased_on"], d["name"], "Ceased", d["designation"] or d["role"], d["cessation_reason"]] for d in sheet["ceased_in_year"]],
        "No changes in the year.",
    )
    h("Auditors")
    table(
        ["Firm", "FRN", "Type", "Appointed", "Ceased", "ADT-1 filed"],
        [[a["firm"], a["frn"], a["type"], a["appointed_on"], a["ceased_on"], a["adt1_filed_on"]] for a in sheet["auditors"]],
        "None on record.",
    )
    h("Members at year end")
    out.append({"type": "paragraph", "text": f"Total shares: {_fmt(sheet['members']['total_shares'])}."})
    table(
        ["Folio", "Member", "Class", "Shares", "%"],
        [[m["folio"], m["name"], m["share_class"], m["shares"], m["pct"]] for m in sheet["members"]["rows"]],
        "No members on the register.",
    )
    h("Capital events in the year")
    table(
        ["Date", "Event", "Status", "Shares allotted", "Amount"],
        [[e["date"], e["title"], e["status"], e["shares_allotted"], e["total_amount"]] for e in sheet["capital_events"]],
        "None.",
    )
    h("Share transfers in the year")
    table(
        ["Date", "From", "To", "Shares", "Class"],
        [[t["date"], t["from"], t["to"], t["shares"], t["class"]] for t in sheet["transfers"]],
        "None.",
    )
    h("Charges")
    table(
        ["Holder", "Type", "Amount", "Created", "Satisfied", "Status"],
        [[x["holder"], x["type"], x["amount"], x["created_on"], x["satisfied_on"], x["status"]] for x in sheet["charges"]],
        "None.",
    )
    h("Board meetings held")
    out.append(
        {
            "type": "paragraph",
            "text": f"{len(sheet['board_meetings'])} board meeting(s)."
            + (f" Longest gap between meetings: {max(sheet['board_meeting_gaps_days'])} days." if sheet["board_meeting_gaps_days"] else ""),
        }
    )
    table(
        ["No.", "Date", "Venue", "Minutes entry"],
        [[m["serial_no"], m["date"], m["venue"], m["minutes_entry_no"]] for m in sheet["board_meetings"]],
        "None held.",
    )
    h("General meetings and committees")
    table(
        ["Type", "No.", "Date", "Venue"],
        [[m["type"].upper(), m["serial_no"], m["date"], m["venue"]] for m in sheet["general_meetings"] + sheet["committee_meetings"]],
        "None held.",
    )
    out.append({"type": "paragraph", "text": f"Circular resolutions passed in the year: {sheet['circular_resolutions_passed']}."})
    h("Filings due for the year")
    table(
        ["Form", "Due", "Status", "SRN"],
        [[d["code"], d["due_on"], d["status"], d["srn"]] for d in sheet["deadlines"]],
        "None on the calendar.",
    )
    h("Everything that happened, in date order")
    table(
        ["Date", "Event", "Form it may need"],
        [[t["date"], t["what"], t["form"]] for t in sheet["timeline"]],
        "Nothing recorded.",
    )
    return out
