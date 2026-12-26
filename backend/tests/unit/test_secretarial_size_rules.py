"""Rules whose applicability turns on the size of the company; a missing figure is never an exemption.

Each test names the provision it pins, so a change in the law shows up as a failing test with the
notification beside it rather than as a calendar that is quietly wrong.
"""

from datetime import date
from types import SimpleNamespace

from app.services.secretarial.applicability import Verdict
from app.services.secretarial.common import compute_due_date
from app.services.secretarial.compliance import size_verdict, small_company_limits


def _co(**kw):
    base = dict(kind="company", entity_class="private", is_listed=False)
    base.update(kw)
    return SimpleNamespace(**base)


FY26_END = date(2026, 3, 31)  # FY 2025-26: the 1 December 2025 limits are in force on its last day
CR = 10_000_000  # one crore

SMALL = {"paid_up_capital": 1 * CR, "turnover": 20 * CR}
BIG = {"paid_up_capital": 1 * CR, "turnover": 150 * CR}


# --- s.2(85) small company: Companies (Specification of Definitions Details) Rules, r.2(1)(t) ------


def test_small_company_limits_are_dated_by_the_amendment_in_force():
    """G.S.R. 880(E) of 1 Dec 2025 raised the limits to Rs 10 cr paid-up / Rs 100 cr turnover;
    G.S.R. 700(E) of 15 Sep 2022 had set Rs 4 cr / Rs 40 cr; from 1 Apr 2021 they were Rs 2 cr / Rs 20 cr."""
    assert small_company_limits(date(2026, 3, 31))[:2] == (10 * CR, 100 * CR)
    assert small_company_limits(date(2025, 12, 1))[:2] == (10 * CR, 100 * CR)
    assert small_company_limits(date(2025, 11, 30))[:2] == (4 * CR, 40 * CR)
    assert small_company_limits(date(2022, 9, 15))[:2] == (4 * CR, 40 * CR)
    assert small_company_limits(date(2022, 3, 31))[:2] == (2 * CR, 20 * CR)
    assert small_company_limits(date(2021, 3, 31))[:2] == (5_000_000, 2 * CR)
    assert "880(E)" in small_company_limits(date(2026, 3, 31))[2]


def test_a_small_private_company_files_mgt7a_not_mgt7():
    assert size_verdict("MGT-7A", _co(), SMALL, period_end=FY26_END, prev_facts=SMALL)[0] == Verdict.APPLIES
    assert size_verdict("MGT-7", _co(), SMALL, period_end=FY26_END, prev_facts=SMALL)[0] == Verdict.NOT_APPLICABLE


def test_a_private_company_over_the_limit_files_mgt7():
    assert size_verdict("MGT-7", _co(), BIG, period_end=FY26_END, prev_facts=BIG)[0] == Verdict.APPLIES
    assert size_verdict("MGT-7A", _co(), BIG, period_end=FY26_END, prev_facts=BIG)[0] == Verdict.NOT_APPLICABLE


def test_the_2025_limits_are_inclusive():
    """G.S.R. 880(E): paid-up capital and turnover 'not exceeding' Rs 10 crore and Rs 100 crore."""
    edge = {"paid_up_capital": 10 * CR, "turnover": 100 * CR}
    assert size_verdict("MGT-7A", _co(), edge, period_end=FY26_END, prev_facts=edge)[0] == Verdict.APPLIES
    just_over = {"paid_up_capital": 10 * CR, "turnover": 100 * CR + 1}
    assert size_verdict("MGT-7A", _co(), just_over, period_end=FY26_END, prev_facts=just_over)[0] == Verdict.NOT_APPLICABLE


def test_a_year_is_judged_by_the_limits_in_force_on_its_last_day():
    """Rs 6 cr paid-up is small for FY 2025-26 (G.S.R. 880(E)) but was not for FY 2024-25 (G.S.R. 700(E));
    Rs 30 cr turnover was not small for FY 2021-22, which closed before the 2022 amendment."""
    six_crore = {"paid_up_capital": 6 * CR, "turnover": 30 * CR}
    assert size_verdict("MGT-7A", _co(), six_crore, period_end=FY26_END, prev_facts=six_crore)[0] == Verdict.APPLIES
    assert size_verdict("MGT-7A", _co(), six_crore, period_end=date(2025, 3, 31), prev_facts=six_crore)[0] == Verdict.NOT_APPLICABLE
    thirty_crore = {"paid_up_capital": 1 * CR, "turnover": 30 * CR}
    assert size_verdict("MGT-7", _co(), thirty_crore, period_end=date(2022, 3, 31), prev_facts=thirty_crore)[0] == Verdict.APPLIES
    assert size_verdict("MGT-7", _co(), thirty_crore, period_end=date(2023, 3, 31), prev_facts=thirty_crore)[0] == Verdict.NOT_APPLICABLE


