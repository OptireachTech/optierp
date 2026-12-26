"""An estimate of the MCA fee for a form, and of the additional fee once it is late.

Companies (Registration Offices and Fees) Rules, 2014 (G.S.R. 268(E)), Annexure, read against the
Gazette text on 25 December 2026:

* **Normal fee** (Table A, item 5 for a company with share capital, item 13 without): by nominal
  (authorised) share capital - up to Rs 1 lakh Rs 200; Rs 1 lakh to under Rs 5 lakh Rs 300; Rs 5 lakh
  to under Rs 25 lakh Rs 400; Rs 25 lakh to under Rs 1 crore Rs 500; Rs 1 crore or more Rs 600. A
  company without share capital Rs 200. Item 5 also says no fee is payable "in case of companies to
  be incorporated with effect from 26.01.2018" with nominal capital up to Rs 10 lakh; the module
  reads that as the incorporation filings only, and charges the slab for later filings.
* **Additional fee** (Table B, substituted by G.S.R. 12(E) of 11 January 2022, from 1 July 2022):
  a multiple of the normal fee - up to 30 days 2x, 30-60 days 4x, 60-90 days 6x, 90-180 days 10x,
  beyond 12x; for sections 139 and 157 (ADT-1, DIR-3C) 1x for the first 15 days. Table B does not
  cover an increase in nominal capital (SH-7: Table C, 2.5% or 3% a month on the SH-7 fee), the
  annual forms under sections 92 and 137 (Table D) or the charge forms (Table E).
* **Higher additional fee** (same notification, Note 1): 3x/6x/9x/15x/18x on the same bands, only
  for INC-22 and PAS-3, when the company files one of them late "on two or more occasions, within a
  period of three hundred and sixty five days" of the last late one - so the second late filing
  within the year pays it. Late filings before 1 July 2022 do not count (Note 3).
* **AOC-4 and MGT-7 / MGT-7A** (Table D, inserted by G.S.R. 435(E) of 7 May 2018): Rs 100 a day of
  delay under section 92(4) or 137(1), in place of the multiples.
* **DIR-3 KYC Web** (item VII, substituted by G.S.R. 300(E) of 21 April 2026): nil within the rule
  12A(1) timeline; Rs 5,000 after it or to reactivate a DIN; Rs 500 for every filing made for a
  change of mobile, email or address under rule 12A(2).
* **Relaxations by circular** (``RELAXATIONS``): MCA waives the additional fee for a form and year
  until a date. A filing after that date pays the full additional fee from the original due date.

Not estimated here: SH-7 (its normal fee is the registration-fee difference on the increase) and
the charge forms; the module says so rather than apply the wrong table.

Nothing here is a demand: the portal computes the fee when the form is uploaded. The estimate is for
planning, and the payment challan is the record.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

# (upper bound of nominal capital, exclusive; fee). Table A, item 5.
NORMAL_FEE_SLABS: tuple[tuple[int | None, int], ...] = (
    (100_000, 200),
    (500_000, 300),
    (2_500_000, 400),
    (10_000_000, 500),
    (None, 600),
)
NO_SHARE_CAPITAL_FEE = 200  # Table A, item 13
NORMAL_FEE_VERIFIED = True
NORMAL_FEE_BASIS = "Annexure, Table A, items 5 and 13"

# (days late up to and including, normal multiple, higher multiple). Table B as substituted in 2022.
ADDITIONAL_FEE_BANDS: tuple[tuple[int | None, int, int], ...] = (
    (30, 2, 3),
    (60, 4, 6),
    (90, 6, 9),
    (180, 10, 15),
    (None, 12, 18),
)
FIFTEEN_DAY_FORMS = {"ADT-1", "DIR-3C"}  # sections 139 and 157
PER_DAY_FORMS = {
    "AOC-4", "AOC-4 XBRL", "AOC-4 CFS", "AOC-4 NBFC (Ind AS)", "AOC-4 CFS NBFC (Ind AS)", "MGT-7", "MGT-7A",
}
PER_DAY_FEE = 100
# The only forms that carry the higher additional fee (G.S.R. 12(E), Note 1).
HIGHER_FEE_FORMS = {"PAS-3", "INC-22"}
HIGHER_FEE_FROM = date(2022, 7, 1)  # earlier late filings are not reckoned (Note 3)
HIGHER_FEE_WINDOW_DAYS = 365
# Forms outside Table B, with fee rules this module does not apply.
NOT_ESTIMATED = {
    "SH-7": "an increase in authorised capital takes the registration-fee difference on the increase, "
            "and a late SH-7 pays 2.5% a month on that fee for six months, then 3% (Annexure, Table C)",
    "CHG-1": "a charge form's late fee is under Table E of the Annexure, read with section 77",
    "CHG-4": "a charge form's late fee is under Table E of the Annexure, read with section 77",
    "CHG-9": "a charge form's late fee is under Table E of the Annexure, read with section 77",
}
KYC_FORMS = {"DIR-3 KYC", "DIR-3 KYC Web"}
KYC_LATE_FEE = 5000
KYC_CHANGE_FEE = 500
KYC_BASIS = "Annexure, item VII, as substituted by G.S.R. 300(E) of 21 April 2026"
VERSION_NOTE = "Companies (Registration Offices and Fees) Rules, 2014, Annexure, as amended to G.S.R. 300(E) of 2026"

_AOC4_FAMILY = ("AOC-4", "AOC-4 CFS", "AOC-4 XBRL", "AOC-4 NBFC (Ind AS)", "AOC-4 CFS NBFC (Ind AS)")
# (forms, financial year, last day a filing is free of additional fee, citation). Each checked against
# the circular's text; add new ones here as MCA issues them.
RELAXATIONS: tuple[tuple[frozenset[str], str, date, str], ...] = (
    (frozenset({*_AOC4_FAMILY, "MGT-7", "MGT-7A"}), "2024-25", date(2026, 1, 31),
     "MCA General Circular No. 08/2025 of 30 December 2025 (with No. 06/2025 of 17 October 2025)"),
    (frozenset({"DIR-3 KYC", "DIR-3 KYC Web"}), "2024-25", date(2025, 10, 15),
     "MCA General Circular No. 04/2025 of 29 September 2025"),
    (frozenset({"DPT-3"}), "2025-26", date(2026, 7, 31), "MCA General Circular of 19 June 2026"),
    (frozenset(_AOC4_FAMILY), "2025-26", date(2026, 12, 31), "MCA General Circular No. 05/2026 of 24 October 2026"),
    (frozenset({"MGT-7", "MGT-7A"}), "2025-26", date(2027, 1, 31), "MCA General Circular No. 05/2026 of 24 October 2026"),
    (frozenset({"CRA-4"}), "2025-26", date(2026, 12, 31), "MCA General Circular No. 06/2026 of 27 October 2026"),
)


def normal_fee(nominal_capital: Decimal | float | None, *, has_share_capital: bool = True) -> int | None:
    if not has_share_capital:
        return NO_SHARE_CAPITAL_FEE
    if nominal_capital is None:
        return None
    for upper, fee in NORMAL_FEE_SLABS:
        if upper is None or nominal_capital < upper:
            return fee
    return NORMAL_FEE_SLABS[-1][1]


def relaxation(form: str, fy: str | None) -> tuple[date, str] | None:
    """The circular that waives the additional fee for ``form`` for ``fy``, if any: (until, citation)."""
    if not fy:
        return None
    for forms, year, until, citation in RELAXATIONS:
        if form in forms and year == fy:
            return until, citation
    return None


def higher_fee_applies(form: str, prior_late_filings: int) -> bool:
    """``prior_late_filings``: late filings of the same form in the 365 days before, from 1 July 2022."""
    return form in HIGHER_FEE_FORMS and prior_late_filings >= 1


def _multiple(form: str, days_late: int, higher: bool) -> int:
    if form in FIFTEEN_DAY_FORMS and days_late <= 15 and not higher:
        return 1
    for upper, normal, high in ADDITIONAL_FEE_BANDS:
        if upper is None or days_late <= upper:
            return high if higher else normal
    return ADDITIONAL_FEE_BANDS[-1][2 if higher else 1]


def _waived(form: str, fy: str | None, when: date, days_late: int, notes: list[str]) -> bool:
    relaxed = relaxation(form, fy)
    if not relaxed or not days_late:
        return False
    until, citation = relaxed
    if when <= until:
        notes.append(f"No additional fee if filed by {until.day} {until:%B %Y}: {citation}.")
        return True
    notes.append(
        f"{citation} waived the additional fee only up to {until.day} {until:%B %Y}; after that it runs "
        "from the original due date."
    )
    return False


def estimate(
    form: str,
    *,
    due_on: date | None,
    filed_on: date | None = None,
    on: date | None = None,
    fy: str | None = None,
    nominal_capital: Decimal | float | None = None,
    has_share_capital: bool = True,
    prior_defaults: int = 0,
) -> dict[str, Any]:
    """The fee for ``form`` for ``fy`` filed on ``filed_on`` (or today), due ``due_on``.

    ``prior_defaults``: for PAS-3 and INC-22, late filings of the same form in the 365 days before
    (from 1 July 2022); ignored for every other form. Returns the parts, the total where it can be
    worked out, and notes saying where each figure comes from."""
    when = filed_on or on or date.today()
    days_late = max((when - due_on).days, 0) if due_on else 0
    notes: list[str] = []

    if form in KYC_FORMS:
        late = days_late > 0 and not _waived(form, fy, when, days_late, notes)
        notes.append(
            f"Nil within the due date; Rs {KYC_LATE_FEE:,} after it or to reactivate a DIN; Rs {KYC_CHANGE_FEE} "
            "for each filing made for a change of mobile, email or address within thirty days (rule 12A(2))."
        )
        return {
            "form": form, "days_late": days_late, "normal_fee": 0, "normal_fee_verified": True,
            "additional_fee": KYC_LATE_FEE if late else 0, "additional_fee_verified": True,
            "higher_fee": False, "total": KYC_LATE_FEE if late else 0, "per_person": True,
            "notes": notes, "basis": KYC_BASIS,
        }

    base = normal_fee(nominal_capital, has_share_capital=has_share_capital)
    if form in NOT_ESTIMATED:
        notes.append(f"Not estimated: {NOT_ESTIMATED[form]}.")
        return {
            "form": form, "days_late": days_late, "normal_fee": None, "normal_fee_verified": False,
            "additional_fee": None, "additional_fee_verified": False, "higher_fee": False, "total": None,
            "per_person": False, "notes": notes, "basis": VERSION_NOTE,
        }
    if base is None:
        notes.append("Authorised (nominal) share capital is not recorded, so the normal fee cannot be worked out.")
    else:
        notes.append(f"Normal fee by the nominal capital ({NORMAL_FEE_BASIS}).")

    higher = bool(days_late) and higher_fee_applies(form, prior_defaults)
    waived = _waived(form, fy, when, days_late, notes)

    if not days_late or waived:
        additional = 0
    elif form in PER_DAY_FORMS:
        additional = PER_DAY_FEE * days_late
        notes.append(f"Rs {PER_DAY_FEE} for each of {days_late} days of delay (Table D).")
    elif base is None:
        additional = None
    else:
        mult = _multiple(form, days_late, higher)
        additional = base * mult
        if higher:
            notes.append(
                f"{days_late} days late: {mult} times the normal fee, the higher additional fee, as another "
                f"{form} was filed late in the {HIGHER_FEE_WINDOW_DAYS} days before."
            )
        else:
            notes.append(f"{days_late} days late: {mult} times the normal fee.")

    total = None if base is None or additional is None else base + additional
    return {
        "form": form, "days_late": days_late, "normal_fee": base, "normal_fee_verified": NORMAL_FEE_VERIFIED,
        "additional_fee": additional, "additional_fee_verified": True, "higher_fee": higher and not waived,
        "total": total, "per_person": False, "notes": notes, "basis": VERSION_NOTE,
    }
