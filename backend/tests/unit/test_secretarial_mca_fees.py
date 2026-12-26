"""MCA fee estimates against the Companies (Registration Offices and Fees) Rules, 2014, Annexure.

Each test names the part of the Annexure or the notification it pins: Table A items 5 and 13 (normal
fee), Table B as substituted by G.S.R. 12(E) of 11 January 2022 (additional and higher additional
fee), Table D (G.S.R. 435(E), 2018: Rs 100 a day), item VII as substituted by G.S.R. 300(E) of 21 April
2026 (DIR-3 KYC Web) and the MCA circulars that waive the additional fee for a year.
"""

from datetime import date, timedelta

from app.services.secretarial.mca_fees import estimate, higher_fee_applies, normal_fee, relaxation

DUE = date(2026, 6, 30)


def _late(days):
    return DUE + timedelta(days=days)


def test_the_normal_fee_follows_table_a_item_5_and_item_13():
    """Up to Rs 1 lakh Rs 200; to Rs 5 lakh 300; to Rs 25 lakh 400; to Rs 1 crore 500; above 600.
    No share capital: Rs 200 (item 13)."""
    assert normal_fee(99_999) == 200 and normal_fee(100_000) == 300 and normal_fee(499_999) == 300
    assert normal_fee(500_000) == 400 and normal_fee(2_500_000) == 500 and normal_fee(10_000_000) == 600
    assert normal_fee(None) is None and normal_fee(None, has_share_capital=False) == 200
    on_time = estimate("DPT-3", due_on=DUE, filed_on=DUE, nominal_capital=1_500_000)
    assert (on_time["normal_fee"], on_time["additional_fee"], on_time["total"]) == (400, 0, 400)
    assert on_time["normal_fee_verified"] is True and "Table A" in " ".join(on_time["notes"])


def test_the_2022_multiples_by_days_late():
    """G.S.R. 12(E), Table B: up to 30 days 2x, 30-60 4x, 60-90 6x, 90-180 10x, beyond 12x."""
    for days, mult in ((1, 2), (30, 2), (31, 4), (60, 4), (61, 6), (90, 6), (91, 10), (180, 10), (181, 12), (400, 12)):
        fee = estimate("DPT-3", due_on=DUE, filed_on=_late(days), nominal_capital=2_000_000)
        assert fee["additional_fee"] == 400 * mult, days


def test_adt1_is_one_times_for_the_first_fifteen_days():
    """Table B row 1: sections 139 and 157, one time the normal fee up to 15 days."""
    assert estimate("ADT-1", due_on=DUE, filed_on=_late(15), nominal_capital=2_000_000)["additional_fee"] == 400
    assert estimate("ADT-1", due_on=DUE, filed_on=_late(16), nominal_capital=2_000_000)["additional_fee"] == 800


def test_the_higher_fee_is_only_for_pas3_and_inc22_and_bites_on_the_second_late_filing():
    """G.S.R. 12(E), Note 1: higher additional fee if INC-22 or PAS-3 is filed late "on two or more
    occasions, within a period of three hundred and sixty five days" - so the second late one pays it."""
    second = estimate("PAS-3", due_on=DUE, filed_on=_late(45), nominal_capital=2_000_000, prior_defaults=1)
    assert second["higher_fee"] is True and second["additional_fee"] == 400 * 6
    first = estimate("PAS-3", due_on=DUE, filed_on=_late(45), nominal_capital=2_000_000, prior_defaults=0)
    assert first["higher_fee"] is False and first["additional_fee"] == 400 * 4
    assert estimate("INC-22", due_on=DUE, filed_on=_late(10), nominal_capital=2_000_000, prior_defaults=1)["additional_fee"] == 400 * 3
    # No other form carries it, however many times the company has been late.
    for form in ("DIR-12", "DPT-3", "ADT-1", "MGT-14"):
        fee = estimate(form, due_on=DUE, filed_on=_late(45), nominal_capital=2_000_000, prior_defaults=5)
        assert fee["higher_fee"] is False and fee["additional_fee"] == 400 * 4, form
    assert higher_fee_applies("PAS-3", 1) and not higher_fee_applies("PAS-3", 0) and not higher_fee_applies("DIR-12", 9)


