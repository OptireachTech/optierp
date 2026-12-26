"""Form data sheets: the values an annual form asks for, in its order, each with where it came from.

For MGT-7, MGT-7A, AOC-4, ADT-1, DIR-3 KYC Web, DPT-3 and MSME-1. Built from what the module already
holds (the year's review sheet, the registers, the financial figures, the books where the company keeps
them here). A value the records do not hold is ``None`` and is listed as missing; nothing is guessed.
The event forms (DIR-12, INC-22, CHG-1, CHG-4, MGT-14, PAS-3, SH-7) are built in ``event_sheets`` from
the record that raised the row, and reach the same output through ``build``.

The section headings follow the forms as the module reads them. The MCA changes its forms (the V3
forms replaced V2 in 2023) without changing the law, so every sheet carries the same instruction:
check it against the current form and its instruction kit before filing.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.secretarial import (
    SecretarialAppointment,
    SecretarialCapitalEvent,
    SecretarialComplianceItem,
    SecretarialEntity,
    SecretarialFiling,
    SecretarialGroupLink,
    SecretarialMember,
    SecretarialPerson,
)
from app.services.secretarial import mca_fees
from app.services.secretarial.common import add_months, fy_period

CHECK_FORM = (
    "Laid out in the order of the form as the module reads it. Check every section against the current "
    "form on the MCA portal and its instruction kit before filing; the portal's own validation is final."
)
SUPPORTED = ("MGT-7", "MGT-7A", "AOC-4", "AOC-4 XBRL", "ADT-1", "DIR-3 KYC Web", "DIR-3 KYC", "DPT-3", "MSME-1")


# Sources the module never holds: a blank here is not a gap in the records but something to gather
# from the books, the accounts or the auditor. Listed as ``to_gather``, never as missing, so a pack
# can be ready once everything the module could hold is in place.
OUTSIDE_SOURCES = frozenset({
    "Not recorded", "From the books", "From the audited accounts", "From the auditor's report", "Attachment",
})


def _field(label: str, value: Any, source: str, *, required: bool = True, note: str | None = None) -> dict[str, Any]:
    if isinstance(value, Decimal):
        value = float(value)
    blank = value is None or value == "" or value == []
    outside = blank and source in OUTSIDE_SOURCES
    return {"label": label, "value": value, "source": source, "required": required, "note": note,
            "missing": required and blank and not outside, "outside": outside}


def _section(title: str, fields: list[dict[str, Any]]) -> dict[str, Any]:
    return {"title": title, "fields": fields}


def _yes_no(flag: bool | None) -> str | None:
    return None if flag is None else ("Yes" if flag else "No")


async def _authorised_capital(db: AsyncSession, entity: SecretarialEntity, end: date) -> Decimal | None:
    """The authorised capital as last recorded, up to ``end``.

    An increase records the new figure; an issue records the authorised capital it was made
    within. Reading only increases left every company that has never raised its capital
    with no figure, and so with no normal fee, however many issues were on the record."""
    return await db.scalar(
        select(SecretarialCapitalEvent.authorised_capital)
        .where(
            SecretarialCapitalEvent.entity_id == entity.id,
            SecretarialCapitalEvent.status.in_(("approved", "allotted")),
            SecretarialCapitalEvent.authorised_capital.is_not(None),
        )
        .order_by(SecretarialCapitalEvent.creation.desc())
        .limit(1)
    )


async def _prior_defaults(db: AsyncSession, entity: SecretarialEntity, form: str, before: date) -> int:
    """Late filings of ``form`` in the 365 days before ``before``, counted from 1 July 2022: what the
    higher additional fee turns on. Only PAS-3 and INC-22 carry it, so any other form is 0."""
    if form not in mca_fees.HIGHER_FEE_FORMS:
        return 0
    since = max(before - timedelta(days=mca_fees.HIGHER_FEE_WINDOW_DAYS), mca_fees.HIGHER_FEE_FROM)
    return int(
        await db.scalar(
            select(func.count())
            .select_from(SecretarialFiling)
            .join(SecretarialComplianceItem, SecretarialComplianceItem.id == SecretarialFiling.compliance_item_id)
            .where(
                SecretarialFiling.entity_id == entity.id,
                SecretarialFiling.form_code == form,
                SecretarialFiling.filed_on.is_not(None),
                SecretarialFiling.filed_on > SecretarialComplianceItem.due_on,
                SecretarialFiling.filed_on >= since,
                SecretarialFiling.filed_on < before,
            )
        )
        or 0
    )


async def _company_block(entity: SecretarialEntity, start: date, end: date) -> dict[str, Any]:
    office = entity.registered_office or {}
    address = ", ".join(str(office[k]) for k in ("line1", "line2", "city", "state", "pincode") if office.get(k)) or None
    return _section("Company", [
        _field("CIN", entity.cin, "Company details"),
        _field("Name", entity.entity_name, "Company details"),
        _field("Registered office", address, "Company details"),
        _field("E-mail", entity.email, "Company details"),
        _field("Phone", entity.phone, "Company details", required=False),
        _field("Website", entity.website, "Company details", required=False),
        _field("Date of incorporation", entity.incorporated_on, "Company details"),
        _field("Class of company", entity.entity_class, "Company details"),
        _field("Listed", _yes_no(entity.is_listed), "Company details"),
        _field("Financial year", f"{start:%d %b %Y} to {end:%d %b %Y}", "Calendar"),
    ])


async def _annual_return(db, entity, sheet, start, end, abridged: bool) -> list[dict[str, Any]]:
    from app.services.secretarial.compliance import size_verdict

    fin = sheet["financials"] or {}
    src = f"Financial figures ({fin.get('source') or 'not entered'})"
    sections = [await _company_block(entity, start, end)]
    sections.append(_section("Annual general meeting", [
        _field("Date of AGM", sheet["agm"]["held_on"], "Meetings: AGM held"),
        _field("Due date of AGM", sheet["agm"]["due_by"], "Calendar", required=False),
        _field("Extension of AGM granted", None, "Not recorded", required=False,
               note="If the Registrar extended the AGM, enter the SRN of the GNL-1 and the date."),
    ]))
    sections.append(_section("Principal business activities", [
        _field("Business activity code and description (NIC)", None, "Not recorded",
               note="The module does not hold the NIC code or each activity's share of turnover."),
    ]))
    if not abridged:
        links = (await db.execute(
            select(SecretarialGroupLink).where(
                SecretarialGroupLink.entity_id == entity.id,
                SecretarialGroupLink.valid_from <= end,
                (SecretarialGroupLink.valid_to.is_(None)) | (SecretarialGroupLink.valid_to >= start),
            )
        )).scalars().all()
        sections.append(_section("Holding, subsidiary and associate companies (including joint ventures)", [
            _field(
                "Companies",
                [f"{g.related_entity_name} ({g.related_cin or 'CIN not recorded'}): {g.relation.replace('_', ' ')}"
                 + (f", {float(g.shareholding_pct):g}%" if g.shareholding_pct is not None else "") for g in links],
                "Group structure register", required=False,
                note=None if links else "None recorded. If there are none, the form takes nil.",
            ),
        ]))
    authorised = await _authorised_capital(db, entity, end)
    members = (await db.execute(
        select(SecretarialMember).where(
            SecretarialMember.entity_id == entity.id,
            (SecretarialMember.joined_on.is_(None)) | (SecretarialMember.joined_on <= end),
            (SecretarialMember.ceased_on.is_(None)) | (SecretarialMember.ceased_on > end),
        )
    )).scalars().all()
    by_class: dict[str, Decimal] = {}
    promoter_shares = Decimal(0)
    for m in members:
        by_class[m.share_class or "Equity"] = by_class.get(m.share_class or "Equity", Decimal(0)) + Decimal(m.shares_held or 0)
        if m.is_promoter:
            promoter_shares += Decimal(m.shares_held or 0)
    total = sum(by_class.values(), Decimal(0))
    sections.append(_section("Share capital", [
        _field("Authorised capital", authorised, "Capital events: last authorised capital recorded",
               note=None if authorised is not None else "Enter it on a capital event under Share capital: an increase, or the authorised capital an issue was made within."),
        _field("Paid-up capital", fin.get("paid_up_capital"), src),
        _field("Shares by class at the year end", {k: float(v) for k, v in by_class.items()} or None, "Register of members"),
        _field("Turnover", fin.get("turnover"), src),
        _field("Net worth", fin.get("net_worth"), src),
    ]))
    sections.append(_section("Shareholding pattern", [
        _field("Promoters (shares)", float(promoter_shares), "Register of members: marked promoter",
               note="Mark promoters on the register of members (Demat screen) so this split is right."),
        _field("Public / other (shares)", float(total - promoter_shares), "Register of members"),
        _field("Number of members at the year end", len(members), "Register of members"),
    ]))
    directors = sheet["directors"]
    sections.append(_section("Directors and key managerial personnel", [
        _field("Directors at the year end", [f"{d['name']} (DIN {d['din'] or 'not recorded'}), {d['designation'] or d['role']}" for d in directors],
               "Directors & KMP"),
        _field("KMP at the year end", [f"{k['name']}, {k['designation'] or k['role']}" for k in sheet["kmp"]], "Directors & KMP", required=False),
        _field("Appointed during the year", [f"{p['name']} on {p['appointed_on']}" for p in sheet["appointed_in_year"]], "Directors & KMP", required=False),
        _field("Ceased during the year", [f"{p['name']} on {p['ceased_on']}" for p in sheet["ceased_in_year"]], "Directors & KMP", required=False),
    ]))
    sections.append(_section("Meetings of members, the board and committees", [
        _field("General meetings", [f"{m['type'].upper()} on {m['date']}" for m in sheet["general_meetings"]], "Meetings"),
        _field("Board meetings", [m["date"] for m in sheet["board_meetings"]], "Meetings"),
        _field("Committee meetings", len(sheet["committee_meetings"]), "Meetings", required=False),
        _field("Attendance of each director", None, "Meetings: attendance", required=False,
               note="Taken from the attendance marked on each meeting; check every meeting has it."),
    ]))
    sections.append(_section("Remuneration of directors and key managerial personnel", [
        _field("Remuneration paid", None, "Not recorded", note="From the books or the payroll; the module does not hold it."),
    ]))
    if not abridged:
        # The same verdict the calendar uses for the MGT-8 row (compliance.size_verdict).
        mgt8 = size_verdict("MGT-8", entity, fin, period_end=end)
        verdict = {"applies": True, "not_applicable": False}.get(mgt8[0]) if mgt8 else None
        sections.append(_section("Certification of compliances", [
            _field("Certificate by a company secretary in practice (MGT-8) needed", _yes_no(verdict), src,
                   note=("; ".join(mgt8[1]) if mgt8 else "") + "; confirm."),
        ]))
        mgt7a = size_verdict(
            "MGT-7A", entity, fin, period_end=end,
            prev_facts=sheet.get("financials_prev") or {}, first_year=bool(sheet.get("first_year")),
        )
        if mgt7a and mgt7a[0] == "applies":
            sections[0]["fields"].append(_field(
                "Note", "On the figures entered this is a small company: file MGT-7A, not MGT-7.",
                "Calendar", required=False, note="; ".join(mgt7a[1]),
            ))
    sections.append(_section("Penalties and compounding", [
        _field("Penalties or punishments imposed, offences compounded", None, "Not recorded", required=False,
               note="Enter nil if there were none."),
    ]))
    sections.append(_section("Share transfers during the year", [
        _field("Transfers registered", len(sheet["transfers"]), "Share capital: transfers", required=False),
    ]))
    return sections


async def _aoc4(db, entity, sheet, start, end) -> list[dict[str, Any]]:
    from app.services.secretarial.compliance import size_verdict

    fin = sheet["financials"] or {}
    src = f"Financial figures ({fin.get('source') or 'not entered'})"
    sections = [await _company_block(entity, start, end)]
    subsidiaries = int(await db.scalar(
        select(func.count()).select_from(SecretarialGroupLink).where(
            SecretarialGroupLink.entity_id == entity.id,
            SecretarialGroupLink.relation.in_(("subsidiary", "associate", "joint_venture")),
            SecretarialGroupLink.valid_from <= end,
            (SecretarialGroupLink.valid_to.is_(None)) | (SecretarialGroupLink.valid_to >= start),
        )
    ) or 0)
    xbrl = size_verdict("AOC-4-XBRL", entity, fin, period_end=end)
    sections.append(_section("General information", [
        _field("Date of the AGM at which the accounts were adopted", sheet["agm"]["held_on"], "Meetings: AGM held"),
        _field("Date of the board meeting that approved the financial statements", None, "Not recorded",
               note="Take it from the minutes of the board meeting that approved the accounts."),
        _field("Consolidated financial statements (AOC-4 CFS) also required", _yes_no(subsidiaries > 0),
               "Group structure register", note="Subsidiaries, associates or joint ventures recorded: " + str(subsidiaries)),
        _field("To be filed in XBRL", (xbrl[0] if xbrl else None), "Calendar: XBRL rules", required=False,
               note="; ".join(xbrl[1]) if xbrl else None),
    ]))
    sections.append(_section("Key figures from the financial statements", [
        _field("Paid-up capital", fin.get("paid_up_capital"), src),
        _field("Free reserves", fin.get("free_reserves"), src),
        _field("Securities premium", fin.get("securities_premium"), src, required=False),
        _field("Net worth", fin.get("net_worth"), src),
        _field("Borrowings", fin.get("borrowings"), src),
        _field("Deposits", fin.get("deposits"), src, required=False),
        _field("Turnover", fin.get("turnover"), src),
        _field("Net profit", fin.get("net_profit"), src),
    ]))
    from app.services.secretarial import aoc4

    sections += aoc4.sheet_sections(await aoc4.build(db, entity, sheet["fy"]))
    auditors = [a for a in sheet["auditors"] if a.get("in_office_at_year_end") and a.get("type") in (None, "statutory")]
    sections.append(_section("Auditor", [
        _field("Statutory auditor", [f"{a['firm']} (FRN {a['frn'] or 'not recorded'})" for a in auditors], "Auditors register"),
        _field("Qualifications, reservations or adverse remarks in the auditor's report", None, "From the auditor's report",
               required=False),
    ]))
    csr, csr_note, csr_src = _csr_applies(sheet)
    mr3 = size_verdict("MR-3", entity, fin, period_end=end)
    sections.append(_section("Board's report and related matters", [
        _field("CSR applies (s.135)", _yes_no(csr), csr_src, note=csr_note),
        _field("Secretarial audit report (MR-3) annexed", (mr3[0] if mr3 else None), "Calendar: r.9(1)", required=False,
               note="; ".join(mr3[1]) if mr3 else None),
        _field("Related-party contracts (AOC-2)", None, "Related parties register", required=False,
               note="Attach AOC-2 where there were contracts under s.188(1)."),
    ]))
    return sections


def _csr_applies(sheet: dict[str, Any]) -> tuple[bool | None, str, str]:
    """s.135(1) on the immediately preceding year's figures: (applies, note, source).

    The CSR-2 calendar rule reads the same year; this is a summary for the data sheet, not a second
    rule, and a missing figure stays unknown."""
    if sheet.get("first_year"):
        return False, "The company's first financial year: s.135(1) tests the preceding year, so it is not caught.", "Company details"
    prev = sheet.get("financials_prev") or {}
    src = f"Financial figures for FY {prev.get('fy') or 'the preceding year'} ({prev.get('source') or 'not entered'})"
    nw, to, np_ = prev.get("net_worth"), prev.get("turnover"), prev.get("net_profit")
    if (nw is not None and nw >= 5_000_000_000) or (to is not None and to >= 10_000_000_000) or (
        np_ is not None and np_ >= 50_000_000
    ):
        return True, "Read on the preceding year's figures, as s.135(1) requires.", src
    if None in (nw, to, np_):
        return None, "Enter the preceding year's net worth, turnover and net profit: s.135(1) tests that year.", src
    return False, "Below every s.135(1) threshold on the preceding year's figures.", src


async def _adt1(db, entity, sheet, start, end) -> list[dict[str, Any]]:
    from app.models.secretarial import SecretarialAuditor

    auditor = await db.scalar(
        select(SecretarialAuditor)
        .where(SecretarialAuditor.entity_id == entity.id, SecretarialAuditor.ceased_on.is_(None))
        .order_by(SecretarialAuditor.appointed_on.desc().nulls_last())
        .limit(1)
    )
    sections = [await _company_block(entity, start, end)]
    sections.append(_section("Appointment", [
        _field("Nature of appointment", auditor.appointment_mode if auditor else None, "Auditors register",
               note="At an AGM, the first auditor, or to fill a casual vacancy."),
        _field("Date of the AGM or board meeting that appointed", (auditor.appointed_on if auditor else None) or sheet["agm"]["held_on"],
               "Auditors register / Meetings"),
        _field("Period of appointment", (f"FY {auditor.term_from_fy} to FY {auditor.term_to_fy}" if auditor and auditor.term_from_fy else None),
               "Auditors register", note="Five years for an individual or a firm under s.139(1)."),
        _field("Whether a joint appointment", None, "Not recorded", required=False),
    ]))
    sections.append(_section("Auditor", [
        _field("Name of the firm or auditor", auditor.firm_name if auditor else None, "Auditors register"),
        _field("Firm registration / membership no.", auditor.registration_no if auditor else None, "Auditors register"),
        _field("E-mail", auditor.email if auditor else None, "Auditors register"),
        _field("Auditor's PAN and address", None, "Not recorded", note="From the auditor's consent letter."),
    ]))
    return sections


async def _kyc(db, entity, end) -> list[dict[str, Any]]:
    from app.services.secretarial import kyc_tracker as kyc

    rows = (await db.execute(
        select(SecretarialPerson)
        .join(SecretarialAppointment, SecretarialAppointment.person_id == SecretarialPerson.id)
        .where(
            SecretarialAppointment.entity_id == entity.id,
            SecretarialAppointment.role_type.in_(("director", "designated_partner")),
            SecretarialAppointment.appointed_on <= end,
            (SecretarialAppointment.ceased_on.is_(None)) | (SecretarialAppointment.ceased_on > end),
        )
        .order_by(SecretarialPerson.full_name)
    )).scalars().unique().all()
    sections = []
    for p in rows:
        last = p.kyc_verified_on
        base, kind = kyc.kyc_base(last, p.din_allotted_on)
        due_now = (
            kyc.kyc_regime(end) == "annual"
            or (base is not None and kyc.held_on_year_end(p.din_allotted_on, end) and kyc.kyc_due_in_year(base, end))
        )
        fields = [
            _field("DIN", p.din, "Directors & KMP"),
            _field("Personal mobile (OTP is sent here)", p.mobile, "Directors & KMP"),
            _field("Personal e-mail (OTP is sent here)", p.email, "Directors & KMP"),
            _field("Last DIR-3 KYC filed on", last, "KYC tracker", required=False),
        ]
        if kind == "allotment":
            fields.append(_field("DIN allotted on", p.din_allotted_on, "KYC tracker", required=False))
        fields.append(_field("Due for this year", _yes_no(due_now) if base else None, "KYC tracker",
                             note=kyc.due_basis(last, p.din_allotted_on)))
        sections.append(_section(p.full_name, fields))
    return sections


async def _dpt3(entity, sheet, start, end) -> list[dict[str, Any]]:
    fin = sheet["financials"] or {}
    src = f"Financial figures ({fin.get('source') or 'not entered'})"
    return [
        await _company_block(entity, start, end),
        _section("Return as at the year end", [
            _field("Paid-up capital", fin.get("paid_up_capital"), src),
            _field("Free reserves", fin.get("free_reserves"), src),
            _field("Securities premium", fin.get("securities_premium"), src, required=False),
            _field("Net worth", fin.get("net_worth"), src),
            _field("Deposits outstanding", fin.get("deposits"), src,
                   note="Deposits under Chapter V; enter nil if none."),
            _field("Money received but not treated as deposits (r.2(1)(c) exemptions), by category", None, "From the books",
                   note="Borrowings recorded: " + (f"{fin['borrowings']:,.0f}" if fin.get("borrowings") is not None else "not entered")
                   + ". The form wants them split by exemption."),
            _field("Auditor's certificate", None, "Attachment", required=False,
                   note="Required where the return reports deposits."),
        ]),
    ]


MSME_DAYS = 45  # MSMED Act s.15 read with the MSME-1 order of 22 January 2019: dues over 45 days


async def msme_dues_at(db: AsyncSession, company_id, half_end: date, *, older_than_days: int = MSME_DAYS) -> list[dict[str, Any]]:
    """Bills from micro and small suppliers that were unpaid more than 45 days at ``half_end``.

    The return is "as at" the half-year end, filed a month later, so a bill paid in between still
    counts. The amount at the date is the bill's outstanding now plus everything that reduced it
    after the date: ledger rows booked against the bill after it (payments, journals, write-offs; a
    payment cancelled after the date puts back what it took off), and debit notes against it posted
    after it. Only bills booked on or before the date are read, because the books did not hold the
    others then. ``older_than_days=0`` gives every such bill unpaid at the date (the Schedule III split
    of trade payables)."""
    from app.models.accounts import GLEntry, PurchaseInvoice
    from app.models.buying import Supplier
    from app.services.purchase_invoice import base_payable_total

    cutoff = half_end - timedelta(days=older_than_days)
    bills = (await db.execute(
        select(PurchaseInvoice, Supplier)
        .join(Supplier, Supplier.id == PurchaseInvoice.supplier_id)
        .where(
            PurchaseInvoice.company_id == company_id,
            PurchaseInvoice.docstatus == 1,
            PurchaseInvoice.is_return.is_(False),
            Supplier.msme_category.in_(("Micro", "Small")),
            PurchaseInvoice.posting_date <= half_end,
            func.coalesce(PurchaseInvoice.bill_date, PurchaseInvoice.posting_date) <= cutoff,
        )
        .order_by(Supplier.supplier_name, PurchaseInvoice.posting_date)
    )).all()
    if not bills:
        return []
    ids = [inv.id for inv, _ in bills]
    later_gl = dict((await db.execute(
        select(GLEntry.against_voucher_id, func.sum(GLEntry.debit - GLEntry.credit))
        .where(
            GLEntry.company_id == company_id,
            GLEntry.against_voucher_type == "Purchase Invoice",
            GLEntry.against_voucher_id.in_(ids),
            GLEntry.voucher_id != GLEntry.against_voucher_id,
            GLEntry.party_type == "Supplier",
            GLEntry.posting_date > half_end,
        )
        .group_by(GLEntry.against_voucher_id)
    )).all())
    notes = (await db.execute(
        select(PurchaseInvoice).where(
            PurchaseInvoice.company_id == company_id,
            PurchaseInvoice.docstatus == 1,
            PurchaseInvoice.is_return.is_(True),
            PurchaseInvoice.return_against_id.in_(ids),
            PurchaseInvoice.posting_date > half_end,
        )
    )).scalars().all()
    later_notes: dict[Any, Decimal] = {}
    for dn in notes:
        # A debit note adds its own (negative) payable to the original, so its effect is the opposite.
        later_notes[dn.return_against_id] = later_notes.get(dn.return_against_id, Decimal(0)) - (
            base_payable_total(dn) - (dn.tax_withholding_amount or Decimal(0))
        )
    out = []
    for inv, supplier in bills:
        since = Decimal(later_gl.get(inv.id) or 0) + later_notes.get(inv.id, Decimal(0))
        at_end = Decimal(inv.outstanding_amount or 0) + since
        if at_end <= 0:
            continue
        accepted = inv.bill_date or inv.posting_date
        out.append({
            "supplier": supplier.supplier_name, "pan": supplier.tax_id, "category": supplier.msme_category,
            "bill_no": inv.bill_no or inv.name, "bill_date": accepted, "posting_date": inv.posting_date,
            "outstanding_at_half_end": at_end, "settled_since": since if since > 0 else Decimal(0),
            "outstanding_now": Decimal(inv.outstanding_amount or 0),
            "days_outstanding": (half_end - accepted).days,
        })
    return out


async def _msme1(db, entity, item, start, end) -> list[dict[str, Any]]:
    """Dues to micro and small suppliers over 45 days at the half-year end. From the books when kept here."""
    half_end = add_months(start, 6) - timedelta(days=1) if item.rule_code.startswith("MSME-1-H1") else end
    sections = [await _company_block(entity, start, end)]
    if entity.linked_company_id is None:
        sections.append(_section(f"Dues outstanding over 45 days at {half_end:%d %b %Y}", [
            _field("Supplier, PAN, amount due, date due, reason for delay", None, "From the books",
                   note="This company's books are not kept here; take it from its payables ledger."),
        ]))
        return sections
    rows = await msme_dues_at(db, entity.linked_company_id, half_end)
    cutoff = half_end - timedelta(days=MSME_DAYS)
    lines = [
        f"{r['supplier']} ({r['category']}; PAN/tax id {r['pan'] or 'not recorded'}): bill {r['bill_no']} of "
        f"{r['bill_date']:%d %b %Y}, outstanding {float(r['outstanding_at_half_end']):,.2f} at {half_end:%d %b %Y}"
        + (f" ({float(r['settled_since']):,.2f} paid or adjusted since)" if r["settled_since"] else "")
        + f"; {r['days_outstanding']} days"
        for r in rows
    ]
    total = sum((r["outstanding_at_half_end"] for r in rows), Decimal(0))
    sections.append(_section(f"Dues outstanding over 45 days at {half_end:%d %b %Y}", [
        _field("Bills from micro and small suppliers, dated on or before " + f"{cutoff:%d %b %Y}", lines, "Books: purchase bills",
               required=False,
               note=("As at the half-year end: payments, journals and debit notes after it are added back. Bills booked "
                     "after it are left out even if dated earlier. Suppliers count only if marked Micro or Small on the "
                     "supplier record. Days are counted from the supplier's bill date, standing in for the day the "
                     "goods or services were accepted (MSMED Act s.15).")),
        _field("Total outstanding over 45 days", float(total), "Books: purchase bills", required=False),
        _field("Reason for delay, for each", None, "Not recorded", required=False),
    ]))
    return sections


async def build(
    db: AsyncSession,
    entity: SecretarialEntity,
    item: SecretarialComplianceItem | None,
    form: str,
    *,
    filing: SecretarialFiling | None = None,
) -> dict[str, Any] | None:
    """The data sheet for ``form``, or ``None`` if the module has no sheet for it.

    An annual form reads the calendar row's year. An event form (``event_sheets.FORMS``) reads the
    record that raised the row, or the capital event a prepared filing came from, so ``item`` may be
    ``None`` when the sheet is built from a filing."""
    from app.services.secretarial import event_sheets, review_sheet

    if form in event_sheets.FORMS:
        sections = await event_sheets.sections(db, entity, form, item=item, filing=filing)
        due_on = item.due_on if item is not None else (filing.due_on if filing is not None else None)
        fy = item.fy if item is not None else (filing.fy if filing is not None else None)
        authorised = await _authorised_capital(db, entity, date.today())
        fee = mca_fees.estimate(
            form, due_on=due_on, fy=fy, nominal_capital=authorised,
            prior_defaults=await _prior_defaults(db, entity, form, date.today()),
        )
        return _finish(form, sections, fee)
    if form not in SUPPORTED or item is None:
        return None
    start, end = fy_period(item.fy, entity.fy_end_mmdd)
    sheet = await review_sheet.build(db, entity.id, entity.company_id, item.fy)
    if form in ("MGT-7", "MGT-7A"):
        sections = await _annual_return(db, entity, sheet, start, end, abridged=form == "MGT-7A")
    elif form in ("AOC-4", "AOC-4 XBRL"):
        sections = await _aoc4(db, entity, sheet, start, end)
    elif form == "ADT-1":
        sections = await _adt1(db, entity, sheet, start, end)
    elif form in ("DIR-3 KYC Web", "DIR-3 KYC"):
        sections = await _kyc(db, entity, end)
    elif form == "DPT-3":
        sections = await _dpt3(entity, sheet, start, end)
    else:
        sections = await _msme1(db, entity, item, start, end)

    fee = None
    if form not in ("MSME-1",):
        authorised = await _authorised_capital(db, entity, end)
        fee = mca_fees.estimate(
            form, due_on=item.due_on, fy=item.fy, nominal_capital=authorised,
            prior_defaults=await _prior_defaults(db, entity, form, date.today()),
        )
    return _finish(form, sections, fee)


def _finish(form: str, sections: list[dict[str, Any]], fee: dict[str, Any] | None) -> dict[str, Any]:
    missing = [f"{s['title']}: {f['label']}" for s in sections for f in s["fields"] if f["missing"]]
    to_gather = [f"{s['title']}: {f['label']}" for s in sections for f in s["fields"] if f["outside"]]
    return {"form": form, "caveat": CHECK_FORM, "sections": sections, "missing": missing,
            "to_gather": to_gather, "fee": fee}