def test_the_note_quotes_the_limits_and_the_notification_used():
    _, reasons = size_verdict("MGT-7A", _co(), SMALL, period_end=FY26_END, prev_facts=SMALL)
    assert "100,000,000" in reasons[0] and "880(E)" in reasons[0]


def test_missing_figures_flag_mgt7_for_a_decision_and_never_exempt():
    verdict, reasons = size_verdict("MGT-7", _co(), {}, period_end=FY26_END)
    assert verdict == Verdict.UNKNOWN
    assert "MGT-7A" in reasons[0] and "100,000,000" in reasons[0]
    assert size_verdict("MGT-7A", _co(), {}, period_end=FY26_END)[0] == Verdict.NOT_APPLICABLE


def test_a_holding_or_subsidiary_is_never_small_whatever_its_size():
    assert size_verdict("MGT-7", _co(), SMALL, True, period_end=FY26_END, prev_facts=SMALL)[0] == Verdict.APPLIES
    assert size_verdict("MGT-7A", _co(), SMALL, True, period_end=FY26_END, prev_facts=SMALL)[0] == Verdict.NOT_APPLICABLE


def test_other_classes_are_left_to_the_rules_own_predicate():
    assert size_verdict("MGT-7", _co(entity_class="public"), SMALL, period_end=FY26_END, prev_facts=SMALL) is None
    assert size_verdict("MGT-7A", _co(entity_class="opc"), SMALL, period_end=FY26_END, prev_facts=SMALL) is None


# --- s.173(5): one board meeting in each half of the calendar year is enough for a small company ------


def test_a_small_company_needs_two_board_meetings_not_four():
    """s.173(5): an OPC, a small company and a dormant company comply with one meeting in each half of
    the calendar year, at least ninety days apart. Small-company status uses the dated limits above."""
    assert size_verdict("BOARD-MEETINGS-2", _co(), SMALL, period_end=FY26_END, prev_facts=SMALL)[0] == Verdict.APPLIES
    assert size_verdict("BOARD-MEETINGS-4", _co(), SMALL, period_end=FY26_END, prev_facts=SMALL)[0] == Verdict.NOT_APPLICABLE
    assert size_verdict("BOARD-MEETINGS-4", _co(), BIG, period_end=FY26_END, prev_facts=BIG)[0] == Verdict.APPLIES
    assert size_verdict("BOARD-MEETINGS-2", _co(), BIG, period_end=FY26_END, prev_facts=BIG)[0] == Verdict.NOT_APPLICABLE


def test_board_meetings_with_no_figures_keep_four_and_say_why():
    verdict, reasons = size_verdict("BOARD-MEETINGS-4", _co(), {}, period_end=FY26_END)
    assert verdict == Verdict.UNKNOWN and "173(5)" in reasons[0]
    assert size_verdict("BOARD-MEETINGS-2", _co(), {}, period_end=FY26_END)[0] == Verdict.NOT_APPLICABLE
    # A public company is never small; an OPC is decided by the rule's own predicate.
    assert size_verdict("BOARD-MEETINGS-4", _co(entity_class="public"), SMALL, period_end=FY26_END, prev_facts=SMALL) is None
    assert size_verdict("BOARD-MEETINGS-2", _co(entity_class="opc"), SMALL, period_end=FY26_END, prev_facts=SMALL) is None


# --- s.204 read with Rule 9 of the Managerial Personnel Rules: secretarial audit (MR-3) -----------------


def test_mr3_reaches_every_listed_company():
    assert size_verdict("MR-3", _co(entity_class="public", is_listed=True), {}, period_end=FY26_END)[0] == Verdict.APPLIES


def test_mr3_reaches_a_large_unlisted_public_company():
    """r.9(1)(a) and (b): every public company with paid-up capital of Rs 50 cr or more, or turnover of
    Rs 250 cr or more."""
    public = _co(entity_class="public")
    small_debt = {"borrowings": 1 * CR}
    assert size_verdict("MR-3", public, {"paid_up_capital": 50 * CR, "turnover": 1 * CR, **small_debt}, period_end=FY26_END)[0] == Verdict.APPLIES
    assert size_verdict("MR-3", public, {"paid_up_capital": 1 * CR, "turnover": 250 * CR, **small_debt}, period_end=FY26_END)[0] == Verdict.APPLIES
    assert size_verdict("MR-3", public, {"paid_up_capital": 1 * CR, "turnover": 249 * CR, **small_debt}, period_end=FY26_END)[0] == Verdict.NOT_APPLICABLE


