"""The compliance calendar — generation, status, and the reminder sweep.

Generation is deliberately conservative. It **inserts** rows that do not exist and
refreshes the due date of rows nobody has touched; it never overwrites a status, an
assignee or an SRN. Re-running it after a rule's due date is corrected therefore fixes
the untouched rows and leaves work in progress alone, which is the only behaviour that
makes a "regenerate" button safe to press.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError, ValidationError
from app.core.logging import get_logger
from app.core.security import CurrentUser
from app.models.secretarial import (
    SecretarialComplianceItem,
    SecretarialComplianceReminder,
    SecretarialEntity,
    SecretarialMeeting,
    SecretarialSettings,
)
from app.models.secretarial.compliance import CLOSED_STATUSES, DEFAULT_REMINDER_OFFSETS
from app.schemas.secretarial import (
    ComplianceItemUpdate,
    GenerateCalendarIn,
    GenerateCalendarResult,
)
from app.services.audit import log_audit, serialize_document
from app.services.secretarial import applicability as applicability_engine
from app.services.secretarial import content as content_service
from app.services.secretarial import financial_facts as facts_service
from app.services.secretarial import approvals
from app.services.secretarial import events as events_service
from app.services.secretarial.kyc_tracker import TRIENNIAL_FROM as TRIENNIAL_KYC_FROM
from app.services.secretarial.common import (
    add_months,
    compute_due_date,
    current_fy,
    fy_label,
    fy_period,
    get_entity,
    india_time,
    parse_fy,
    scope_entities,
    enforce_entity_access,
)

logger = get_logger(__name__)

_DOCTYPE = "Secretarial Compliance Item"

# The note the engine writes on a row whose applicability it could not settle. It is the engine's
# own, so the engine may retire it once the figures arrive; anything a person typed is left alone.
UNDECIDED_NOTE = "Applicability could not be decided automatically"
# The engine's own notes on DIR-3 KYC rows (who is due, or why the row was closed).
KYC_NOTE = "DIR-3 KYC once in three years"
_STALE_NOTE = "Now judged not applicable"
# The engine's note on a row it closed because the same duty's other form is on the calendar.
_SWAP_NOTE = "Replaced by"
_ENGINE_NOTES = (UNDECIDED_NOTE, KYC_NOTE, _STALE_NOTE, _SWAP_NOTE)

# Two forms of one duty, of which a company files exactly one for a year: the annual return in MGT-7
# or (a small company) MGT-7A, and four board meetings or (s.173(5)) one in each half of the year.
ALTERNATIVE_FORMS = {
    "MGT-7": "MGT-7A",
    "MGT-7A": "MGT-7",
    "BOARD-MEETINGS-4": "BOARD-MEETINGS-2",
    "BOARD-MEETINGS-2": "BOARD-MEETINGS-4",
}


def _engine_note(notes: str | None) -> bool:
    """Empty, or written by this engine - so the engine may replace it."""
    return not notes or notes.startswith(_ENGINE_NOTES)


def _history(db: AsyncSession, row, to_status: str, reason: str | None, user: CurrentUser) -> None:
    from app.models.secretarial import SecretarialStatusHistory

    db.add(
        SecretarialStatusHistory(
            company_id=row.company_id,
            item_id=row.id,
            from_status=row.status,
            to_status=to_status,
            reason=reason,
            changed_by=user.id,
        )
    )


def _engine_close(db: AsyncSession, row, note: str, user: CurrentUser) -> None:
    """Close an untouched row the engine itself raised, with its reason, on the status trail."""
    _history(db, row, "not_applicable", note, user)
    row.status = "not_applicable"
    row.notes = note
    row.modified_by = user.id


def _engine_reopen(db: AsyncSession, row, status: str, user: CurrentUser) -> None:
    _history(db, row, status, "Reopened by the calendar: the rule applies again on the figures entered.", user)
    row.status = status
    row.notes = None
    row.modified_by = user.id


# The KYC rules, the kind of entity each is for and the seat that holds the DIN.
KYC_RULES = {"DIR-3-KYC": ("company", "director"), "LLP-KYC": ("llp", "designated_partner")}
_ANNUAL_KYC_DUE = {"anchor": "fy_end", "month": 9, "day": 30}
PAS6_RULES = ("PAS-6-H1", "PAS-6-H2")

# s.2(85) read with r.2(1)(t) of the Companies (Specification of Definitions Details) Rules, 2014: a
# small company is a private company whose paid-up capital and turnover do not exceed the prescribed
# limits (and which is not a holding or subsidiary company, a section 8 company or one governed by a
# special Act). The limits have been raised three times, so they are kept with their dates: a year is
# judged by the limits in force on its last day. Newest first.
SMALL_COMPANY_LIMITS: tuple[tuple[date, int, int, str], ...] = (
    (date(2025, 12, 1), 100_000_000, 1_000_000_000,
     "G.S.R. 880(E), in force from 1 December 2025"),
    (date(2022, 9, 15), 40_000_000, 400_000_000,
     "G.S.R. 700(E), in force from 15 September 2022"),
    (date(2021, 4, 1), 20_000_000, 200_000_000,
     "Companies (Specification of Definitions Details) Amendment Rules, 2021, in force from 1 April 2021"),
    (date(2014, 4, 1), 5_000_000, 20_000_000, "s.2(85) as enacted"),
)
# The XBRL rules reach listed companies and their Indian subsidiaries, companies with paid-up capital
# of Rs 5 crore or more or turnover of Rs 100 crore or more, and companies that prepare Ind AS accounts
# (Companies (Filing of Documents and Forms in XBRL) Rules, 2015, r.3). Ind AS is mandatory from a net
# worth of Rs 250 crore (Companies (Indian Accounting Standards) Rules, 2015, r.4).
XBRL_PAID_UP = 50_000_000
XBRL_TURNOVER = 1_000_000_000
IND_AS_NET_WORTH = 2_500_000_000
# Rule 9(1) of the Companies (Appointment and Remuneration of Managerial Personnel) Rules, 2014: the
# secretarial audit reaches every listed company, every public company with paid-up capital of Rs 50
# crore or more or turnover of Rs 250 crore or more, and every company with outstanding loans or
# borrowings from banks or public financial institutions of Rs 100 crore or more.
# Annual return certified by a PCS in MGT-8 (Management and Administration Rules, r.11(2)).
MGT8_PAID_UP = 100_000_000
MGT8_TURNOVER = 500_000_000
MR3_PAID_UP = 500_000_000
MR3_TURNOVER = 2_500_000_000
MR3_BANK_BORROWINGS = 1_000_000_000
# Internal audit, s.138 read with r.13 of the Companies (Accounts) Rules, 2014, on the preceding year.
IA_PAID_UP = 500_000_000
IA_TURNOVER = 2_000_000_000
IA_BANK_BORROWINGS = 1_000_000_000
IA_DEPOSITS = 250_000_000
# Classes that are public companies for the size prongs of r.9(1). A section 8 company may be either.
_PUBLIC_CLASSES = ("public", "nidhi")

_AGM_HELD_STATUSES = ("held", "minutes_draft", "minutes_signed", "closed")


def _num(value) -> float | None:
    try:
        return None if value is None else float(value)
    except (TypeError, ValueError):
        return None


def small_company_limits(on: date) -> tuple[int, int, str]:
    """(paid-up limit, turnover limit, the notification that set them) in force on ``on``."""
    for since, paid_up, turnover, citation in SMALL_COMPANY_LIMITS:
        if on >= since:
            return paid_up, turnover, citation
    _, paid_up, turnover, citation = SMALL_COMPANY_LIMITS[-1]
    return paid_up, turnover, citation


def _small_company(
    facts: dict,
    in_group: bool,
    period_end: date,
    *,
    prev_facts: dict | None = None,
    first_year: bool = False,
) -> tuple[bool | None, str]:
    """Is a private company a small company for the year ending ``period_end``? ``None`` = cannot tell.

    s.2(85) tests the paid-up share capital and the turnover "as per profit and loss account for the
    immediately preceding financial year". The year is judged on its last day, so the paid-up capital is
    the year's own closing figure (``facts``) and the turnover is the preceding year's (``prev_facts``).
    A company in its first financial year has no preceding year, so the turnover test is met: that is
    the module's reading, and the note says so. Only for a private company; the caller checks the class."""
    if in_group:
        # s.2(85): a holding or subsidiary company is never a small company, whatever its size.
        return False, "the group register shows a holding or subsidiary relationship, so it is not a small company"
    limit_paid_up, limit_turnover, citation = small_company_limits(period_end)
    limits = (
        f"a small company has paid-up capital up to {limit_paid_up:,} and turnover for the immediately "
        f"preceding financial year up to {limit_turnover:,} (s.2(85), limits under {citation})"
    )
    paid_up = _num(facts.get("paid_up_capital"))
    turnover = None if first_year else _num((prev_facts or {}).get("turnover"))
    # Small only if *both* are within their limits, so one known figure over its limit settles it.
    if paid_up is not None and paid_up > limit_paid_up:
        return False, (
            f"paid-up capital {paid_up:,.0f} at the year end is over the limit of {limit_paid_up:,} in force "
            f"on {period_end:%d %b %Y} ({citation}), so it is not a small company whatever its turnover"
        )
    if turnover is not None and turnover > limit_turnover:
        return False, (
            f"turnover {turnover:,.0f} for the preceding financial year is over the limit of "
            f"{limit_turnover:,} in force on {period_end:%d %b %Y} ({citation}), so it is not a small "
            "company whatever its paid-up capital"
        )
    if paid_up is None:
        return None, f"paid-up capital at {period_end:%d %b %Y} is not entered ({limits})"
    if turnover is None and not first_year:
        return None, f"turnover for the preceding financial year is not entered ({limits})"
    if first_year:
        small = paid_up <= limit_paid_up
        return small, (
            f"paid-up capital {paid_up:,.0f} against the limit of {limit_paid_up:,} in force on "
            f"{period_end:%d %b %Y} ({citation}); this is the company's first financial year, so there is no "
            "preceding year's turnover to test (the module's reading of s.2(85)(ii); confirm); the group "
            "register shows no holding or subsidiary link"
        )
    small = paid_up <= limit_paid_up and turnover <= limit_turnover
    return small, (
        f"paid-up capital {paid_up:,.0f} at the year end and turnover {turnover:,.0f} for the preceding "
        f"financial year against the small-company limits of {limit_paid_up:,} and {limit_turnover:,} in "
        f"force on {period_end:%d %b %Y} ({citation}); the group register shows no holding or subsidiary link"
    )


