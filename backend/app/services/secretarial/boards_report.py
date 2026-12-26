"""The Board's Report builder (workbench plan item 1.5).

The Board's report is the one paper that touches every register: the meetings held, the directors
who came and went, the auditors and their remarks, loans and investments under s.186, contracts
with related parties, subsidiaries, deposits, CSR. Typed into Word from four places it disagrees
with them. This module lists what the law asks the report to say, fills in what the records
already hold, asks for the rest, and assembles the report from the published template.

Two forms of the report, and which one a company gets:

* The **full report**: s.134(3)(a) to (q) of the Companies Act, 2013 and Rule 8 of the Companies
  (Accounts) Rules, 2014.
* The **abridged report**: s.134(3A) and Rule 8A(1)(a) to (j) and 8A(2), for a One Person Company
  or a small company. Rule 8(6): "This rule shall not apply to One Person Company or Small Company."
  A company that cannot be shown to be small gets the full report, which also contains everything
  the abridged one asks for.

Law read on 25 December 2026, from the consolidated text of s.134, s.177, s.178 and Rules 8 and 8A
(valid as on 24/12/2026), and the Gazette text of G.S.R. 357(E) of 30 May 2025 (in force 14 July
2025). That notification added the three POSH counts to Rule 8(5)(x), the Maternity Benefit Act
statement as Rule 8(5)(xiii), and the e-Form "Extract of Board Report" filed with AOC-4 (Rule 12(1C));
and it made AOC-2 an e-form (Rule 8(2)).

The design rules of the plan hold here:

* The wording is the template's (``directors-report`` version 3, a draft until a CS publishes it).
  This module never writes statutory text of its own: it picks a section of the template, fills
  its blanks, and adds tables of what the records hold.
* A value the records do not hold is a blank the CS fills, never a guess. A section the law makes
  conditional on something the module cannot judge is "cannot tell", with the reason, and it is
  kept in the report until the CS takes it out.
* Nothing is stored here. What the CS typed is kept with the document the report becomes, so the
  next draft for the same year starts from it.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ValidationError
from app.core.security import CurrentUser
from app.models.secretarial import (
    SecretarialAppointment,
    SecretarialAttendance,
    SecretarialCommittee,
    SecretarialCommitteeMember,
    SecretarialDocument,
    SecretarialGroupLink,
    SecretarialMeeting,
    SecretarialPerson,
    SecretarialRelatedParty,
    SecretarialS186Entry,
)
from app.services.reports.export import indian_grouping
from app.services.secretarial import blocks as block_lib
from app.services.secretarial.applicability import Verdict
from app.services.secretarial import compliance as compliance_service
from app.services.secretarial import content as content_service
from app.services.secretarial import documents as document_service
from app.services.secretarial import financial_facts
from app.services.secretarial import review_sheet
from app.services.secretarial.common import fy_label, fy_period, get_entity, india_time, parse_fy

PACK_CODE = "directors-report"
FRAME = "letter"
DOCUMENT_TYPE = "DIRECTORS_REPORT"
# The first version of the template with a section per item. An older published version can only
# print the skeleton, so generation refuses it and says which version to publish.
SECTIONED_VERSION = 3

FULL = "full"
ABRIDGED = "abridged"
REGIMES = (FULL, ABRIDGED)

APPLIES, NOT_APPLICABLE, UNKNOWN = Verdict.APPLIES, Verdict.NOT_APPLICABLE, Verdict.UNKNOWN

# Rule 4(1) of the Companies (Appointment and Qualification of Directors) Rules, 2014, which Rule 6
# of the Meetings of Board Rules borrows for the audit and nomination and remuneration committees.
R4_PAID_UP = 100_000_000          # ten crore rupees or more
R4_TURNOVER = 1_000_000_000       # one hundred crore rupees or more
R4_LOANS_DEPOSITS = 500_000_000   # exceeding fifty crore rupees
# Rule 8(4): the evaluation statement, for a public company with paid-up capital of 25 crore or more.
EVALUATION_PAID_UP = 250_000_000
# Rule 7(1)(b) of the Meetings of Board Rules: the vigil mechanism.
VIGIL_BORROWINGS = 500_000_000    # in excess of fifty crore rupees

_HELD = ("held", "minutes_draft", "minutes_signed", "closed")
_PUBLIC = ("public", "nidhi")


@dataclass(frozen=True)
class Field:
    name: str
    label: str
    multiline: bool = True


@dataclass(frozen=True)
class Item:
    """One thing the report must say. ``basis`` is the provision for the full report;
    ``abridged_basis`` the provision for the abridged one, or ``None`` if it asks nothing of it."""

    key: str
    heading: str
    basis: str
    abridged_basis: str | None = None
    fields: tuple[Field, ...] = ()
    # The label of the template's "nil" wording, when it has one ("No deposits", "Not required").
    nil_label: str | None = None
    # Text for the reader, not the report: what to check before the Board signs.
    hint: str | None = None

    def in_regime(self, regime: str) -> bool:
        return regime == FULL or self.abridged_basis is not None

    def basis_for(self, regime: str) -> str:
        return self.abridged_basis if regime == ABRIDGED and self.abridged_basis else self.basis


# In the order a Board's report is usually read: the year's results, the company, its people and
# meetings, the auditors, then the statements the rules ask for. The directors' responsibility
# statement (s.134(3)(c), s.134(5); Rule 8A(1)(c)) is part of the template's frame, not an item,
# because every report carries it in the same words.
ITEMS: tuple[Item, ...] = (
    Item(
        "financial_summary", "Financial summary or highlights",
        "Rule 8(5)(i) of the Companies (Accounts) Rules, 2014",
        "Rule 8A(1)(g)",
        hint="From the figures for this year and the one before. Check them against the audited accounts.",
    ),
    Item(
        "state_of_affairs", "State of the company's affairs",
        "s.134(3)(i)", "Rule 8A(1)(f)",
        fields=(Field("state_of_affairs", "The company's affairs during the year"),),
    ),
    Item(
        "dividend", "Dividend", "s.134(3)(k)",
        fields=(Field("dividend_text", "The dividend recommended (rate, amount, record date)"),),
        nil_label="No dividend recommended",
    ),
    Item(
        "reserves", "Transfer to reserves", "s.134(3)(j)",
        fields=(Field("reserves_text", "The amount carried to reserves, and which", multiline=False),),
        nil_label="Nothing carried to reserves",
    ),
    Item(
        "share_capital", "Share capital",
        "Rules 4(4), 8(13) and 12(9) of the Companies (Share Capital and Debentures) Rules, 2014, "
        "where shares with differential rights, sweat equity shares or employee stock options were issued",
        hint="The changes in the year are from the capital register. The rules ask for particulars only for "
        "shares with differential rights, sweat equity and employee stock options.",
    ),
    Item(
        "nature_of_business", "Change in the nature of business", "Rule 8(5)(ii)",
        fields=(Field("nature_change", "The change in the nature of business"),),
        nil_label="No change",
    ),
    Item(
        "material_changes", "Material changes and commitments after the year end",
        "s.134(3)(l)", "Rule 8A(1)(h)",
        fields=(Field("material_changes_text", "Material changes and commitments since the year end"),),
        nil_label="None",
    ),
    Item(
        "subsidiaries", "Subsidiaries, associates and joint ventures",
        "Rule 8(1) and 8(5)(iv); Form AOC-1 under s.129(3)",
        fields=(Field("subsidiaries_performance", "Performance and financial position of each of them"),),
        nil_label="None",
        hint="From the group register. An empty register proves nothing: confirm there are none.",
    ),
    Item(
        "deposits", "Deposits", "Rule 8(5)(v) and (vi)",
        fields=(
            Field("deposits_accepted", "Deposits accepted during the year", multiline=False),
            Field("deposits_unclaimed", "Remained unpaid or unclaimed at the year end", multiline=False),
            Field("deposits_default", "Default in repayment or interest: number of cases and amount at the beginning, maximum during and at the end of the year"),
            Field("deposits_non_compliant", "Deposits not in compliance with Chapter V"),
        ),
        nil_label="No deposits",
    ),
    Item(
        "loans_investments", "Loans, guarantees and investments", "s.134(3)(g); s.186",
        nil_label="None in the year",
        hint="From the s.186 register (MBP-2). An empty register proves nothing.",
    ),
    Item(
        "related_party", "Contracts with related parties (Form AOC-2)",
        "s.134(3)(h); Rule 8(2), e-Form AOC-2 (G.S.R. 357(E))", "Rule 8A(2)",
        fields=(Field("rpt_details", "Particulars of each contract or arrangement under s.188(1)"),),
        nil_label="None under s.188(1)",
        hint="The related-party list is shown as a prompt; the contracts themselves are not recorded here.",
    ),
    Item(
        "directors_kmp", "Directors and key managerial personnel",
        "Rule 8(5)(iii)", "Rule 8A(1)(i) (directors only)",
        nil_label="No change",
        hint="From the register of directors and KMP.",
    ),
    Item(
        "independent_declaration", "Declaration by independent directors", "s.134(3)(d); s.149(6) and (7)",
    ),
    Item(
        "independent_opinion", "Independent directors appointed during the year", "Rule 8(5)(iiia)",
        hint="The Board's own opinion. Confirm it with the Board before signing.",
    ),
    Item(
        "board_meetings", "Meetings of the Board", "s.134(3)(b)", "Rule 8A(1)(b)",
        hint="From the meetings held in the year.",
    ),
    Item(
        "audit_committee", "Audit committee",
        "s.177(8); Rule 6 of the Companies (Meetings of Board and its Powers) Rules, 2014",
        fields=(Field("audit_committee_note", "Each recommendation of the audit committee the Board did not accept, with the reasons"),),
        nil_label="All recommendations accepted",
    ),
    Item(
        "vigil_mechanism", "Vigil mechanism",
        "s.177(9) and the proviso to s.177(10); Rule 7 of the Companies (Meetings of Board and its Powers) Rules, 2014",
        fields=(Field("vigil_contact", "Who it gives direct access to: the audit committee's chairperson, or the director the Board nominated (Rule 7(3), (4))", multiline=False),),
    ),
    Item(
        "nomination_policy", "Policy on directors' appointment and remuneration",
        "s.134(3)(e); s.178(1) and (3)",
        fields=(
            Field("nrc_salient", "Salient features of the policy (second proviso to s.134(3))"),
            Field("nrc_policy_link", "Web address of the policy", multiline=False),
        ),
    ),
    Item(
        "evaluation", "Annual evaluation of the Board", "s.134(3)(p); Rule 8(4)",
        fields=(Field("evaluation_manner", "The manner in which the evaluation was made"),),
    ),
    Item(
        "auditors", "Auditors and their report", "s.134(3)(f)(i)", "Rule 8A(1)(e)",
        fields=(Field("auditor_remarks", "The Board's comments on each qualification, reservation, adverse remark or disclaimer"),),
        nil_label="No qualification",
    ),
    Item(
        "secretarial_audit", "Secretarial audit", "s.134(3)(f)(ii); s.204(1)",
        "s.204(1) (the secretarial audit report is annexed to the Board's report whatever its form)",
        fields=(Field("secretarial_remarks", "The Board's comments on each qualification in the secretarial audit report"),),
        nil_label="No qualification",
    ),
    Item(
        "cost_records", "Cost records", "Rule 8(5)(ix); s.148(1)",
        nil_label="Not required",
    ),
    Item(
        "fraud", "Frauds reported by the auditors", "s.134(3)(ca); s.143(12)", "Rule 8A(1)(d)",
        fields=(Field("fraud_details", "Each fraud reported, other than those reportable to the Central Government"),),
        nil_label="None reported",
    ),
    Item(
        "annual_return", "Annual return", "s.134(3)(a); s.92(3)", "Rule 8A(1)(a)",
        fields=(Field("annual_return_url", "Web address where the annual return is placed", multiline=False),),
        nil_label="No website",
    ),
    Item(
        "csr", "Corporate social responsibility",
        "s.134(3)(o); s.135(2); the annual report on CSR (Annexure II to the CSR Rules)",
        "s.135(2) (the CSR disclosure is not relaxed for the abridged report)",
        fields=(
            Field("csr_policy_salient", "Salient features of the CSR policy, and changes in the year"),
            Field("csr_policy_link", "Web address of the CSR policy", multiline=False),
            Field("csr_spent", "Amount spent in the year, and on what", multiline=True),
            Field("csr_unspent", "Any amount unspent, and the reasons (s.135(5), second proviso)"),
            Field("csr_committee", "Composition of the CSR committee, or that the Board does its work (s.135(2), s.135(9))"),
        ),
    ),
    Item(
        "energy", "Conservation of energy, technology absorption, foreign exchange",
        "s.134(3)(m); Rule 8(3)",
        fields=(
            Field("energy_conservation", "(A) Conservation of energy: steps taken, alternate sources, capital investment"),
            Field("technology_absorption", "(B) Technology absorption: efforts, benefits, imported technology, R&D spend"),
            Field("fx_earnings", "(C) Foreign exchange earned", multiline=False),
            Field("fx_outgo", "(C) Foreign exchange outgo", multiline=False),
        ),
    ),
    Item(
        "risk", "Risk management", "s.134(3)(n)",
        fields=(Field("risk_text", "The risk management policy, and any risk that may threaten the company's existence"),),
    ),
    Item(
        "internal_controls", "Internal financial controls", "Rule 8(5)(viii)",
        fields=(Field("ifc_text", "The adequacy of internal financial controls with reference to the financial statements"),),
    ),
    Item(
        "orders", "Significant and material orders", "Rule 8(5)(vii)", "Rule 8A(1)(j)",
        fields=(Field("orders_details", "Orders of regulators, courts or tribunals affecting the going concern status or future operations"),),
        nil_label="None",
    ),
    Item(
        "posh", "Prevention of sexual harassment",
        "Rule 8(5)(x), with the counts added by G.S.R. 357(E) of 30 May 2025",
        fields=(
            Field("posh_received", "Complaints received in the year", multiline=False),
            Field("posh_disposed", "Complaints disposed of in the year", multiline=False),
            Field("posh_pending_90", "Cases pending for more than ninety days", multiline=False),
        ),
        hint="The template states that the Internal Complaints Committee was constituted. Confirm it was.",
    ),
    Item(
        "maternity", "Maternity Benefit Act, 1961", "Rule 8(5)(xiii), inserted by G.S.R. 357(E) of 30 May 2025",
        hint="The template states compliance. Confirm it with the company before the Board signs.",
    ),
    Item(
        "insolvency", "Proceedings under the Insolvency and Bankruptcy Code", "Rule 8(5)(xi)",
        fields=(Field("ibc_details", "Each application made or proceeding pending in the year, and its status at the year end"),),
        nil_label="None",
    ),
    Item(
        "one_time_settlement", "One-time settlement with lenders", "Rule 8(5)(xii)",
        fields=(Field("ots_details", "The difference between the valuations, with the reasons"),),
        nil_label="None",
    ),
)

ITEM_KEYS = tuple(i.key for i in ITEMS)
_BY_KEY = {i.key: i for i in ITEMS}
# Values the CS may type, and no others: the field names of every item, plus the report's date and place.
VALUE_NAMES = frozenset({f.name for i in ITEMS for f in i.fields} | {"report_date", "report_place"})
# Blanks the module fills from the records (``_variables``); the template may use these and the master
# data of ``documents.build_context`` besides what the CS types.
FROM_RECORDS = frozenset({
    "fy", "fy_label", "year_end", "turnover", "net_profit", "meetings_held", "meeting_dates",
    "directors_or_kmp", "group_became", "group_ceased", "independents_appointed", "csr_obligation",
    "csr_years", "statutory_auditor", "secretarial_auditor",
})


def section_fragment(key: str, nil: bool = False) -> str:
    return f"s_{key}_nil" if nil else f"s_{key}"


def required_fragments() -> set[str]:
    """Every section of the template this module may ask for: the test that the shipped template has
    them all reads this."""
    names = {FRAME, "annex_aoc2", "annex_csr"}
    for item in ITEMS:
        names.add(section_fragment(item.key))
        if item.nil_label:
            names.add(section_fragment(item.key, nil=True))
    return names


# --- small helpers ------------------------------------------------------------------------------


def _num(value: Any) -> float | None:
    try:
        return None if value is None else float(value)
    except (TypeError, ValueError):
        return None


def _money(value: Any) -> str | None:
    n = _num(value)
    return None if n is None else indian_grouping(Decimal(str(n)), 0)


def _d(day: date | datetime | None) -> str:
    if day is None:
        return ""
    if isinstance(day, datetime):
        day = india_time(day).date()
    return f"{day.day} {day:%B %Y}"


def _in(day: date | None, start: date, end: date) -> bool:
    return day is not None and start <= day <= end


def _names(names: list[str]) -> str:
    if len(names) <= 1:
        return "".join(names)
    return ", ".join(names[:-1]) + " and " + names[-1]


def _regime_for(entity, view) -> tuple[str, str, list[str]]:
    """(regime, why, the regimes the CS may choose)."""
    if entity.entity_class == "opc":
        return ABRIDGED, (
            "a One Person Company: the abridged report of Rule 8A (s.134(3A)); Rule 8 does not apply "
            "(Rule 8(6)). s.134(4) also makes an OPC's report its comments on the auditor's qualifications"
        ), [ABRIDGED, FULL]
    if entity.entity_class == "private":
        small, note = compliance_service._small_company(
            view.facts, view.in_group, view.period_end, prev_facts=view.prev_facts, first_year=view.first_year
        )
        if small:
            return ABRIDGED, (
                f"a small company ({note}): the abridged report of Rule 8A (s.134(3A)); Rule 8 does not apply "
                "(Rule 8(6))"
            ), [ABRIDGED, FULL]
        if small is None:
            return FULL, (
                f"cannot tell whether it is a small company ({note}). The full report is shown: it also says "
                "everything the abridged report of Rule 8A asks for"
            ), [FULL, ABRIDGED]
        return FULL, f"not a small company ({note}): s.134(3) and Rule 8", [FULL]
    return FULL, f"a {entity.entity_class} company: s.134(3) and Rule 8", [FULL]


def _rule6_cover(entity, view) -> tuple[str, list[str]]:
    """Must the company have an audit committee and a nomination and remuneration committee?

    s.177(1) and s.178(1) reach "every listed public company and such other class or classes of
    companies, as may be prescribed"; Rule 6 of the Meetings of Board Rules prescribes "a company
    covered under rule 4 of the Companies (Appointment and Qualification of Directors) Rules, 2014".
    Rule 4(1) reads the figures "as existing on the last date of latest audited financial statements",
    which for the year being reported is the year before it; 4(2) leaves out an unlisted public joint
    venture, wholly owned subsidiary or dormant company."""
    if entity.is_listed:
        return APPLIES, ["a listed company (s.177(1), s.178(1))"]
    cls = entity.entity_class
    if cls not in (*_PUBLIC, "section8"):
        return NOT_APPLICABLE, [
            f"a {cls} company: s.177(1) and s.178(1) reach listed companies and the public companies in "
            "Rule 4 of the Appointment Rules, read with Rule 6 of the Meetings of Board Rules"
        ]
    from app.services.secretarial import demat as demat_service

    if demat_service.setup_of(entity).wholly_owned_subsidiary:
        return NOT_APPLICABLE, ["an unlisted public wholly owned subsidiary is left out by Rule 4(2) of the Appointment Rules"]
    if entity.status == "dormant":
        return NOT_APPLICABLE, ["a dormant company is left out by Rule 4(2) of the Appointment Rules"]
    if view.first_year:
        return UNKNOWN, [
            "the company's first financial year: Rule 4(1) reads the latest audited financial statements, and there "
            "are none yet; confirm"
        ]
    prev = view.prev_facts
    paid_up, turnover = _num(prev.get("paid_up_capital")), _num(prev.get("turnover"))
    borrowings, deposits = _num(prev.get("borrowings")), _num(prev.get("deposits"))
    owed = None if borrowings is None and deposits is None else (borrowings or 0) + (deposits or 0)
    public_note = "" if cls in _PUBLIC else " A section 8 company is covered only if it is a public company."
    caveat = (
        " Rule 4(2) leaves out an unlisted public joint venture, wholly owned subsidiary or dormant company; "
        "the module knows only the wholly-owned flag on the demat setup and the entity's status."
    )
    hits = []
    if paid_up is not None and paid_up >= R4_PAID_UP:
        hits.append(f"paid-up capital {_money(paid_up)} (ten crore or more)")
    if turnover is not None and turnover >= R4_TURNOVER:
        hits.append(f"turnover {_money(turnover)} (one hundred crore or more)")
    if owed is not None and owed > R4_LOANS_DEPOSITS:
        hits.append(f"borrowings and deposits {_money(owed)} (more than fifty crore)")
    if hits:
        reason = f"the preceding year's audited figures show {_names(hits)} (Rule 4(1) of the Appointment Rules)."
        return (APPLIES if cls in _PUBLIC else UNKNOWN), [reason + public_note + caveat]
    missing = [
        label for label, v in (("paid-up capital", paid_up), ("turnover", turnover), ("borrowings and deposits", owed))
        if v is None
    ]
    if missing:
        return UNKNOWN, [
            f"the preceding year's {_names(missing)} not entered; Rule 4(1) of the Appointment Rules reaches a public "
            "company with paid-up capital of ten crore or more, turnover of one hundred crore or more, or loans, "
            "debentures and deposits of more than fifty crore." + public_note
        ]
    return NOT_APPLICABLE, ["below each threshold of Rule 4(1) of the Appointment Rules in the preceding year"]


def _evaluation_cover(entity, view) -> tuple[str, list[str]]:
    """Rule 8(4): "Every listed company and every other public company having a paid up share capital of
    twenty five crore rupees or more calculated at the end of the preceding financial year"."""
    if entity.is_listed:
        return APPLIES, ["a listed company (Rule 8(4))"]
    if entity.entity_class not in (*_PUBLIC, "section8"):
        return NOT_APPLICABLE, [
            f"a {entity.entity_class} company: Rule 8(4) reaches listed companies and public companies with paid-up "
            "capital of twenty-five crore or more"
        ]
    if view.first_year:
        return NOT_APPLICABLE, [
            "the company's first financial year, so there is no preceding year end to test (the module's reading of "
            "Rule 8(4); confirm)"
        ]
    paid_up = _num(view.prev_facts.get("paid_up_capital"))
    if paid_up is None:
        return UNKNOWN, ["paid-up capital at the end of the preceding year is not entered (Rule 8(4): twenty-five crore)"]
    if paid_up >= EVALUATION_PAID_UP:
        if entity.entity_class == "section8":
            return UNKNOWN, [f"paid-up capital {_money(paid_up)} at the end of the preceding year; it applies if the company is public"]
        return APPLIES, [f"a public company with paid-up capital {_money(paid_up)} at the end of the preceding year (Rule 8(4))"]
    return NOT_APPLICABLE, [f"paid-up capital {_money(paid_up)} at the end of the preceding year, under twenty-five crore (Rule 8(4))"]


