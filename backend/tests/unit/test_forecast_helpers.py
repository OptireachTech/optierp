"""Unit tests for the small pure helpers behind the forecast reports (no database)."""

from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.core.exceptions import ValidationError
from app.services.reports import budgeting, forecast


def test_delays_round_half_up_to_whole_days():
    assert forecast._whole_days(Decimal("16.67")) == 17
    assert forecast._whole_days(Decimal("13.5")) == 14
    assert forecast._whole_days(Decimal("-4.5")) == -5  # half rounds away from zero
    assert forecast._whole_days(Decimal("-5")) == -5


def test_week_index_puts_past_dates_in_the_first_week():
    start = date(2026, 8, 3)
    assert forecast._week_index(date(2026, 7, 1), start) == 0
    assert forecast._week_index(date(2026, 8, 9), start) == 0
    assert forecast._week_index(date(2026, 8, 10), start) == 1
    assert forecast._week_index(date(2026, 11, 1), start) == 12  # last day of week 13


def test_what_if_limits():
    forecast._check_what_if(13, 0)
    forecast._check_what_if(52, 180)
    for weeks, delay in ((0, 0), (53, 0), (13, 181), (13, -61)):
        with pytest.raises(ValidationError):
            forecast._check_what_if(weeks, delay)


def test_monthly_shares_follow_the_distribution_or_fall_back_to_even():
    even = budgeting._shares(None)
    assert len(even) == 12 and sum(even) == pytest.approx(1)
    md = SimpleNamespace(**{f"month_{i}": 0 for i in range(1, 13)})
    md.month_1, md.month_2, md.month_3 = 25, 25, 50
    shares = budgeting._shares(md)
    assert shares[:3] == [Decimal("0.25"), Decimal("0.25"), Decimal("0.5")] and sum(shares[3:]) == 0
    # A distribution that does not add up to 100 is scaled so the year still adds up to the annual budget.
    md.month_3 = 150
    assert sum(budgeting._shares(md)) == 1
    # An empty distribution is treated as no distribution rather than dividing by zero.
    assert budgeting._shares(SimpleNamespace(**{f"month_{i}": 0 for i in range(1, 13)})) == even


def test_financial_year_months_count_from_the_start_month():
    fy = SimpleNamespace(year_start_date=date(2026, 4, 1))
    assert budgeting._month_index(fy, 2026, 4) == 0
    assert budgeting._month_index(fy, 2027, 3) == 11
    assert budgeting._month_start(fy, 0) == date(2026, 4, 1)
    assert budgeting._month_start(fy, 9) == date(2027, 1, 1)


def test_favourable_variance_has_opposite_signs_for_income_and_expense():
    assert budgeting._favourable(False, Decimal(100), Decimal(80)) == 20   # spent less than planned
    assert budgeting._favourable(True, Decimal(100), Decimal(80)) == -20   # earned less than planned