def size_verdict(
    rule_code: str,
    entity: SecretarialEntity,
    facts: dict,
    in_group: bool = False,
    *,
    period_end: date | None = None,
    listed_holding: bool = False,
    prev_facts: dict | None = None,
    first_year: bool = False,
) -> tuple[str, list[str]] | None:
    """Overrides for the rules whose applicability turns on the size of the company.

    Returns ``None`` when the rule is decided by its own predicate. The three-way answer is kept:
    a figure that has not been entered gives *cannot tell*, never a silent exemption.
    ``period_end`` is the last day of the year being judged (the limits in force that day apply);
    ``listed_holding`` says the group register shows a holding company whose CIN marks it as listed.
    ``prev_facts`` are the figures for the immediately preceding financial year, which the small-company
    definition (s.2(85)(ii)) and the internal-audit rule (r.13) test; ``first_year`` says the year being
    judged is the company's first, so it has no preceding year.
    """
    V = applicability_engine.Verdict
    period_end = period_end or date.today()
    paid_up, turnover = _num(facts.get("paid_up_capital")), _num(facts.get("turnover"))
    private_company = entity.kind == "company" and entity.entity_class == "private"
    small_args = {"prev_facts": prev_facts, "first_year": first_year}

    if rule_code == "INTERNAL-AUDIT" and entity.kind == "company":
        return _internal_audit_verdict(entity, prev_facts or {}, first_year)

    if rule_code in ("MGT-7", "MGT-7A") and private_company:
        small, note = _small_company(facts, in_group, period_end, **small_args)
        if small is None:
            if rule_code == "MGT-7A":
                return V.NOT_APPLICABLE, ["paid-up capital or the preceding year's turnover is not entered, so MGT-7 is shown"]
            return V.UNKNOWN, [note + "; if the company is a small company file MGT-7A instead"]
        if (rule_code == "MGT-7A") == small:
            return V.APPLIES, [note]
        return V.NOT_APPLICABLE, [note]

    if rule_code in ("BOARD-MEETINGS-4", "BOARD-MEETINGS-2") and private_company:
        # s.173(5): a small company complies with one board meeting in each half of the calendar year,
        # at least ninety days apart. An OPC is decided by the rule's own predicate.
        small, note = _small_company(facts, in_group, period_end, **small_args)
        if small is None:
            if rule_code == "BOARD-MEETINGS-2":
                return V.NOT_APPLICABLE, ["paid-up capital or the preceding year's turnover is not entered, so four meetings are shown"]
            return V.UNKNOWN, [
                note + "; a small company needs only one board meeting in each half of the calendar "
                "year under s.173(5)"
            ]
        if (rule_code == "BOARD-MEETINGS-2") == small:
            return V.APPLIES, [note]
        return V.NOT_APPLICABLE, [note]

    if rule_code == "MR-3" and entity.kind == "company":
        return _mr3_verdict(entity, facts, paid_up, turnover)

    if rule_code == "MGT-8" and entity.kind == "company":
        return _mgt8_verdict(entity, paid_up, turnover)

    if rule_code == "AOC-4-XBRL" and entity.kind == "company":
        if entity.is_listed:
            return V.APPLIES, ["a listed company"]
        if listed_holding:
            return V.APPLIES, [
                "the group register shows a holding company whose CIN marks it as listed; Indian "
                "subsidiaries of listed companies file in XBRL (r.3(1)(i))"
            ]
        net_worth = _num(facts.get("net_worth"))
        if net_worth is not None and net_worth >= IND_AS_NET_WORTH:
            return V.APPLIES, [
                f"net worth {net_worth:,.0f} is at or above {IND_AS_NET_WORTH:,}, so Ind AS is mandatory, "
                "and companies preparing Ind AS accounts file in XBRL (r.3(1)(iv))"
            ]
        if paid_up is None and turnover is None:
            return V.UNKNOWN, [
                f"paid-up capital and turnover are not entered (XBRL applies from {XBRL_PAID_UP:,} "
                f"paid-up or {XBRL_TURNOVER:,} turnover)"
            ]
        if (paid_up or 0) >= XBRL_PAID_UP or (turnover or 0) >= XBRL_TURNOVER:
            return V.APPLIES, ["paid-up capital or turnover is at or above the XBRL threshold"]
        if paid_up is None or turnover is None:
            return V.UNKNOWN, ["one of paid-up capital and turnover is not entered"]
        return V.NOT_APPLICABLE, [
            "paid-up capital and turnover are both below the XBRL thresholds and no listed holding company "
            "is on the group register; XBRL still applies if the company prepares Ind AS accounts (for "
            "example because its holding company does)"
        ]

    return None