def _vigil_cover(entity, view) -> tuple[str, list[str]]:
    """s.177(9) and Rule 7(1): every listed company, a company which accepts deposits from the public, and a
    company with borrowings from banks and public financial institutions of more than fifty crore."""
    if entity.is_listed:
        return APPLIES, ["a listed company (s.177(9))"]
    facts = view.facts
    deposits, borrowings = _num(facts.get("deposits")), _num(facts.get("borrowings"))
    if entity.entity_class in _PUBLIC and deposits:
        return UNKNOWN, [
            f"deposits of {_money(deposits)} are recorded; Rule 7(1)(a) applies if they were accepted from the public"
        ]
    if borrowings is not None and borrowings > VIGIL_BORROWINGS:
        return UNKNOWN, [
            f"recorded borrowings of {_money(borrowings)} are over fifty crore; Rule 7(1)(b) counts only borrowings from "
            "banks and public financial institutions, so confirm how much is from them"
        ]
    if borrowings is None:
        return UNKNOWN, ["borrowings are not entered (Rule 7(1)(b): more than fifty crore from banks and public financial institutions)"]
    return NOT_APPLICABLE, ["not listed, no deposits from the public recorded, and borrowings of fifty crore or less (Rule 7(1))"]


# --- the year from the records ------------------------------------------------------------------


