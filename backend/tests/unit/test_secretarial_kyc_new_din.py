"""DIR-3 KYC for a new DIN, and the filing a change of particulars needs.

Rule 12A of the Companies (Appointment and Qualification of Directors) Rules, 2014, as substituted by
G.S.R. 943(E) of 31 December 2025, in force from 31 March 2026:

(1) "Every individual who holds a Director Identification Number as on the 31st March of a financial
    year, shall file KYC intimation in Form No. DIR-3 KYC Web ... on or before the 30th June of the
    immediately following every third consecutive financial year."
(2) "... in the event of change in his personal mobile number, email address or residential address,
    submit Form No. DIR-3 KYC Web within a period of thirty days of such change ..."

Sub-rule (1) has no words for a DIN allotted part-way through a cycle. The module counts the three
consecutive financial years from the year of allotment and says on the row that this is its reading.
"""

from datetime import date

from app.services.secretarial import kyc_tracker as kyc


def test_a_din_allotted_in_2025_26_is_first_due_by_30_june_2028():
    """Held on 31 March 2026, 2027 and 2028: three consecutive financial years, so 30 June 2028."""
    allotted = date(2025, 4, 15)
    base, kind = kyc.kyc_base(None, allotted)
    assert (base, kind) == (allotted, "allotment")
    assert kyc.next_kyc_due(base) == date(2028, 6, 30)


def test_the_first_filing_falls_in_the_third_year_and_not_before():
    allotted = date(2026, 3, 10)  # still FY 2025-26
    assert not kyc.kyc_due_in_year(allotted, date(2026, 3, 31))
    assert not kyc.kyc_due_in_year(allotted, date(2027, 3, 31))
    assert kyc.kyc_due_in_year(allotted, date(2028, 3, 31))


def test_a_din_allotted_in_2026_27_is_first_due_by_30_june_2029():
    assert kyc.next_kyc_due(kyc.kyc_base(None, date(2026, 6, 1))[0]) == date(2029, 6, 30)


def test_a_new_din_falls_due_with_a_director_who_filed_the_same_year():
    """The reading keeps everyone verified in one financial year on one date: a filing in FY 2025-26
    is next due on 30 June 2028 (MCA's own example), and so is a DIN allotted in that year."""
    filed_in_the_year = kyc.next_kyc_due(kyc.kyc_base(date(2025, 9, 10), None)[0])
    allotted_in_the_year = kyc.next_kyc_due(kyc.kyc_base(None, date(2025, 9, 10))[0])
    assert filed_in_the_year == allotted_in_the_year == date(2028, 6, 30)


def test_the_row_names_the_reading_and_the_other_date_and_asks_a_cs():
    text = kyc.due_basis(None, date(2025, 4, 15))
    assert "30 June 2028" in text and "30 June 2029" in text
    assert "module's reading" in text and "A CS to confirm" in text
    assert "2025-26, 2026-27, 2027-28" in text


def test_a_din_allotted_before_1_april_2025_needs_the_last_filing():
    """That DIN was held on 31 March 2025 under the annual rule, so its allotment dates nothing."""
    assert kyc.kyc_base(None, date(2024, 11, 2)) == (None, "none")
    text = kyc.due_basis(None, date(2024, 11, 2))
    assert "filed every year" in text and "not recorded" in text


def test_a_filing_after_the_allotment_dates_the_cycle():
    assert kyc.kyc_base(date(2028, 6, 1), date(2025, 4, 15)) == (date(2028, 6, 1), "filing")
    assert kyc.next_kyc_due(date(2028, 6, 1)) == date(2031, 6, 30)


def test_a_din_allotted_after_its_last_recorded_filing_starts_again_from_the_allotment():
    """A new DIN for someone whose recorded KYC belongs to an earlier one."""
    assert kyc.kyc_base(date(2025, 9, 10), date(2026, 1, 5)) == (date(2026, 1, 5), "allotment")


def test_a_din_is_not_held_on_a_year_end_before_its_allotment():
    assert not kyc.held_on_year_end(date(2026, 6, 1), date(2026, 3, 31))
    assert kyc.held_on_year_end(date(2026, 3, 31), date(2026, 3, 31))
    assert kyc.held_on_year_end(None, date(2026, 3, 31))


def test_a_change_of_particulars_is_due_thirty_days_after_it():
    """Rule 12A(2): "within a period of thirty days of such change". A change on 10 August 2026 is filed
    by 9 September 2026."""
    assert kyc.change_due(date(2026, 8, 10)) == date(2026, 9, 9)
    assert kyc.describe_particulars(["mobile", "residential_address"]) == "personal mobile number, residential address"