def _mgt8_verdict(entity: SecretarialEntity, paid_up: float | None, turnover: float | None) -> tuple[str, list[str]]:
    """r.11(2) of the Management and Administration Rules: listed, or paid-up capital of Rs 10 crore
    or more, or turnover of Rs 50 crore or more."""
    V = applicability_engine.Verdict
    limits = f"paid-up capital of {MGT8_PAID_UP:,} or more, or turnover of {MGT8_TURNOVER:,} or more (r.11(2))"
    if entity.is_listed:
        return V.APPLIES, ["a listed company (r.11(2))"]
    if (paid_up is not None and paid_up >= MGT8_PAID_UP) or (turnover is not None and turnover >= MGT8_TURNOVER):
        return V.APPLIES, [f"paid-up capital {paid_up or 0:,.0f}, turnover {turnover or 0:,.0f}: at or above " + limits]
    if paid_up is None or turnover is None:
        missing = " and ".join(n for n, v in (("paid-up capital", paid_up), ("turnover", turnover)) if v is None)
        return V.UNKNOWN, [f"{missing} not entered; MGT-8 applies at " + limits]
    return V.NOT_APPLICABLE, [f"paid-up capital {paid_up:,.0f} and turnover {turnover:,.0f} are below " + limits]


def _internal_audit_verdict(
    entity: SecretarialEntity, prev: dict, first_year: bool
) -> tuple[str, list[str]]:
    """s.138 read with r.13 of the Companies (Accounts) Rules, 2014. Every test is on the *preceding*
    financial year: listed companies; unlisted public companies with paid-up capital of Rs 50 crore,
    turnover of Rs 200 crore, bank or PFI borrowings of Rs 100 crore, or deposits of Rs 25 crore; private
    companies with that turnover or those borrowings.

    The recorded borrowings are total borrowings at the year end. At or above the threshold the CS is
    asked how much is from banks or public financial institutions; below it at the year end, the rule's
    "at any point of time during the preceding financial year" may still have been met, and the note says
    so."""
    V = applicability_engine.Verdict
    rule = "r.13 of the Companies (Accounts) Rules, 2014"
    if entity.is_listed:
        return V.APPLIES, [f"a listed company ({rule})"]
    if first_year:
        return V.NOT_APPLICABLE, [
            f"the company's first financial year: {rule} tests the preceding financial year, so it applies "
            "from the second year at the earliest"
        ]
    cls = entity.entity_class
    public_like = cls in _PUBLIC_CLASSES
    private_like = cls in ("private", "opc", "producer")
    if not (public_like or private_like or cls == "section8"):
        return V.NOT_APPLICABLE, [f"{rule} reaches companies only"]

    paid_up = _num(prev.get("paid_up_capital"))
    turnover = _num(prev.get("turnover"))
    borrowings = _num(prev.get("borrowings"))
    deposits = _num(prev.get("deposits"))
    year = "in the preceding financial year"

    if turnover is not None and turnover >= IA_TURNOVER:
        return V.APPLIES, [f"turnover {turnover:,.0f} {year} is at or above {IA_TURNOVER:,} ({rule})"]
    public_hit = None
    if paid_up is not None and paid_up >= IA_PAID_UP:
        public_hit = f"paid-up capital {paid_up:,.0f} {year} is at or above {IA_PAID_UP:,}"
    elif deposits is not None and deposits >= IA_DEPOSITS:
        public_hit = f"deposits of {deposits:,.0f} {year} are at or above {IA_DEPOSITS:,}"
    if public_hit and public_like:
        return V.APPLIES, [f"an unlisted public company: {public_hit} ({rule})"]
    if public_hit and cls == "section8":
        return V.UNKNOWN, [f"a section 8 company: {public_hit}; it applies if the company is public ({rule})"]
    if borrowings is not None and borrowings >= IA_BANK_BORROWINGS:
        return V.UNKNOWN, [
            f"recorded borrowings of {borrowings:,.0f} {year} are at or above {IA_BANK_BORROWINGS:,}; {rule} "
            "counts only loans or borrowings from banks or public financial institutions, so confirm how much "
            "of it is from them"
        ]

    missing = [name for name, value in (("turnover", turnover), ("borrowings", borrowings)) if value is None]
    if public_like or cls == "section8":
        missing += [name for name, value in (("paid-up capital", paid_up), ("deposits", deposits)) if value is None]
    if missing:
        return V.UNKNOWN, [
            f"{', '.join(missing)} for the preceding financial year not entered; an internal auditor is needed "
            f"from turnover of {IA_TURNOVER:,} or bank or PFI borrowings of {IA_BANK_BORROWINGS:,}"
            + (f", and in a public company from paid-up capital of {IA_PAID_UP:,} or deposits of {IA_DEPOSITS:,}"
               if public_like or cls == "section8" else "")
            + f" ({rule})"
        ]
    return V.NOT_APPLICABLE, [
        f"below the {rule} thresholds on the preceding year's figures; the borrowings and deposits tests are "
        "met if the limit was crossed at any point during that year, and the figures held are year-end ones"
    ]