async def _board_meetings(db: AsyncSession, entity, start: date, end: date) -> list[dict[str, Any]]:
    meetings = (
        await db.execute(
            select(SecretarialMeeting, SecretarialCommittee.committee_name)
            .outerjoin(SecretarialCommittee, SecretarialCommittee.id == SecretarialMeeting.committee_id)
            .where(
                SecretarialMeeting.entity_id == entity.id,
                SecretarialMeeting.status.in_(_HELD),
                SecretarialMeeting.held_at.is_not(None),
                SecretarialMeeting.meeting_type.in_(("board", "committee")),
            )
            .order_by(SecretarialMeeting.held_at)
        )
    ).all()
    out = []
    for m, committee in meetings:
        held = india_time(m.held_at).date()
        if not _in(held, start, end):
            continue
        present = await db.scalar(
            select(SecretarialAttendance.id).where(SecretarialAttendance.meeting_id == m.id).limit(1)
        )
        names = []
        if present:
            names = list(
                (
                    await db.execute(
                        select(SecretarialPerson.full_name)
                        .join(SecretarialAttendance, SecretarialAttendance.person_id == SecretarialPerson.id)
                        .where(SecretarialAttendance.meeting_id == m.id, SecretarialAttendance.status == "present")
                        .order_by(SecretarialPerson.full_name)
                    )
                ).scalars()
            )
        out.append({
            "type": m.meeting_type,
            "committee": committee,
            "serial_no": m.serial_no,
            "date": held.isoformat(),
            "present": names,
            "attendance_recorded": bool(present),
        })
    return out


