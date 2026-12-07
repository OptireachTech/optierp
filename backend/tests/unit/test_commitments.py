"""Unit tests for the due dates of recurring commitments (no database)."""

from datetime import date

import pytest

from app.services.reports.commitments import _add_months, occurrences


def d(text: str) -> date:
    return date.fromisoformat(text)


def test_monthly_keeps_the_day_and_clamps_in_short_months():
    got = occurrences(d("2026-01-31"), None, "Monthly", d("2026-01-01"), d("2026-06-30"))
    assert got == [d("2026-01-31"), d("2026-02-28"), d("2026-03-31"), d("2026-04-30"), d("2026-05-31"), d("2026-06-30")]
    # The day comes from the first due date every time, so 29 Feb returns in a leap year.
    leap = occurrences(d("2024-02-29"), None, "Yearly", d("2026-01-01"), d("2028-12-31"))
    assert leap == [d("2026-02-28"), d("2027-02-28"), d("2028-02-29")]


def test_weekly_steps_of_seven_days_from_the_first_due_date():
    got = occurrences(d("2026-07-31"), None, "Weekly", d("2026-08-03"), d("2026-08-21"))
    assert got == [d("2026-08-07"), d("2026-08-14"), d("2026-08-21")]
    assert occurrences(d("2026-08-10"), None, "Weekly", d("2026-08-10"), d("2026-08-10")) == [d("2026-08-10")]


def test_quarterly_and_half_yearly():
    assert occurrences(d("2026-05-15"), None, "Quarterly", d("2026-08-03"), d("2026-12-31")) == [
        d("2026-08-15"), d("2026-11-15")]
    assert occurrences(d("2026-05-15"), None, "Half-yearly", d("2026-01-01"), d("2027-12-31")) == [
        d("2026-05-15"), d("2026-11-15"), d("2027-05-15"), d("2027-11-15")]


def test_the_window_and_the_end_date_are_inclusive():
    start = d("2026-05-10")
    assert occurrences(start, d("2026-08-10"), "Monthly", d("2026-08-10"), d("2026-12-31")) == [d("2026-08-10")]
    assert occurrences(start, d("2026-08-09"), "Monthly", d("2026-08-10"), d("2026-12-31")) == []
    assert occurrences(start, None, "Monthly", d("2026-06-11"), d("2026-07-09")) == []  # between two due dates
    assert occurrences(d("2027-01-01"), None, "Monthly", d("2026-08-03"), d("2026-11-01")) == []  # starts later


def test_unknown_frequency_is_an_error():
    with pytest.raises(ValueError):
        occurrences(d("2026-01-01"), None, "Fortnightly", d("2026-01-01"), d("2026-12-31"))


def test_add_months_rolls_over_the_year():
    assert _add_months(d("2026-11-30"), 3) == d("2027-02-28")
    assert _add_months(d("2026-12-15"), 1) == d("2027-01-15")