def _mr3_verdict(
    entity: SecretarialEntity, facts: dict, paid_up: float | None, turnover: float | None
) -> tuple[str, list[str]]:
    """r.9(1): listed; public and large; or any company with large bank borrowings."""
    V = applicability_engine.Verdict
    if entity.is_listed:
        return V.APPLIES, ["a listed company (r.9(1))"]
    borrowings = _num(facts.get("borrowings"))
    public_like = entity.entity_class in _PUBLIC_CLASSES
    maybe_public = public_like or entity.entity_class == "section8"
    missing: list[str] = []

    if maybe_public:
        if (paid_up is not None and paid_up >= MR3_PAID_UP) or (
            turnover is not None and turnover >= MR3_TURNOVER
        ):
            note = (
                f"paid-up capital of {MR3_PAID_UP:,} or more, or turnover of {MR3_TURNOVER:,} or more "
                "(r.9(1)(a) and (b))"
            )
            if public_like:
                return V.APPLIES, ["a public company with " + note]
            return V.UNKNOWN, ["a section 8 company with " + note + ": it applies if the company is public"]
        if paid_up is None:
            missing.append("paid-up capital")
        if turnover is None:
            missing.append("turnover")

    if borrowings is not None and borrowings >= MR3_BANK_BORROWINGS:
        return V.UNKNOWN, [
            f"recorded borrowings of {borrowings:,.0f} are at or above {MR3_BANK_BORROWINGS:,}; r.9(1)(c) "
            "counts only loans or borrowings from banks or public financial institutions, so confirm how "
            "much of it is from them"
        ]
    if borrowings is None:
        missing.append("borrowings")

    if missing:
        reach = (
            f"public companies with paid-up capital of {MR3_PAID_UP:,} or turnover of {MR3_TURNOVER:,}, "
            "and any company with "
            if maybe_public
            else "any company with "
        )
        return V.UNKNOWN, [
            f"{', '.join(missing)} not entered; the secretarial audit (r.9(1)) reaches listed companies, "
            f"{reach}loans or borrowings from banks or public financial institutions of "
            f"{MR3_BANK_BORROWINGS:,} or more"
        ]
    return V.NOT_APPLICABLE, [
        "not listed, below the r.9(1) size thresholds and with borrowings under "
        f"{MR3_BANK_BORROWINGS:,}; check SEBI LODR reg. 24A if it is a material unlisted subsidiary of a "
        "listed company"
    ]


async def _in_group(
    db: AsyncSession, entity: SecretarialEntity, period_start: date, period_end: date
) -> bool:
    """Is the company a holding, subsidiary or fellow subsidiary at any point in the year?

    Read from the group register. An empty register proves nothing (most groups are not recorded),
    so this can only ever rule a company *out* of the small-company relief, never into it."""
    from app.models.secretarial import SecretarialGroupLink

    hit = await db.scalar(
        select(SecretarialGroupLink.id).where(
            SecretarialGroupLink.entity_id == entity.id,
            SecretarialGroupLink.relation.in_(("holding", "subsidiary", "fellow_subsidiary")),
            SecretarialGroupLink.valid_from <= period_end,
            (SecretarialGroupLink.valid_to.is_(None)) | (SecretarialGroupLink.valid_to >= period_start),
        ).limit(1)
    )
    return hit is not None


async def prior_year_facts(
    db: AsyncSession, entity: SecretarialEntity, fy: str
) -> tuple[dict, bool]:
    """The figures for the financial year before ``fy``, and whether ``fy`` is the company's first.

    Several tests in the Act read the *immediately preceding* financial year: s.135(1) (CSR), s.2(85)(ii)
    (the small company's turnover) and r.13 of the Accounts Rules (internal audit). A first year has no
    preceding year, which is not the same as one whose figures are missing."""
    period_start, period_end = fy_period(fy, entity.fy_end_mmdd)
    if entity.incorporated_on and period_start <= entity.incorporated_on <= period_end:
        return {}, True
    return await facts_service.get_facts(db, entity, fy_label(parse_fy(fy) - 1)), False


async def _listed_holding(
    db: AsyncSession, entity: SecretarialEntity, period_start: date, period_end: date
) -> bool:
    """Does the group register show a holding company whose CIN marks it as listed (starts with L)?"""
    from app.models.secretarial import SecretarialGroupLink

    cins = (
        await db.execute(
            select(SecretarialGroupLink.related_cin).where(
                SecretarialGroupLink.entity_id == entity.id,
                SecretarialGroupLink.relation == "holding",
                SecretarialGroupLink.valid_from <= period_end,
                (SecretarialGroupLink.valid_to.is_(None)) | (SecretarialGroupLink.valid_to >= period_start),
            )
        )
    ).scalars().all()
    return any((cin or "").strip().upper().startswith("L") for cin in cins)


async def _kyc_verdict(
    db: AsyncSession, entity: SecretarialEntity, rule_code: str, period_end: date
) -> tuple[str, list[str]] | None:
    """DIR-3 KYC for the year ending ``period_end``, judged director by director.

    Under the amended Rule 12A (G.S.R. 943(E), from 31 March 2026) each DIN holder files once in three
    financial years, so whether a company's board has a filing due in a year depends on when each
    director last filed. ``None`` for years under the old annual rule (the rule's predicate decides)
    and for entities of the other kind. A director whose last filing is not recorded is *cannot tell*,
    never an exemption."""
    from app.models.secretarial import SecretarialAppointment, SecretarialPerson
    from app.services.secretarial import kyc_tracker as kyc

    kind, seat = KYC_RULES[rule_code]
    if entity.kind != kind or kyc.kyc_regime(period_end) == "annual":
        return None
    V = applicability_engine.Verdict
    people = (
        await db.execute(
            select(SecretarialPerson)
            .join(SecretarialAppointment, SecretarialAppointment.person_id == SecretarialPerson.id)
            .where(
                SecretarialAppointment.entity_id == entity.id,
                SecretarialAppointment.role_type == seat,
                SecretarialAppointment.appointed_on <= period_end,
                (SecretarialAppointment.ceased_on.is_(None)) | (SecretarialAppointment.ceased_on > period_end),
            )
            .order_by(SecretarialPerson.full_name)
        )
    ).scalars().unique().all()
    holders = "designated partners" if kind == "llp" else "directors"
    if not people:
        return V.UNKNOWN, [
            f"no serving {holders} are recorded for the year; under {kyc.KYC_AMENDMENT} each DIN holder "
            "files DIR-3 KYC Web once every three financial years, by 30 June"
        ]

    year = period_end.year
    due, filed, unknown, later = [], [], [], []
    readings: list[str] = []  # new DINs dated from the allotment, the module's reading of the rule
    for person in people:
        base, kind = kyc.kyc_base(person.kyc_verified_on, person.din_allotted_on)
        if base is None:
            unknown.append(person.full_name)
        elif kind == "allotment":
            first = kyc.next_kyc_due(base)
            if not kyc.held_on_year_end(base, period_end):
                later.append(f"{person.full_name} (DIN allotted on {kyc.long_date(base)}, after the year end)")
            elif kyc.kyc_due_in_year(base, period_end):
                due.append(f"{person.full_name} (first filing; DIN allotted on {kyc.long_date(base)})")
                readings.append(kyc.allotment_reading(base))
            else:
                later.append(f"{person.full_name} by {kyc.long_date(first)} (first filing; DIN allotted on {kyc.long_date(base)})")
                readings.append(kyc.allotment_reading(base))
        elif kyc.kyc_covered_year(base) == year:
            filed.append(f"{person.full_name} (filed {kyc.long_date(base)})")
        elif kyc.kyc_due_in_year(base, period_end):
            due.append(f"{person.full_name} (last filed {kyc.long_date(base)})")
        else:
            later.append(f"{person.full_name} by {kyc.long_date(kyc.next_kyc_due(base))}")

    reasons: list[str] = []
    if due:
        reasons.append(f"DIR-3 KYC Web due by {kyc.long_date(date(year, 6, 30))} for " + ", ".join(due))
    if filed:
        reasons.append("already filed for this year: " + ", ".join(filed))
    if unknown:
        reasons.append(
            "last DIR-3 KYC filing not recorded for " + ", ".join(unknown) + "; record it on the KYC "
            "tracker so the three-year cycle can be worked out"
        )
    if later:
        reasons.append("next due: " + ", ".join(later))
    # One explanation of the new-DIN reading is enough; the first is as good as any.
    if readings:
        reasons.append(readings[0])
    reasons.append(f"once every three financial years under {kyc.KYC_AMENDMENT}")

    if due or filed:
        return V.APPLIES, reasons
    if unknown:
        return V.UNKNOWN, reasons
    return V.NOT_APPLICABLE, reasons