async def _independent_directors(db: AsyncSession, entity, start: date, end: date) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            select(SecretarialAppointment, SecretarialPerson)
            .join(SecretarialPerson, SecretarialPerson.id == SecretarialAppointment.person_id)
            .where(
                SecretarialAppointment.entity_id == entity.id,
                SecretarialAppointment.role_type == "director",
                SecretarialAppointment.designation.ilike("%independent%"),
                SecretarialAppointment.appointed_on <= end,
            )
        )
    ).all()
    return [
        {
            "name": p.full_name,
            "din": p.din,
            "appointed_on": a.appointed_on.isoformat(),
            "appointed_in_year": _in(a.appointed_on, start, end),
        }
        for a, p in rows
        if a.ceased_on is None or a.ceased_on >= start
    ]


async def _audit_committee(db: AsyncSession, entity, end: date) -> list[dict[str, Any]]:
    committees = (
        await db.execute(
            select(SecretarialCommittee).where(
                SecretarialCommittee.entity_id == entity.id,
                (SecretarialCommittee.dissolved_on.is_(None)) | (SecretarialCommittee.dissolved_on > end),
            )
        )
    ).scalars().all()
    out = []
    for c in committees:
        label = f"{c.committee_type or ''} {c.committee_name}".lower()
        if "audit" not in label:
            continue
        members = (
            await db.execute(
                select(SecretarialPerson.full_name, SecretarialCommitteeMember.is_chair)
                .join(SecretarialCommitteeMember, SecretarialCommitteeMember.person_id == SecretarialPerson.id)
                .where(
                    SecretarialCommitteeMember.committee_id == c.id,
                    SecretarialCommitteeMember.valid_from <= end,
                    (SecretarialCommitteeMember.valid_to.is_(None)) | (SecretarialCommitteeMember.valid_to > end),
                )
                .order_by(SecretarialCommitteeMember.is_chair.desc(), SecretarialPerson.full_name)
            )
        ).all()
        out.append({"name": c.committee_name, "members": [{"name": n, "chair": chair} for n, chair in members]})
    return out