def test_mr3_reaches_any_company_with_large_bank_borrowings_and_does_not_guess_the_lender():
    """r.9(1)(c): every company with outstanding loans or borrowings from banks or public financial
    institutions of Rs 100 cr or more. The recorded figure is total borrowings, so at or above the
    threshold the CS is asked how much of it is from banks; below it, the test cannot be met."""
    verdict, reasons = size_verdict("MR-3", _co(), {"borrowings": 120 * CR}, period_end=FY26_END)
    assert verdict == Verdict.UNKNOWN and "public financial institutions" in reasons[0]
    assert size_verdict("MR-3", _co(), {"borrowings": 99 * CR}, period_end=FY26_END)[0] == Verdict.NOT_APPLICABLE


def test_mr3_with_no_figures_is_cannot_tell_never_exempt():
    verdict, reasons = size_verdict("MR-3", _co(), {}, period_end=FY26_END)
    assert verdict == Verdict.UNKNOWN and "borrowings" in reasons[0]
    verdict, reasons = size_verdict("MR-3", _co(entity_class="public"), {"borrowings": 1 * CR}, period_end=FY26_END)
    assert verdict == Verdict.UNKNOWN and "paid-up" in reasons[0]


# --- XBRL: Companies (Filing of Documents and Forms in XBRL) Rules, 2015, r.3 --------------------------


def test_xbrl_follows_listing_then_size_and_never_guesses():
    assert size_verdict("AOC-4-XBRL", _co(is_listed=True), {})[0] == Verdict.APPLIES
    assert size_verdict("AOC-4-XBRL", _co(), {})[0] == Verdict.UNKNOWN
    assert size_verdict("AOC-4-XBRL", _co(), {"paid_up_capital": 6 * CR})[0] == Verdict.APPLIES
    assert size_verdict("AOC-4-XBRL", _co(), {"turnover": 100 * CR})[0] == Verdict.APPLIES
    assert size_verdict("AOC-4-XBRL", _co(), SMALL)[0] == Verdict.NOT_APPLICABLE
    # one figure low, the other absent: it may still be above its own threshold
    assert size_verdict("AOC-4-XBRL", _co(), {"turnover": 1_000})[0] == Verdict.UNKNOWN


def test_xbrl_reaches_an_indian_subsidiary_of_a_listed_company():
    """r.3(1)(i): companies listed in India and their Indian subsidiaries. A holding company's CIN that
    starts with L is a listed company."""
    verdict, reasons = size_verdict("AOC-4-XBRL", _co(), SMALL, listed_holding=True)
    assert verdict == Verdict.APPLIES and "listed" in reasons[0]


def test_xbrl_reaches_a_company_on_ind_as_by_net_worth():
    """r.3(1)(iv): companies required to prepare Ind AS financial statements; Ind AS is mandatory from a
    net worth of Rs 250 crore (Companies (Indian Accounting Standards) Rules, 2015, r.4)."""
    verdict, reasons = size_verdict("AOC-4-XBRL", _co(), {**SMALL, "net_worth": 250 * CR})
    assert verdict == Verdict.APPLIES and "Ind AS" in reasons[0]


def test_agm_linked_dates_count_from_the_day_it_was_held():
    formula = {"anchor": "agm_due", "offset_days": 30}
    args = dict(period_start=date(2025, 4, 1), period_end=date(2026, 3, 31))
    assert compute_due_date(formula, **args) == date(2026, 10, 30)
    assert compute_due_date(formula, agm_held_on=date(2026, 8, 10), **args) == date(2026, 9, 9)


def test_mgt8_certification_at_10_crore_paid_up_or_50_crore_turnover():
    """Companies (Management and Administration) Rules, 2014, r.11(2): the annual return of a listed
    company, or of a company with paid-up capital of Rs 10 cr or more or turnover of Rs 50 cr or more,
    is certified by a Company Secretary in practice in Form MGT-8."""
    private = _co(entity_class="private")
    assert size_verdict("MGT-8", _co(entity_class="public", is_listed=True), {}, period_end=FY26_END)[0] == Verdict.APPLIES
    assert size_verdict("MGT-8", private, {"paid_up_capital": 10 * CR, "turnover": 1 * CR}, period_end=FY26_END)[0] == Verdict.APPLIES
    assert size_verdict("MGT-8", private, {"paid_up_capital": 1 * CR, "turnover": 50 * CR}, period_end=FY26_END)[0] == Verdict.APPLIES
    below = size_verdict("MGT-8", private, {"paid_up_capital": 9 * CR, "turnover": 49 * CR}, period_end=FY26_END)
    assert below[0] == Verdict.NOT_APPLICABLE and "r.11(2)" in below[1][0]
    unknown = size_verdict("MGT-8", private, {"paid_up_capital": 9 * CR}, period_end=FY26_END)
    assert unknown[0] == Verdict.UNKNOWN and "turnover not entered" in unknown[1][0]