@dataclass
class YearView:
    """What the calendar knows about one entity for one financial year: its figures, the preceding
    year's, and the registers the size tests read. Built once per entity-year and shared by every rule."""

    entity: SecretarialEntity
    fy: str
    period_start: date
    period_end: date
    facts: dict
    prev_facts: dict
    first_year: bool
    in_group: bool
    listed_holding: bool
    context: dict
    demat_scope: dict | None = None


async def year_view(db: AsyncSession, entity: SecretarialEntity, fy: str) -> YearView:
    period_start, period_end = fy_period(fy, entity.fy_end_mmdd)
    # Phase 4: thresholds are decided from real numbers where we have them. An entity whose books
    # are in this account gets them derived from the ledger; everyone else from what was typed in.
    facts = await facts_service.get_facts(db, entity, fy) or {}
    prev_facts, first_year = await prior_year_facts(db, entity, fy)
    return YearView(
        entity=entity,
        fy=fy,
        period_start=period_start,
        period_end=period_end,
        facts=facts,
        prev_facts=prev_facts or {},
        first_year=first_year,
        in_group=await _in_group(db, entity, period_start, period_end),
        listed_holding=await _listed_holding(db, entity, period_start, period_end),
        context=applicability_engine.build_context(entity, facts, prev_facts, first_year=first_year),
    )


async def judge(db: AsyncSession, view: YearView, rule) -> tuple[str, list[str], bool]:
    """Does ``rule`` apply to the entity for the year? (verdict, reasons, judged director by director).

    The one place a rule is decided, so the calendar and the "why does this apply" screen cannot
    disagree: the rule's own predicate, then the size tests, the demat scope for PAS-6 and the
    three-year DIR-3 KYC cycle, each of which overrides the predicate where it has something to say."""
    entity = view.entity
    verdict, reasons = applicability_engine.evaluate(rule.applicability, view.context)
    override = size_verdict(
        rule.code, entity, view.facts, view.in_group,
        period_end=view.period_end, listed_holding=view.listed_holding,
        prev_facts=view.prev_facts, first_year=view.first_year,
    )
    if override is not None:
        verdict, reasons = override
    if rule.code in PAS6_RULES and entity.kind == "company":
        # Rule 9A (unlisted public) and Rule 9B (private, not small): PAS-6 every half-year.
        from app.services.secretarial import demat as demat_service

        if view.demat_scope is None:
            view.demat_scope = await demat_service.scope(db, entity, up_to=view.period_end)
        half_end = (
            add_months(view.period_start, 6) - timedelta(days=1)
            if rule.code == "PAS-6-H1"
            else view.period_end
        )
        pas6 = demat_service.pas6_verdict(view.demat_scope, half_end)
        if pas6 is not None:
            verdict, reasons = pas6
    if rule.code in KYC_RULES:
        kyc_override = await _kyc_verdict(db, entity, rule.code, view.period_end)
        if kyc_override is not None:
            return kyc_override[0], kyc_override[1], True
    return verdict, reasons, False


async def held_agm_date(
    db: AsyncSession, entity: SecretarialEntity, period_end: date
) -> date | None:
    """The date the AGM for the year ending ``period_end`` was actually held, if it has been.

    The first AGM held after the year closed, within fifteen months of it - late is still *that*
    year's AGM, and a meeting inside the year belongs to the year before."""
    rows = (
        await db.execute(
            select(SecretarialMeeting.held_at)
            .where(
                SecretarialMeeting.entity_id == entity.id,
                SecretarialMeeting.meeting_type == "agm",
                SecretarialMeeting.status.in_(_AGM_HELD_STATUSES),
                SecretarialMeeting.held_at.is_not(None),
            )
            .order_by(SecretarialMeeting.held_at)
        )
    ).scalars().all()
    limit = add_months(period_end, 15)
    for held_at in rows:
        d = india_time(held_at).date()  # the day in India, not in UTC
        if period_end < d <= limit:
            return d
    return None


async def refresh_for_agm(db: AsyncSession, user: CurrentUser, meeting: SecretarialMeeting) -> int:
    """An AGM has just been held: move the AGM-linked deadlines of its year onto the real date.

    Reuses the sweep, which only touches rows nobody has started, so work in progress keeps its date.
    Returns the number of rows refreshed."""
    if meeting.meeting_type != "agm" or meeting.held_at is None:
        return 0
    entity = await db.get(SecretarialEntity, meeting.entity_id)
    if entity is None:
        return 0
    held = india_time(meeting.held_at).date()
    # The financial year that closed most recently before the meeting.
    start, _ = fy_period(current_fy(held, entity.fy_end_mmdd), entity.fy_end_mmdd)
    fy = current_fy(start - timedelta(days=1), entity.fy_end_mmdd)
    result = await generate_calendar(db, GenerateCalendarIn(fy=fy, entity_id=entity.id), user)
    return result.items_refreshed


# Statuses the sweep is allowed to move automatically. Anything a human has picked
# up (in_progress, pending_review, filed…) is left alone.
_AUTO_STATUSES = ("upcoming", "due", "overdue")


