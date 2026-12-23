"""MGT-7 / MGT-7A and AOC-4 XBRL turn on the size of the company; a missing figure is never an exemption."""

from types import SimpleNamespace

from app.services.secretarial.applicability import Verdict
from app.services.secretarial.common import compute_due_date
from app.services.secretarial.compliance import size_verdict
from datetime import date


def _co(**kw):
    base = dict(kind="company", entity_class="private", is_listed=False)
    base.update(kw)
    return SimpleNamespace(**base)


SMALL = {"paid_up_capital": 1_000_000, "turnover": 20_000_000}
BIG = {"paid_up_capital": 1_000_000, "turnover": 900_000_000}


def test_a_small_private_company_files_mgt7a_not_mgt7():
    assert size_verdict("MGT-7A", _co(), SMALL)[0] == Verdict.APPLIES
    assert size_verdict("MGT-7", _co(), SMALL)[0] == Verdict.NOT_APPLICABLE


def test_a_private_company_over_the_limit_files_mgt7():
    assert size_verdict("MGT-7", _co(), BIG)[0] == Verdict.APPLIES
    assert size_verdict("MGT-7A", _co(), BIG)[0] == Verdict.NOT_APPLICABLE


def test_the_limits_are_inclusive():
    edge = {"paid_up_capital": 40_000_000, "turnover": 400_000_000}
    assert size_verdict("MGT-7A", _co(), edge)[0] == Verdict.APPLIES


def test_missing_figures_flag_mgt7_for_a_decision_and_never_exempt():
    verdict, reasons = size_verdict("MGT-7", _co(), {})
    assert verdict == Verdict.UNKNOWN
    assert "MGT-7A" in reasons[0]
    assert size_verdict("MGT-7A", _co(), {})[0] == Verdict.NOT_APPLICABLE


def test_other_classes_are_left_to_the_rules_own_predicate():
    assert size_verdict("MGT-7", _co(entity_class="public"), SMALL) is None
    assert size_verdict("MGT-7A", _co(entity_class="opc"), SMALL) is None


def test_xbrl_follows_listing_then_size_and_never_guesses():
    assert size_verdict("AOC-4-XBRL", _co(is_listed=True), {})[0] == Verdict.APPLIES
    assert size_verdict("AOC-4-XBRL", _co(), {})[0] == Verdict.UNKNOWN
    assert size_verdict("AOC-4-XBRL", _co(), {"paid_up_capital": 60_000_000})[0] == Verdict.APPLIES
    assert size_verdict("AOC-4-XBRL", _co(), {"turnover": 1_000_000_000})[0] == Verdict.APPLIES
    assert size_verdict("AOC-4-XBRL", _co(), SMALL)[0] == Verdict.NOT_APPLICABLE
    # one figure low, the other absent: it may still be above its own threshold
    assert size_verdict("AOC-4-XBRL", _co(), {"turnover": 1_000})[0] == Verdict.UNKNOWN


def test_agm_linked_dates_count_from_the_day_it_was_held():
    formula = {"anchor": "agm_due", "offset_days": 30}
    args = dict(period_start=date(2025, 4, 1), period_end=date(2026, 3, 31))
    assert compute_due_date(formula, **args) == date(2026, 10, 30)
    assert compute_due_date(formula, agm_held_on=date(2026, 8, 10), **args) == date(2026, 9, 9)