async def _group(db: AsyncSession, entity, start: date, end: date) -> list[dict[str, Any]]:
    links = (
        await db.execute(
            select(SecretarialGroupLink).where(
                SecretarialGroupLink.entity_id == entity.id,
                SecretarialGroupLink.relation.in_(("subsidiary", "associate", "joint_venture")),
                SecretarialGroupLink.valid_from <= end,
                (SecretarialGroupLink.valid_to.is_(None)) | (SecretarialGroupLink.valid_to >= start),
            ).order_by(SecretarialGroupLink.relation, SecretarialGroupLink.related_entity_name)
        )
    ).scalars().all()
    return [
        {
            "name": g.related_entity_name,
            "cin": g.related_cin,
            "relation": g.relation,
            "holding_pct": _num(g.shareholding_pct),
            "became_in_year": _in(g.valid_from, start, end),
            "ceased_in_year": _in(g.valid_to, start, end),
        }
        for g in links
    ]


async def _s186(db: AsyncSession, entity, start: date, end: date) -> dict[str, Any]:
    rows = (
        await db.execute(
            select(SecretarialS186Entry)
            .where(SecretarialS186Entry.entity_id == entity.id, SecretarialS186Entry.made_on <= end)
            .order_by(SecretarialS186Entry.made_on)
        )
    ).scalars().all()
    made = [
        {
            "type": r.entry_type,
            "party": r.party_name,
            "relation": r.party_relation,
            "amount": _num(r.amount),
            "purpose": r.purpose,
            "made_on": r.made_on.isoformat(),
        }
        for r in rows
        if _in(r.made_on, start, end)
    ]
    outstanding = [r for r in rows if r.repaid_on is None or r.repaid_on > end]
    return {"made_in_year": made, "outstanding_at_year_end": len(outstanding)}


async def _related_parties(db: AsyncSession, entity, start: date, end: date) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            select(SecretarialRelatedParty)
            .where(
                SecretarialRelatedParty.entity_id == entity.id,
                (SecretarialRelatedParty.valid_from.is_(None)) | (SecretarialRelatedParty.valid_from <= end),
                (SecretarialRelatedParty.valid_to.is_(None)) | (SecretarialRelatedParty.valid_to >= start),
            )
            .order_by(SecretarialRelatedParty.party_name)
        )
    ).scalars().all()
    return [{"name": r.party_name, "basis": r.basis, "note": r.relationship_note} for r in rows]


async def _csr_obligation(db: AsyncSession, entity, fy: str) -> dict[str, Any]:
    """Two per cent of the average net profit of the three immediately preceding financial years
    (s.135(5)), or of the years since incorporation if fewer (its first proviso).

    s.135(5) means net profit computed under s.198, which the module does not hold: this is the profit
    on the figures screen, and the row says so."""
    start_year = parse_fy(fy)
    years, profits, missing = [], [], []
    for back in (1, 2, 3):
        label = fy_label(start_year - back)
        _, year_end = fy_period(label, entity.fy_end_mmdd)
        if entity.incorporated_on and entity.incorporated_on > year_end:
            continue
        facts = await financial_facts.get_facts(db, entity, label)
        profit = _num(facts.get("net_profit"))
        years.append(label)
        if profit is None:
            missing.append(label)
        else:
            profits.append(profit)
    if not years:
        return {"years": [], "average": None, "obligation": None, "missing": [], "note": "no preceding financial year"}
    if missing:
        return {"years": years, "average": None, "obligation": None, "missing": missing,
                "note": f"net profit not entered for {', '.join(missing)}"}
    average = sum(profits) / len(profits)
    return {
        "years": years,
        "average": average,
        "obligation": max(average, 0) * 0.02,
        "missing": [],
        "note": "from the profit on the figures screen, not the s.198 computation s.135(5) asks for; confirm",
    }


async def _saved(db: AsyncSession, entity_id: uuid.UUID, company_id: uuid.UUID, fy: str) -> dict[str, Any] | None:
    """What the CS typed for this year last time: the inputs kept with the latest report document."""
    docs = (
        await db.execute(
            select(SecretarialDocument)
            .where(
                SecretarialDocument.company_id == company_id,
                SecretarialDocument.entity_id == entity_id,
                SecretarialDocument.document_type == DOCUMENT_TYPE,
                SecretarialDocument.is_current.is_(True),
            )
            .order_by(SecretarialDocument.creation.desc())
        )
    ).scalars().all()
    for doc in docs:
        inputs = ((doc.generation_inputs or {}).get("form_data") or {}).get("boards_report") or {}
        if inputs.get("fy") == fy:
            return {
                "document_id": str(doc.id),
                "title": doc.title,
                "status": doc.status,
                "version": doc.version,
                "created": doc.creation.isoformat() if doc.creation else None,
                "regime": inputs.get("regime"),
                "values": inputs.get("values") or {},
                "nil": inputs.get("nil") or [],
                "sections": inputs.get("sections") or {},
            }
    return None


async def _template(db: AsyncSession, company_id: uuid.UUID) -> dict[str, Any]:
    try:
        pack = await document_service.get_usable_pack(db, company_id, PACK_CODE)
    except Exception as exc:  # NotFoundError or the "not yet published" ValidationError
        return {"usable": False, "version": None, "reason": getattr(exc, "message", None) or str(exc)}
    missing = sorted(required_fragments() - set(pack.fragments or {}))
    if missing:
        return {
            "usable": False,
            "version": pack.version,
            "reason": (
                f"The published Board's Report template is version {pack.version}, which has no section for each "
                f"item. Version {SECTIONED_VERSION} has them; a CS must review and publish it first."
            ),
        }
    return {"usable": True, "version": pack.version, "reason": None}


# --- the checklist ------------------------------------------------------------------------------