async def generate_calendar(
    db: AsyncSession, payload: GenerateCalendarIn, user: CurrentUser
) -> GenerateCalendarResult:
    assert user.company_id is not None
    parse_fy(payload.fy)  # reject a malformed year before touching any entity

    if payload.entity_id:
        entities = [await get_entity(db, payload.entity_id, user.company_id)]
    else:
        entities = list(
            (
                await db.execute(
                    select(SecretarialEntity).where(
                        SecretarialEntity.company_id == user.company_id,
                        SecretarialEntity.status == "active",
                    )
                )
            )
            .scalars()
            .all()
        )

    rules = await content_service.published_rules(db, user.company_id)
    all_rules = await content_service.list_rules(db, user.company_id)
    unpublished = len([r for r in all_rules if r.review_status != "published"])

    created = refreshed = skipped = 0
    unknown_applicability: list[str] = []

    for entity in entities:
        view = await year_view(db, entity, payload.fy)
        period_start, period_end, is_first_fy = view.period_start, view.period_end, view.first_year

        existing = {
            row.rule_code: row
            for row in (
                (
                    await db.execute(
                        select(SecretarialComplianceItem).where(
                            SecretarialComplianceItem.company_id == user.company_id,
                            SecretarialComplianceItem.entity_id == entity.id,
                            SecretarialComplianceItem.fy == payload.fy,
                        )
                    )
                )
                .scalars()
                .all()
            )
        }

        agm_held_on = await held_agm_date(db, entity, period_end)

        # Every rule is judged before any row is touched, so a row can be read against its
        # alternative (MGT-7 against MGT-7A) whichever comes first in the catalogue.
        judged = {
            rule.code: await judge(db, view, rule)
            for rule in rules
            # Event rules are raised when the event happens (events.py), not by the year turning.
            if rule.code not in events_service.EVENT_ONLY_CODES
        }

        for rule in rules:
            if rule.code not in judged:
                continue
            verdict, reasons, kyc_judged = judged[rule.code]
            if verdict == applicability_engine.Verdict.NOT_APPLICABLE:
                stale = existing.get(rule.code)
                alternative = ALTERNATIVE_FORMS.get(rule.code)
                untouched = (
                    stale is not None and stale.status in _AUTO_STATUSES and _engine_note(stale.notes)
                )
                if kyc_judged and untouched:
                    # A row the old annual KYC rule raised for a year in which, under the amended
                    # rule, no director owes a filing. The law changed, not a figure, and nobody has
                    # touched the row, so it is closed - with the reason and each director's next date.
                    _engine_close(
                        db, stale, f"{KYC_NOTE}: closed by the calendar. " + "; ".join(reasons) + ".", user
                    )
                elif (
                    untouched
                    and alternative is not None
                    and judged.get(alternative, (applicability_engine.Verdict.NOT_APPLICABLE,))[0]
                    != applicability_engine.Verdict.NOT_APPLICABLE
                ):
                    # D9: the same duty in its other form is on the calendar for the year (a company
                    # that is now small files MGT-7A, not MGT-7). Leaving both open shows two overdue
                    # annual returns; closing this one tells nobody they owe nothing, because the other
                    # is there. Reopened below if the figures swing back.
                    _engine_close(
                        db, stale,
                        f"{_SWAP_NOTE} {alternative} for this year: " + "; ".join(reasons) + ".", user,
                    )
                elif (
                    stale is not None
                    and stale.status in _AUTO_STATUSES
                    and _engine_note(stale.notes)
                    and not (stale.notes or "").startswith(_STALE_NOTE)
                ):
                    # Added earlier (as "cannot tell", or under older figures or limits); the rule now
                    # says no. Nothing is removed on the strength of a number moving, but the row must
                    # say so.
                    stale.notes = (
                        f"{_STALE_NOTE} from the figures entered: "
                        + "; ".join(reasons)
                        + ". Mark it not applicable if you agree."
                    )
                    stale.modified_by = user.id
                skipped += 1
                continue
            # Never silently exempt a company because a figure is missing — that is how a
            # compliance tool tells someone they owe nothing. The row is created (or kept) and
            # flagged for a human instead; it is counted below, once it is known to be on the
            # calendar, so the summary never reports rows that were skipped.
            # An entity incorporated after the year closed has no obligations for it.
            if entity.incorporated_on and entity.incorporated_on > period_end:
                skipped += 1
                continue

            due_formula = rule.due_formula
            if rule.code in KYC_RULES and period_end < TRIENNIAL_KYC_FROM:
                # A year under the old annual rule keeps its 30 September date, whichever version
                # of the rule is published now.
                due_formula = _ANNUAL_KYC_DUE
            due_on = compute_due_date(
                due_formula,
                period_start=period_start,
                period_end=period_end,
                is_first_fy=is_first_fy,
                agm_held_on=agm_held_on,
            )
            if due_on is None:
                # Event-based rules are created when the event is captured, not here.
                continue
            if verdict == applicability_engine.Verdict.UNKNOWN:
                unknown_applicability.append(f"{entity.entity_name}: {rule.code}")

            if verdict == applicability_engine.Verdict.UNKNOWN:
                engine_notes = UNDECIDED_NOTE + ": " + "; ".join(reasons)
            elif kyc_judged:
                engine_notes = f"{KYC_NOTE}: " + "; ".join(reasons) + "."
            else:
                engine_notes = None

            row = existing.get(rule.code)
            if (
                row is not None
                and row.status == "not_applicable"
                and (row.notes or "").startswith(_SWAP_NOTE)
            ):
                # Closed earlier because its alternative was the form for the year; now it is again.
                _engine_reopen(db, row, "overdue" if due_on < date.today() else "upcoming", user)
            if row is None:
                db.add(
                    SecretarialComplianceItem(
                        company_id=user.company_id,
                        entity_id=entity.id,
                        rule_id=rule.id,
                        rule_code=rule.code,
                        title=rule.title,
                        form_code=rule.form_code,
                        act_section=" ".join(filter(None, [rule.act, rule.section])) or None,
                        fy=payload.fy,
                        period_start=period_start,
                        period_end=period_end,
                        due_on=due_on,
                        status="overdue" if due_on < date.today() else "upcoming",
                        notes=engine_notes,
                        owner=user.id,
                        modified_by=user.id,
                    )
                )
                created += 1
            elif row.status in _AUTO_STATUSES and row.due_on != due_on:
                # Only correct rows nobody has started working on.
                row.due_on = due_on
                row.rule_id = rule.id
                row.title = rule.title
                row.modified_by = user.id
                refreshed += 1

            if (
                row is not None
                and row.status in _AUTO_STATUSES
                and _engine_note(row.notes)
                and (row.notes or None) != engine_notes
            ):
                # The engine's own note is kept current: a doubt that has been settled is cleared,
                # a doubt that has arisen is flagged, and the KYC row says who is due. A note a
                # person wrote is never touched.
                row.notes = engine_notes
                row.modified_by = user.id

    await db.flush()
    await db.commit()

    if unpublished:
        logger.info(
            "secretarial_calendar_unpublished_rules_ignored",
            company_id=str(user.company_id),
            count=unpublished,
        )
    if unknown_applicability:
        logger.info(
            "secretarial_calendar_applicability_unknown",
            company_id=str(user.company_id),
            count=len(unknown_applicability),
        )

    return GenerateCalendarResult(
        fy=payload.fy,
        entities_processed=len(entities),
        rules_evaluated=len(rules),
        items_created=created,
        items_refreshed=refreshed,
        items_skipped_not_applicable=skipped,
        unpublished_rules_ignored=unpublished,
        applicability_unknown=len(unknown_applicability),
    )


