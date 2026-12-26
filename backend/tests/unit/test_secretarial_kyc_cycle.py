"""DIR-3 KYC: Rule 12A of the Companies (Appointment and Qualification of Directors) Rules, 2014, as
amended by G.S.R. 943(E) of 31 December 2025, in force from 31 March 2026.

A director holding a DIN on 31 March of a financial year files DIR-3 KYC Web once every three
consecutive financial years, on or before 30 June of the year that follows. Before the amendment the
filing was annual, by 30 September. The worked examples below are the ones the professional bodies
published with the amendment (ICAI, 2 January 2026; TaxGuru, 1 January 2026).
"""

from datetime import date

from app.services.secretarial.kyc_tracker import (
    TRIENNIAL_FROM,
    kyc_due_in_year,
    kyc_regime,
    next_kyc_due,
)


def test_the_triennial_regime_starts_with_the_year_ending_31_march_2026():
    assert TRIENNIAL_FROM == date(2026, 3, 31)
    assert kyc_regime(date(2026, 3, 31)) == "triennial"
    assert kyc_regime(date(2025, 3, 31)) == "annual"


def test_a_director_who_filed_for_2024_25_next_files_by_30_june_2028():
    """ICAI: directors who completed KYC before the change are next due by 30 June 2028."""
    assert next_kyc_due(date(2025, 9, 10)) == date(2028, 6, 30)
    # A late filing for 2024-25 made in the same year counts the same way.
    assert next_kyc_due(date(2026, 1, 15)) == date(2028, 6, 30)


def test_a_filing_under_the_new_rule_starts_the_next_three_year_cycle():
    assert next_kyc_due(date(2028, 5, 2)) == date(2031, 6, 30)


def test_no_recorded_filing_means_no_date_is_invented():
    assert next_kyc_due(None) is None


def test_the_company_calendar_row_falls_only_in_the_third_year():
    filed = date(2025, 9, 10)  # covered 2024-25
    assert kyc_due_in_year(filed, date(2026, 3, 31)) is False  # 2025-26
    assert kyc_due_in_year(filed, date(2027, 3, 31)) is False  # 2026-27
    assert kyc_due_in_year(filed, date(2028, 3, 31)) is True   # 2027-28: file by 30 June 2028
    assert kyc_due_in_year(filed, date(2029, 3, 31)) is False
    assert kyc_due_in_year(filed, date(2031, 3, 31)) is True   # the cycle after, if filed on time


def test_a_year_before_the_last_filing_is_never_due_again():
    assert kyc_due_in_year(date(2028, 5, 2), date(2028, 3, 31)) is False