async def build(
    db: AsyncSession,
    entity_id: uuid.UUID,
    company_id: uuid.UUID,
    fy: str,
    *,
    regime: str | None = None,
) -> dict[str, Any]:
    entity = await get_entity(db, entity_id, company_id)
    if entity.kind != "company":
        raise ValidationError(
            "The Board's report under s.134 is a company's; an LLP has none (it files Form 8 and Form 11)",
            field="entity_id",
        )
    parse_fy(fy)
    view = await compliance_service.year_view(db, entity, fy)
    start, end = view.period_start, view.period_end
    default_regime, regime_reason, regime_choices = _regime_for(entity, view)
    if regime is not None and regime not in regime_choices:
        raise ValidationError(
            "The abridged report of Rule 8A is for a One Person Company or a small company only, and this company "
            f"is {regime_reason.split(':')[0]}",
            field="regime",
        )
    saved = await _saved(db, entity_id, company_id, fy)
    if regime is None and saved and saved.get("regime") in regime_choices:
        regime = saved["regime"]
    regime = regime or default_regime

    sheet = await review_sheet.build(db, entity_id, company_id, fy)
    meetings = await _board_meetings(db, entity, start, end)
    board = [m for m in meetings if m["type"] == "board"]
    committees = [m for m in meetings if m["type"] == "committee"]
    independents = await _independent_directors(db, entity, start, end)
    audit_committees = await _audit_committee(db, entity, end)
    group = await _group(db, entity, start, end)
    s186 = await _s186(db, entity, start, end)
    related = await _related_parties(db, entity, start, end)
    rules = {r.code: r for r in await content_service.published_rules(db, company_id)}
    values = dict((saved or {}).get("values") or {})
    nil_saved = set((saved or {}).get("nil") or [])
    sections_saved = dict((saved or {}).get("sections") or {})

    board_roles = ("director",) if regime == ABRIDGED else ("director", "kmp", "secretary")
    changes = [
        {**r, "event": "appointed", "on": r["appointed_on"]} for r in sheet["appointed_in_year"] if r["role"] in board_roles
    ] + [
        {**r, "event": "ceased", "on": r["ceased_on"]} for r in sheet["ceased_in_year"] if r["role"] in board_roles
    ]
    changes.sort(key=lambda r: r["on"] or "")

    facts, prev = view.facts, view.prev_facts
    statutory = [a for a in sheet["auditors"] if a["type"] == "statutory" and a["in_office_at_year_end"]]
    secretarial_auditors = [a for a in sheet["auditors"] if a["type"] == "secretarial"]

    # verdict, reasons, records, missing, default nil, notes: per item.
    judged: dict[str, dict[str, Any]] = {}

    def put(key, verdict=APPLIES, reasons=None, records=None, missing=None, nil_default=None, notes=None):
        judged[key] = {
            "verdict": verdict, "reasons": reasons or [], "records": records or {},
            "missing": missing or [], "nil_default": nil_default, "notes": notes or [],
        }

    figures_missing = [
        label for label, k in (("turnover", "turnover"), ("profit for the year", "net_profit")) if facts.get(k) is None
    ]
    if not view.first_year:
        figures_missing += [
            f"the preceding year's {label}" for label, k in (("turnover", "turnover"), ("profit", "net_profit"))
            if prev.get(k) is None
        ]
    put("financial_summary", records={
        "this_year": {k: facts.get(k) for k in financial_facts.FACT_FIELDS},
        "preceding_year": None if view.first_year else {k: prev.get(k) for k in financial_facts.FACT_FIELDS},
        "source": facts.get("source"),
    }, missing=[f"{m} is not entered on the Financial figures screen" for m in figures_missing])

    put("state_of_affairs")
    put("dividend", records={"dividend_events": [e for e in sheet["capital_events"] if e["type"] == "dividend"]})
    put("reserves")

    special = [e for e in sheet["capital_events"] if e["type"] in ("esop_grant", "esop_exercise")]
    put("share_capital",
        APPLIES if sheet["capital_events"] else NOT_APPLICABLE,
        ["capital changed in the year (from the capital register)"] if sheet["capital_events"]
        else ["no change in share capital is recorded for the year; the rules ask for particulars only where shares "
              "with differential rights, sweat equity or employee stock options were issued"],
        records={"events": sheet["capital_events"]},
        notes=["employee stock options were granted or exercised: Rule 12(9) asks for the scheme's particulars"]
        if special else [])

    put("nature_of_business", nil_default=True)
    put("material_changes")

    became = [g["name"] for g in group if g["became_in_year"]]
    ceased = [g["name"] for g in group if g["ceased_in_year"]]
    put("subsidiaries", records={"companies": group, "became": became, "ceased": ceased},
        nil_default=not group,
        notes=[] if group else ["the group register shows none; an empty register proves nothing, so confirm"])

    deposits = _num(facts.get("deposits"))
    if deposits is None:
        put("deposits", reasons=["deposits at the year end are not entered on the Financial figures screen"],
            missing=["deposits at the year end"])
    else:
        put("deposits", records={"deposits_at_year_end": deposits}, nil_default=deposits == 0,
            notes=[] if deposits == 0 else [f"deposits of {_money(deposits)} are recorded at the year end: give the particulars"])

    put("loans_investments", records=s186, nil_default=not s186["made_in_year"] and not s186["outstanding_at_year_end"],
        notes=[] if s186["made_in_year"] else ["the s.186 register shows nothing made in the year; confirm"])

    put("related_party", records={"related_parties": related},
        notes=["the related-party list is a prompt: the contracts are not recorded here"])

    put("directors_kmp", records={"changes": changes, "directors_at_year_end": sheet["directors"], "kmp_at_year_end": sheet["kmp"]},
        nil_default=not changes)

    if independents:
        put("independent_declaration", reasons=[f"independent directors on the register in the year: {_names([i['name'] for i in independents])}"],
            records={"independent_directors": independents})
    elif entity.is_listed:
        put("independent_declaration", UNKNOWN, ["a listed company must have independent directors (s.149(4)), and none is on the register"])
    else:
        put("independent_declaration", NOT_APPLICABLE, ["no director on the register is designated independent"])

    appointed_ids = [i for i in independents if i["appointed_in_year"]]
    if appointed_ids:
        put("independent_opinion", reasons=[f"appointed in the year: {_names([i['name'] for i in appointed_ids])}"],
            records={"appointed": appointed_ids})
    else:
        put("independent_opinion", NOT_APPLICABLE, ["no independent director was appointed in the year"])

    put("board_meetings", records={"board": board, "committees": committees},
        missing=[] if board else ["no board meeting is recorded as held in the year"],
        notes=[f"{sum(1 for m in board if not m['attendance_recorded'])} board meeting(s) have no attendance recorded"]
        if any(not m["attendance_recorded"] for m in board) else [])

    r6_verdict, r6_reasons = _rule6_cover(entity, view)
    put("audit_committee", r6_verdict, r6_reasons, records={"committees": audit_committees},
        missing=["no audit committee is on the register"] if r6_verdict == APPLIES and not audit_committees else [],
        nil_default=True)
    put("vigil_mechanism", *_vigil_cover(entity, view))
    put("nomination_policy", r6_verdict, r6_reasons)
    put("evaluation", *_evaluation_cover(entity, view))

    put("auditors", records={"statutory_auditors": statutory},
        missing=[] if statutory else ["no statutory auditor is in office at the year end"])

    mr3_verdict, mr3_reasons = compliance_service.size_verdict(
        "MR-3", entity, facts, view.in_group, period_end=end, prev_facts=prev, first_year=view.first_year
    )
    put("secretarial_audit", mr3_verdict, mr3_reasons, records={"secretarial_auditors": secretarial_auditors},
        missing=["no secretarial auditor is on the register"] if mr3_verdict == APPLIES and not secretarial_auditors else [])

    put("cost_records", notes=["whether s.148(1) reaches the company depends on its products or services "
                               "(Companies (Cost Records and Audit) Rules, 2014); the module does not know them"])
    put("fraud")
    website = (entity.website or "").strip()
    if website:
        values.setdefault("annual_return_url", website)
    put("annual_return", records={"website": website or None}, nil_default=not website)

    csr_rule = rules.get("CSR-2")
    if csr_rule is None:
        put("csr", UNKNOWN, ["the CSR rule (CSR-2) is not published, so the module cannot judge s.135(1); a CS must "
                             "review and publish it"])
    else:
        csr_verdict, csr_reasons, _ = await compliance_service.judge(db, view, csr_rule)
        put("csr", csr_verdict, csr_reasons)
    if judged["csr"]["verdict"] != NOT_APPLICABLE:
        judged["csr"]["records"] = {"two_per_cent": await _csr_obligation(db, entity, fy)}

    put("energy")
    put("risk")
    put("internal_controls")
    put("orders")
    put("posh")
    put("maternity")
    put("insolvency")
    put("one_time_settlement")

    items_out = []
    for item in ITEMS:
        j = judged[item.key]
        verdict = j["verdict"]
        reasons = list(j["reasons"])
        if not item.in_regime(regime):
            verdict, reasons = NOT_APPLICABLE, [f"not asked of the abridged report (Rule 8A); in the full report under {item.basis}"]
        nil = item.key in nil_saved if saved else bool(j["nil_default"] and item.nil_label)
        default_included = verdict != NOT_APPLICABLE
        included = bool(sections_saved.get(item.key, default_included))
        fields = [
            {"name": f.name, "label": f.label, "multiline": f.multiline, "value": values.get(f.name, "")}
            for f in item.fields
        ]
        empty = [f["label"] for f in fields if not str(f["value"]).strip()]
        if not included:
            status = "left_out" if verdict != NOT_APPLICABLE else "not_applicable"
        elif j["missing"]:
            status = "missing"
        elif empty and not nil:
            status = "to_fill"
        elif verdict == UNKNOWN:
            status = "cannot_tell"
        else:
            status = "ready"
        items_out.append({
            "key": item.key,
            "heading": item.heading,
            "basis": item.basis_for(regime),
            "verdict": verdict,
            "reasons": reasons,
            "included": included,
            "nil_label": item.nil_label,
            "nil": nil,
            "fields": fields,
            "records": j["records"],
            "missing": j["missing"],
            "notes": j["notes"],
            "hint": item.hint,
            "status": status,
        })

    counts: dict[str, int] = {}
    for i in items_out:
        counts[i["status"]] = counts.get(i["status"], 0) + 1
    return {
        "entity_id": str(entity.id),
        "fy": fy,
        "period_start": start.isoformat(),
        "period_end": end.isoformat(),
        "company": {"name": entity.entity_name, "class": entity.entity_class, "listed": entity.is_listed,
                    "cin": entity.cin or entity.registration_no},
        "regime": regime,
        "regime_default": default_regime,
        "regime_reason": regime_reason,
        "regime_choices": regime_choices,
        "template": await _template(db, company_id),
        "values": {k: v for k, v in values.items() if k in ("report_date", "report_place")},
        "items": items_out,
        "counts": counts,
        "saved": saved,
    }