async def refresh_statuses(db: AsyncSession, company_id: uuid.UUID, *, on: date | None = None) -> int:
    """Move ``upcoming`` → ``due`` → ``overdue`` as dates pass. Touches nothing else."""
    today = on or date.today()
    rows = (
        (
            await db.execute(
                select(SecretarialComplianceItem).where(
                    SecretarialComplianceItem.company_id == company_id,
                    SecretarialComplianceItem.status.in_(_AUTO_STATUSES),
                )
            )
        )
        .scalars()
        .all()
    )
    changed = 0
    for row in rows:
        if row.due_on < today:
            target = "overdue"
        elif (row.due_on - today).days <= 30:
            target = "due"
        else:
            target = "upcoming"
        if row.status != target:
            row.status = target
            changed += 1
    if changed:
        await db.flush()
        await db.commit()
    return changed


async def list_items(
    db: AsyncSession,
    company_id: uuid.UUID,
    *,
    entity_id: uuid.UUID | None = None,
    fy: str | None = None,
    status: str | None = None,
    open_only: bool = False,
    due_before: date | None = None,
    assigned_to: uuid.UUID | None = None,
    page: int = 1,
    page_size: int = 100,
) -> tuple[list[tuple[SecretarialComplianceItem, str]], int]:
    stmt = (
        select(SecretarialComplianceItem, SecretarialEntity.entity_name)
        .join(SecretarialEntity, SecretarialEntity.id == SecretarialComplianceItem.entity_id)
        .where(SecretarialComplianceItem.company_id == company_id)
    )
    if entity_id:
        stmt = stmt.where(SecretarialComplianceItem.entity_id == entity_id)
    # Plan §8.1: a delegated user sees only the entities their grant named.
    stmt = await scope_entities(db, stmt, SecretarialComplianceItem.entity_id, company_id)
    if fy:
        stmt = stmt.where(SecretarialComplianceItem.fy == fy)
    if status:
        stmt = stmt.where(SecretarialComplianceItem.status == status)
    if open_only:
        stmt = stmt.where(SecretarialComplianceItem.status.notin_(CLOSED_STATUSES))
    if due_before:
        stmt = stmt.where(SecretarialComplianceItem.due_on <= due_before)
    if assigned_to:
        stmt = stmt.where(SecretarialComplianceItem.assigned_to_user_id == assigned_to)

    stmt = stmt.order_by(SecretarialComplianceItem.due_on, SecretarialEntity.entity_name)
    total = (
        await db.execute(select(func.count()).select_from(stmt.order_by(None).subquery()))
    ).scalar_one()
    rows = (await db.execute(stmt.limit(page_size).offset((page - 1) * page_size))).all()
    return [(row[0], row[1]) for row in rows], int(total)


async def get_item(
    db: AsyncSession, item_id: uuid.UUID, company_id: uuid.UUID
) -> SecretarialComplianceItem:
    item = await db.get(SecretarialComplianceItem, item_id)
    if item is None or item.company_id != company_id:
        raise NotFoundError("Compliance item not found")
    await enforce_entity_access(db, item.entity_id, company_id, "Compliance item")
    return item


async def update_item(
    db: AsyncSession, item_id: uuid.UUID, payload: ComplianceItemUpdate, user: CurrentUser
) -> SecretarialComplianceItem:
    assert user.company_id is not None
    item = await get_item(db, item_id, user.company_id)
    data = payload.model_dump(exclude_unset=True)

    target_status = data.get("status", item.status)
    if target_status == "waived" and not (data.get("waived_reason") or item.waived_reason):
        raise ValidationError(
            "Waiving a statutory obligation needs a reason on the record",
            field="waived_reason",
        )
    if target_status == "waived" and item.status != "waived":
        # Waiving says a statutory obligation will not be met and that this was a
        # decision rather than an oversight. Worth a second signature where a firm
        # has asked for one.
        await approvals.guard(
            db,
            action="compliance.waive",
            doctype=_DOCTYPE,
            document_id=item.id,
            entity_id=item.entity_id,
            user=user,
            summary=f"Waive {item.title} ({item.fy})",
            payload={"waived_reason": data.get("waived_reason") or item.waived_reason},
        )
    if target_status in ("filed", "completed"):
        # Completion without evidence is how a calendar becomes fiction.
        if not (data.get("filed_on") or item.filed_on or data.get("completed_on") or item.completed_on):
            data.setdefault("completed_on", date.today())

    before = serialize_document(item)
    previous_status = item.status
    for field, value in data.items():
        setattr(item, field, value)
    item.modified_by = user.id

    if item.status != previous_status:
        # Append-only trail: who moved it, when, and why (plan §19.10).
        from app.models.secretarial import SecretarialStatusHistory

        db.add(
            SecretarialStatusHistory(
                company_id=user.company_id,
                item_id=item.id,
                from_status=previous_status,
                to_status=item.status,
                reason=data.get("waived_reason") or data.get("notes"),
                changed_by=user.id,
            )
        )
    await db.flush()
    await log_audit(
        db,
        doctype=_DOCTYPE,
        document_id=item.id,
        action="UPDATE",
        user_id=user.id,
        company_id=user.company_id,
        data_before=before,
        data_after=serialize_document(item),
    )
    await db.commit()
    return item


async def summary(
    db: AsyncSession, company_id: uuid.UUID, *, entity_id: uuid.UUID | None = None
) -> dict[str, int]:
    stmt = select(SecretarialComplianceItem.status, func.count()).where(
        SecretarialComplianceItem.company_id == company_id
    )
    if entity_id:
        stmt = stmt.where(SecretarialComplianceItem.entity_id == entity_id)
    # Plan §8.1: the dashboard counts must not total entities the caller cannot open.
    stmt = await scope_entities(db, stmt, SecretarialComplianceItem.entity_id, company_id)
    rows = (await db.execute(stmt.group_by(SecretarialComplianceItem.status))).all()
    return {status: int(count) for status, count in rows}


# --- Reminder dispatch ------------------------------------------------------------


# An overdue row is chased this many times at most, so a row nobody will ever file does not
# email the same people every week for ever.
MAX_OVERDUE_CHASES = 12


