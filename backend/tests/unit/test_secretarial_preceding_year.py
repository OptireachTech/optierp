"""Tests the Act puts on the *immediately preceding* financial year (plan item 0.4).

Three provisions read the year before the one being judged:

* s.2(85)(ii): a small company's turnover "as per profit and loss account for the immediately preceding
  financial year" (its paid-up capital is the year's own closing figure);
* s.135(1): CSR applies to a company that had the net worth, turnover or net profit "during the immediately
  preceding financial year";
* r.13 of the Companies (Accounts) Rules, 2014: an internal auditor is needed on the preceding year's
  paid-up capital, turnover, borrowings or deposits.

A company in its first financial year has no preceding year. That is not the same as a preceding year
whose figures were never entered: the first is decided, the second is "cannot tell".
"""

import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace

from app.services.secretarial.applicability import Verdict, build_context, evaluate
from app.services.secretarial.compliance import size_verdict

CR = 10_000_000
FY26_END = date(2026, 3, 31)  # FY 2025-26, judged on the limits of G.S.R. 880(E) (Rs 10 cr / Rs 100 cr)
SEED = Path(__file__).resolve().parents[2] / "data" / "seeds" / "secretarial_compliance_rules.json"


def _co(**kw):
    base = dict(kind="company", entity_class="private", is_listed=False, status="active", linked_company_id=None)
    base.update(kw)
    return SimpleNamespace(**base, entity_name="Test Co")


# --- s.2(85)(ii): the small company's turnover is the preceding year's --------------------------------


def test_small_company_status_reads_the_preceding_years_turnover():
    """Rs 30 cr turnover this year but Rs 150 cr in the preceding year: not small for this year, because
    s.2(85)(ii) tests the turnover for the immediately preceding financial year."""
    this_year = {"paid_up_capital": 1 * CR, "turnover": 30 * CR}
    last_year = {"turnover": 150 * CR}
    assert size_verdict("MGT-7", _co(), this_year, period_end=FY26_END, prev_facts=last_year)[0] == Verdict.APPLIES
    verdict, reasons = size_verdict("MGT-7A", _co(), this_year, period_end=FY26_END, prev_facts=last_year)
    assert verdict == Verdict.NOT_APPLICABLE and "preceding financial year" in reasons[0]


def test_a_large_year_after_a_small_one_is_still_small():
    """The reverse: Rs 150 cr this year, Rs 30 cr the year before. Small for this year."""
    this_year = {"paid_up_capital": 1 * CR, "turnover": 150 * CR}
    assert size_verdict("MGT-7A", _co(), this_year, period_end=FY26_END, prev_facts={"turnover": 30 * CR})[0] == Verdict.APPLIES


def test_the_paid_up_capital_is_the_years_own():
    """Paid-up capital is read at the year end being judged, not from the preceding year."""
    verdict, _ = size_verdict(
        "MGT-7A", _co(), {"paid_up_capital": 11 * CR}, period_end=FY26_END,
        prev_facts={"paid_up_capital": 1 * CR, "turnover": 1 * CR},
    )
    assert verdict == Verdict.NOT_APPLICABLE


def test_a_missing_preceding_year_is_cannot_tell_even_with_this_years_turnover():
    verdict, reasons = size_verdict(
        "MGT-7", _co(), {"paid_up_capital": 1 * CR, "turnover": 5 * CR}, period_end=FY26_END, prev_facts={}
    )
    assert verdict == Verdict.UNKNOWN
    assert "preceding financial year is not entered" in reasons[0] and "MGT-7A" in reasons[0]
    # Board meetings: four are shown until the figure is there.
    assert size_verdict(
        "BOARD-MEETINGS-4", _co(), {"paid_up_capital": 1 * CR}, period_end=FY26_END, prev_facts=None
    )[0] == Verdict.UNKNOWN


def test_one_figure_over_its_limit_settles_it_without_the_other():
    """s.2(85): small only if paid-up capital *and* turnover are within their limits. Rs 12 cr paid-up is
    over the Rs 10 cr limit, so the missing turnover does not matter; nor does a missing paid-up figure
    when the preceding year's turnover is over Rs 100 cr."""
    verdict, reasons = size_verdict("MGT-7", _co(), {"paid_up_capital": 12 * CR}, period_end=FY26_END, prev_facts={})
    assert verdict == Verdict.APPLIES and "whatever its turnover" in reasons[0]
    verdict, reasons = size_verdict("MGT-7", _co(), {}, period_end=FY26_END, prev_facts={"turnover": 101 * CR})
    assert verdict == Verdict.APPLIES and "whatever its paid-up capital" in reasons[0]


def test_a_first_year_has_no_preceding_turnover_to_test():
    """A company in its first financial year: only the paid-up capital is tested (the module's reading of
    s.2(85)(ii), stated in the note for the CS to confirm)."""
    verdict, reasons = size_verdict(
        "MGT-7A", _co(), {"paid_up_capital": 1 * CR}, period_end=FY26_END, first_year=True
    )
    assert verdict == Verdict.APPLIES and "first financial year" in reasons[0] and "confirm" in reasons[0]
    assert size_verdict(
        "MGT-7A", _co(), {"paid_up_capital": 11 * CR}, period_end=FY26_END, first_year=True
    )[0] == Verdict.NOT_APPLICABLE