def test_sh7_and_the_charge_forms_are_not_put_through_table_b():
    """Table B excludes an increase in nominal capital (Table C) and the charge forms (Table E)."""
    for form in ("SH-7", "CHG-1", "CHG-9"):
        fee = estimate(form, due_on=DUE, filed_on=_late(45), nominal_capital=2_000_000, prior_defaults=5)
        assert fee["additional_fee"] is None and fee["total"] is None and fee["higher_fee"] is False, form
        assert fee["notes"][0].startswith("Not estimated")
    assert "Table C" in estimate("SH-7", due_on=DUE, filed_on=_late(1))["notes"][0]


def test_annual_forms_are_rs_100_a_day():
    """Table D: delay beyond section 92(4) or 137(1), Rs 100 a day; never the higher fee."""
    fee = estimate("MGT-7", due_on=DUE, filed_on=_late(40), nominal_capital=2_000_000, prior_defaults=3)
    assert (fee["additional_fee"], fee["higher_fee"], fee["total"]) == (4000, False, 4400)
    assert estimate("AOC-4", due_on=DUE, filed_on=_late(1), nominal_capital=None)["additional_fee"] == 100


def test_no_authorised_capital_means_no_total_rather_than_a_guess():
    fee = estimate("DPT-3", due_on=DUE, filed_on=_late(10), nominal_capital=None)
    assert fee["normal_fee"] is None and fee["additional_fee"] is None and fee["total"] is None


def test_dir3_kyc_web_fees_from_g_s_r_300e():
    """Item VII: nil within rule 12A(1); Rs 5,000 after it or to reactivate; Rs 500 a change filing."""
    assert estimate("DIR-3 KYC Web", due_on=DUE, filed_on=DUE)["total"] == 0
    late = estimate("DIR-3 KYC Web", due_on=DUE, filed_on=_late(1))
    assert late["per_person"] is True and late["additional_fee_verified"] is True and late["total"] == 5000
    assert "300(E)" in late["basis"] and "Rs 500" in " ".join(late["notes"])


def test_general_circular_05_2026_waives_the_additional_fee_for_2025_26_annual_forms():
    """GC 05/2026 (24 October 2026): AOC-4 family for FY 2025-26 up to 31 December 2026, MGT-7 and
    MGT-7A up to 31 January 2027, without additional fee. After that the fee runs from the due date."""
    agm_due = date(2026, 9, 30)
    mgt7_due, aoc4_due = agm_due + timedelta(days=60), agm_due + timedelta(days=30)
    within = estimate("MGT-7", due_on=mgt7_due, filed_on=date(2026, 12, 25), fy="2025-26", nominal_capital=2_000_000)
    assert (within["additional_fee"], within["total"]) == (0, 400) and "05/2026" in " ".join(within["notes"])
    after = estimate("MGT-7", due_on=mgt7_due, filed_on=date(2027, 2, 1), fy="2025-26", nominal_capital=2_000_000)
    assert after["additional_fee"] == 100 * (date(2027, 2, 1) - mgt7_due).days
    assert "only up to 31 January 2027" in " ".join(after["notes"])
    assert estimate("AOC-4", due_on=aoc4_due, filed_on=date(2026, 12, 31), fy="2025-26")["additional_fee"] == 0
    assert estimate("AOC-4", due_on=aoc4_due, filed_on=date(2027, 1, 5), fy="2025-26")["additional_fee"] > 0
    # Another year is not covered, and nor is a form the circular does not name.
    assert estimate("MGT-7", due_on=mgt7_due, filed_on=date(2026, 12, 25), fy="2026-27")["additional_fee"] > 0
    assert relaxation("ADT-1", "2025-26") is None
    assert relaxation("DPT-3", "2025-26")[0] == date(2026, 7, 31)
    assert relaxation("CRA-4", "2025-26")[0] == date(2026, 12, 31)