# --- the report ---------------------------------------------------------------------------------


def _figure(value: Any, name: str) -> str:
    money = _money(value)
    return money if money is not None else f"[{name}]"


def _tables(item: dict[str, Any], regime: str, first_year: bool) -> list[dict[str, Any]]:
    """The records an item prints, as tables. Data, not wording: the wording is the template's."""
    key, rec = item["key"], item["records"]
    if key == "financial_summary":
        this, prev = rec["this_year"], rec["preceding_year"]
        rows = []
        for label, k in (("Turnover", "turnover"), ("Profit / (loss) for the year", "net_profit"),
                         ("Paid-up share capital", "paid_up_capital"), ("Free reserves", "free_reserves"),
                         ("Net worth", "net_worth"), ("Borrowings", "borrowings")):
            if k in ("free_reserves", "net_worth", "borrowings") and this.get(k) is None and (not prev or prev.get(k) is None):
                continue
            rows.append([label, _figure(this.get(k), k),
                         "Not applicable (first year)" if first_year else _figure((prev or {}).get(k), f"prev_{k}")])
        return [{"type": "table", "columns": ["Particulars (Rs.)", "This year", "Preceding year"], "rows": rows}]
    if key == "share_capital" and rec.get("events"):
        return [{"type": "table", "columns": ["Date", "Change", "Shares", "Amount (Rs.)"],
                 "rows": [[e["date"] or "", e["title"] or e["type"], _money(e["shares_allotted"]) or "",
                           _money(e["total_amount"]) or ""] for e in rec["events"]]}]
    if key == "subsidiaries" and rec.get("companies") and not item["nil"]:
        rows = [[g["name"], g["cin"] or "", g["relation"].replace("_", " "),
                 f"{g['holding_pct']:g}%" if g["holding_pct"] is not None else "",
                 "became in the year" if g["became_in_year"] else ("ceased in the year" if g["ceased_in_year"] else "")]
                for g in rec["companies"]]
        return [{"type": "table", "columns": ["Company", "CIN", "Relation", "Holding", "In the year"], "rows": rows}]
    if key == "loans_investments" and rec.get("made_in_year") and not item["nil"]:
        return [{"type": "table", "columns": ["Date", "Type", "Party", "Amount (Rs.)", "Purpose"],
                 "rows": [[r["made_on"], r["type"], r["party"], _money(r["amount"]) or "", r["purpose"] or ""]
                          for r in rec["made_in_year"]]}]
    if key == "directors_kmp" and rec.get("changes"):
        return [{"type": "table", "columns": ["Name", "DIN / PAN", "Designation", "Change", "Date"],
                 "rows": [[c["name"], c["din"] or "", c["designation"] or c["role"], c["event"], c["on"] or ""]
                          for c in rec["changes"]]}]
    if key == "board_meetings" and rec.get("board"):
        out = [{"type": "table", "columns": ["Sr.", "Date of the meeting", "Directors present"],
                "rows": [[str(n), _d(date.fromisoformat(m["date"])),
                          str(len(m["present"])) if m["attendance_recorded"] else "[attendance]"]
                         for n, m in enumerate(rec["board"], 1)]}]
        if rec.get("committees"):
            per: dict[str, int] = {}
            for m in rec["committees"]:
                per[m["committee"] or "Committee"] = per.get(m["committee"] or "Committee", 0) + 1
            out.append({"type": "table", "columns": ["Committee", "Meetings held"],
                        "rows": [[name, str(n)] for name, n in per.items()]})
        return out
    if key == "audit_committee" and rec.get("committees"):
        c = rec["committees"][0]
        return [{"type": "table", "columns": ["Member", ""],
                 "rows": [[m["name"], "Chairperson" if m["chair"] else "Member"] for m in c["members"]]}]
    return []