# --- s.138 read with r.13 of the Companies (Accounts) Rules, 2014: internal audit ----------------------


def _ia(prev, first_year=False, **kw):
    return size_verdict("INTERNAL-AUDIT", _co(**kw), {}, period_end=FY26_END, prev_facts=prev, first_year=first_year)


def test_internal_audit_reaches_every_listed_company():
    assert _ia({}, entity_class="public", is_listed=True)[0] == Verdict.APPLIES


def test_internal_audit_for_a_private_company_on_the_preceding_years_turnover():
    """r.13(1)(c)(i): turnover of Rs 200 crore or more during the preceding financial year."""
    assert _ia({"turnover": 200 * CR, "borrowings": 0})[0] == Verdict.APPLIES
    verdict, reasons = _ia({"turnover": 199 * CR, "borrowings": 5 * CR})
    assert verdict == Verdict.NOT_APPLICABLE and "any point" in reasons[0]


def test_internal_audit_does_not_guess_the_lender():
    """r.13(1)(c)(ii): borrowings from banks or public financial institutions above Rs 100 crore. The
    recorded figure is total borrowings, so the CS is asked."""
    verdict, reasons = _ia({"turnover": 10 * CR, "borrowings": 120 * CR})
    assert verdict == Verdict.UNKNOWN and "public financial institutions" in reasons[0]


def test_internal_audit_for_an_unlisted_public_company():
    """r.13(1)(b): paid-up capital of Rs 50 crore or deposits of Rs 25 crore count only for a public company."""
    prev = {"paid_up_capital": 50 * CR, "turnover": 1 * CR, "borrowings": 0, "deposits": 0}
    assert _ia(prev, entity_class="public")[0] == Verdict.APPLIES
    assert _ia(prev, entity_class="private")[0] == Verdict.NOT_APPLICABLE
    deposits = {"paid_up_capital": 1 * CR, "turnover": 1 * CR, "borrowings": 0, "deposits": 25 * CR}
    assert _ia(deposits, entity_class="public")[0] == Verdict.APPLIES
    assert _ia(prev, entity_class="section8")[0] == Verdict.UNKNOWN


def test_internal_audit_with_missing_figures_is_cannot_tell():
    verdict, reasons = _ia({})
    assert verdict == Verdict.UNKNOWN and "turnover" in reasons[0] and "preceding financial year" in reasons[0]


def test_internal_audit_does_not_reach_a_first_year():
    verdict, reasons = _ia({}, first_year=True)
    assert verdict == Verdict.NOT_APPLICABLE and "first financial year" in reasons[0]


# --- s.135(1): CSR, as seeded in CSR-2 version 2 ---------------------------------------------------------


def _csr_rule() -> dict:
    rows = [r for r in json.loads(SEED.read_text(encoding="utf-8")) if r["code"] == "CSR-2"]
    assert len(rows) == 1 and rows[0]["version"] == 2
    return rows[0]


def test_csr_is_judged_on_the_preceding_years_figures():
    """s.135(1): net worth Rs 500 cr, turnover Rs 1,000 cr or net profit Rs 5 cr *during the immediately
    preceding financial year*. A profit this year does not bring CSR in; last year's does."""
    predicate = _csr_rule()["applicability"]
    this_year_only = build_context(_co(), {"net_profit": 6 * CR}, {"net_profit": 1 * CR, "net_worth": 1 * CR, "turnover": 1 * CR})
    assert evaluate(predicate, this_year_only)[0] == Verdict.NOT_APPLICABLE
    last_year = build_context(_co(), {"net_profit": 1 * CR}, {"net_profit": 6 * CR})
    verdict, reasons = evaluate(predicate, last_year)
    assert verdict == Verdict.APPLIES
    assert any("preceding year's net profit" in r for r in reasons)


def test_csr_with_no_preceding_figures_is_cannot_tell():
    predicate = _csr_rule()["applicability"]
    assert evaluate(predicate, build_context(_co(), {"net_profit": 6 * CR}, {}))[0] == Verdict.UNKNOWN


def test_csr_does_not_reach_a_company_in_its_first_year():
    predicate = _csr_rule()["applicability"]
    context = build_context(_co(), {"net_profit": 60 * CR}, {}, first_year=True)
    assert evaluate(predicate, context)[0] == Verdict.NOT_APPLICABLE


def test_the_seeded_amendments_carry_their_date_of_law():
    rows = {r["code"]: r for r in json.loads(SEED.read_text(encoding="utf-8"))}
    assert rows["CSR-2"]["law_as_at"] == "2026-12-25"
    assert rows["INTERNAL-AUDIT"]["law_as_at"] == "2026-12-25"
    assert "r.13" in rows["INTERNAL-AUDIT"]["source_ref"]