async def due_reminders(
    db: AsyncSession, company_id: uuid.UUID, *, on: date | None = None, chase_days: int = 0
) -> list[tuple[SecretarialComplianceItem, int]]:
    """Items whose due date falls exactly on one of the configured lead offsets and
    which have not already had that reminder sent.

    With ``chase_days``, an overdue row is also returned every ``chase_days`` days after its due
    date, with a negative offset (-7 = seven days overdue). The offset is the idempotency key, so
    a second run on the same day still sends nothing."""
    today = on or date.today()
    settings = await db.scalar(
        select(SecretarialSettings).where(SecretarialSettings.company_id == company_id)
    )
    offsets = list(settings.reminder_offsets or DEFAULT_REMINDER_OFFSETS) if settings else list(
        DEFAULT_REMINDER_OFFSETS
    )

    target_dates = {today + timedelta(days=offset): offset for offset in offsets}
    if chase_days > 0:
        for n in range(1, MAX_OVERDUE_CHASES + 1):
            target_dates.setdefault(today - timedelta(days=n * chase_days), -n * chase_days)
    if not target_dates:
        return []

    rows = (
        (
            await db.execute(
                select(SecretarialComplianceItem).where(
                    SecretarialComplianceItem.company_id == company_id,
                    SecretarialComplianceItem.status.notin_(CLOSED_STATUSES),
                    SecretarialComplianceItem.due_on.in_(list(target_dates)),
                )
            )
        )
        .scalars()
        .all()
    )
    if not rows:
        return []

    already = {
        (r.item_id, r.offset_days)
        for r in (
            (
                await db.execute(
                    select(SecretarialComplianceReminder).where(
                        SecretarialComplianceReminder.item_id.in_([r.id for r in rows])
                    )
                )
            )
            .scalars()
            .all()
        )
    }
    return [
        (row, target_dates[row.due_on])
        for row in rows
        if (row.id, target_dates[row.due_on]) not in already
    ]


async def record_reminder(
    db: AsyncSession,
    item: SecretarialComplianceItem,
    offset_days: int,
    recipients: list[str],
    *,
    error: str | None = None,
    partial: str | None = None,
) -> None:
    """``error``: nothing was delivered. ``partial``: some recipients were reached, these were not."""
    db.add(
        SecretarialComplianceReminder(
            company_id=item.company_id,
            item_id=item.id,
            offset_days=offset_days,
            sent_at=datetime.now(UTC),
            sent_to=recipients,
            status="failed" if error else ("partial" if partial else "sent"),
            error_message=error or partial,
        )
    )
    await db.flush()


async def reminder_overview(
    db: AsyncSession, company_id: uuid.UUID, entity_id: uuid.UUID, *, on: date | None = None
) -> dict:
    """What the nightly reminder job will do for one company, and what it already did.

    Read-only. Shows the lead times in force, who is told, which open obligations will
    trigger a reminder and on what date, and the recent send history (including failures,
    such as a company with no email address on file).
    """
    from app.services.secretarial import reminders as reminders_service

    today = on or date.today()
    entity = await get_entity(db, entity_id, company_id)
    prefs = await reminders_service.preferences(db, company_id)
    chase = prefs.overdue_chase_days
    settings = await db.scalar(
        select(SecretarialSettings).where(SecretarialSettings.company_id == company_id)
    )
    custom = list(settings.reminder_offsets) if settings and settings.reminder_offsets else None
    offsets = sorted(custom or DEFAULT_REMINDER_OFFSETS, reverse=True)

    items = (
        (
            await db.execute(
                select(SecretarialComplianceItem)
                .where(
                    SecretarialComplianceItem.company_id == company_id,
                    SecretarialComplianceItem.entity_id == entity_id,
                    SecretarialComplianceItem.status.notin_(CLOSED_STATUSES),
                )
                .order_by(SecretarialComplianceItem.due_on)
            )
        )
        .scalars()
        .all()
    )
    item_ids = [i.id for i in items]
    sent_rows = (
        (
            await db.execute(
                select(SecretarialComplianceReminder)
                .where(SecretarialComplianceReminder.item_id.in_(item_ids))
            )
        )
        .scalars()
        .all()
        if item_ids
        else []
    )
    sent_offsets: dict[uuid.UUID, set[int]] = {}
    for r in sent_rows:
        sent_offsets.setdefault(r.item_id, set()).add(r.offset_days)

    upcoming = []
    nobody = 0
    for item in items:
        done = sent_offsets.get(item.id, set())
        pending = [o for o in offsets if o not in done and item.due_on - timedelta(days=o) >= today]
        # The job fires only on the exact day, so the next one is the nearest future date.
        next_on = min((item.due_on - timedelta(days=o) for o in pending), default=None)
        if next_on is None and chase > 0:
            # Past its due date: staff are chased every `chase` days, up to MAX_OVERDUE_CHASES times.
            chases = [
                item.due_on + timedelta(days=n * chase)
                for n in range(1, MAX_OVERDUE_CHASES + 1)
                if -n * chase not in done and item.due_on + timedelta(days=n * chase) >= today
            ]
            next_on = min(chases, default=None)
        overdue_next = next_on is not None and next_on > item.due_on
        people = await reminders_service.recipients_for(db, item, entity, prefs, overdue=overdue_next)
        if next_on is not None and not people:
            nobody += 1
        upcoming.append(
            {
                "item_id": item.id,
                "title": item.title,
                "form_code": item.form_code,
                "fy": item.fy,
                "due_on": item.due_on,
                "days_to_due": (item.due_on - today).days,
                "status": item.status,
                "next_reminder_on": next_on,
                "next_is_overdue_chase": overdue_next,
                "already_sent_days": sorted(done, reverse=True),
                "recipients": [p.as_dict() for p in people],
            }
        )

    history_rows = (
        await db.execute(
            select(SecretarialComplianceReminder, SecretarialComplianceItem)
            .join(
                SecretarialComplianceItem,
                SecretarialComplianceItem.id == SecretarialComplianceReminder.item_id,
            )
            .where(
                SecretarialComplianceReminder.company_id == company_id,
                SecretarialComplianceItem.entity_id == entity_id,
            )
            .order_by(SecretarialComplianceReminder.sent_at.desc())
            .limit(50)
        )
    ).all()
    history = [
        {
            "title": item.title,
            "due_on": item.due_on,
            "offset_days": rem.offset_days,
            "sent_at": rem.sent_at,
            "sent_to": rem.sent_to or [],
            "status": rem.status,
            "error_message": rem.error_message,
        }
        for rem, item in history_rows
    ]
    return {
        "offsets": offsets,
        "offsets_are_default": custom is None,
        "recipient": entity.email,
        "preferences": prefs.model_dump(),
        "rows_with_no_one_to_tell": nobody,
        "upcoming": upcoming,
        "history": history,
    }