def _variables(report: dict[str, Any], values: dict[str, str], entity) -> dict[str, Any]:
    """The blanks the template's sections use, from the records and what the CS typed."""
    by = {i["key"]: i for i in report["items"]}
    end = date.fromisoformat(report["period_end"])
    fs = by["financial_summary"]["records"]
    board = by["board_meetings"]["records"].get("board") or []
    group = by["subsidiaries"]["records"]
    ids = by["independent_opinion"]["records"].get("appointed") or []
    two = (by["csr"]["records"] or {}).get("two_per_cent") or {}
    out: dict[str, Any] = {k: v for k, v in values.items() if str(v).strip()}
    out.update({
        "fy": report["fy"],
        "fy_label": _d(end),
        "year_end": _d(end),
        "turnover": _money(fs["this_year"].get("turnover")),
        "net_profit": _money(fs["this_year"].get("net_profit")),
        "meetings_held": str(len(board)) if board else None,
        "meeting_dates": _names([_d(date.fromisoformat(m["date"])) for m in board]) or None,
        "directors_or_kmp": "directors" if report["regime"] == ABRIDGED else "directors or key managerial personnel",
        "group_became": _names(group.get("became") or []) or "none",
        "group_ceased": _names(group.get("ceased") or []) or "none",
        "independents_appointed": _names([i["name"] for i in ids]) or None,
        "csr_obligation": _money(two.get("obligation")),
        "csr_years": ", ".join(two.get("years") or []) or None,
        "statutory_auditor": _names([a["firm"] for a in by["auditors"]["records"].get("statutory_auditors") or []]) or None,
        "secretarial_auditor": _names([a["firm"] for a in by["secretarial_audit"]["records"].get("secretarial_auditors") or []]) or None,
        "report_date": _d(date.fromisoformat(values["report_date"])) if values.get("report_date") else None,
        "report_place": values.get("report_place") or None,
    })
    assert set(out) - VALUE_NAMES <= FROM_RECORDS, set(out) - VALUE_NAMES - FROM_RECORDS
    return {k: v for k, v in out.items() if v is not None}


async def generate(
    db: AsyncSession,
    user: CurrentUser,
    *,
    entity_id: uuid.UUID,
    fy: str,
    regime: str | None = None,
    values: dict[str, str] | None = None,
    nil: list[str] | None = None,
    sections: dict[str, bool] | None = None,
) -> SecretarialDocument:
    """Assemble the report from the published template and save it as a draft document.

    ``values`` are what the CS typed (only the names the items ask for are kept); ``nil`` the items
    whose "nil" wording is wanted; ``sections`` items the CS took out of the report or put into it.
    The draft goes through the document's review and sign-off like any other paper."""
    assert user.company_id is not None
    unknown = sorted(set(values or {}) - VALUE_NAMES)
    if unknown:
        raise ValidationError(f"Not a value the Board's report asks for: {', '.join(unknown)}", field="values")
    bad_keys = sorted((set(nil or []) | set(sections or {})) - set(ITEM_KEYS))
    if bad_keys:
        raise ValidationError(f"Not an item of the Board's report: {', '.join(bad_keys)}", field="sections")
    no_nil = sorted(k for k in (nil or []) if not _BY_KEY[k].nil_label)
    if no_nil:
        raise ValidationError(f"These items have no nil wording: {', '.join(no_nil)}", field="nil")
    if (values or {}).get("report_date"):
        try:
            date.fromisoformat(values["report_date"])
        except ValueError:
            raise ValidationError("The report date must be a date (YYYY-MM-DD)", field="report_date") from None

    pack = await document_service.get_usable_pack(db, user.company_id, PACK_CODE)
    lacking = sorted(required_fragments() - set(pack.fragments or {}))
    if lacking:
        raise ValidationError(
            f"The published Board's Report template is version {pack.version}, which has no section for each item "
            f"(it lacks {', '.join(lacking[:4])}{' and more' if len(lacking) > 4 else ''}). Version "
            f"{SECTIONED_VERSION} has them; a CS must review and publish it first.",
            field="pack_code",
        )

    clean = {k: str(v).strip() for k, v in (values or {}).items() if v is not None}
    # The checklist is re-read with what the CS chose, so the report and the screen cannot disagree.
    report = await build(db, entity_id, user.company_id, fy, regime=regime)
    nil_set = set(nil or [])
    chosen = dict(sections or {})
    # A field the request leaves out keeps what the checklist offers (the website on record, the last
    # draft's text); one sent empty stays empty.
    for item in report["items"]:
        for field in item["fields"]:
            if field["name"] not in clean and str(field["value"]).strip():
                clean[field["name"]] = str(field["value"]).strip()
    entity = await get_entity(db, entity_id, user.company_id)
    variables = _variables(report, clean, entity)
    context = await document_service.build_context(db, entity, variables)
    first_year = report["items"][0]["records"]["preceding_year"] is None

    body: list[dict[str, Any]] = []
    annex: list[dict[str, Any]] = []
    included: list[str] = []
    for item in report["items"]:
        key = item["key"]
        if not chosen.get(key, item["verdict"] != NOT_APPLICABLE):
            continue
        included.append(key)
        item = {**item, "nil": key in nil_set}
        fragment = pack.fragments[section_fragment(key, nil=item["nil"])]
        section = block_lib.resolve(block_lib.validate_tree(fragment, where=f"{PACK_CODE}.{key}"), context)
        body += section + _tables(item, report["regime"], first_year)
        if key == "related_party" and not item["nil"]:
            annex += block_lib.resolve(pack.fragments["annex_aoc2"], context)
        if key == "csr" and item["verdict"] != NOT_APPLICABLE:
            annex += block_lib.resolve(pack.fragments["annex_csr"], context)

    form_data = {
        **variables,
        "boards_report": {
            "fy": fy,
            "regime": report["regime"],
            "values": clean,
            "nil": sorted(nil_set),
            "sections": chosen,
            "included": included,
        },
    }
    report_date = date.fromisoformat(clean["report_date"]) if clean.get("report_date") else None
    return await document_service.generate(
        db,
        user,
        entity_id=entity_id,
        pack_code=PACK_CODE,
        fragment=FRAME,
        form_data=form_data,
        extra_blocks=body,
        annex_blocks=annex,
        title=f"Board's Report for FY {fy}" + (" (abridged, Rule 8A)" if report["regime"] == ABRIDGED else ""),
        source_doctype="Secretarial Entity",
        source_id=entity_id,
        document_date=report_date,
    )
