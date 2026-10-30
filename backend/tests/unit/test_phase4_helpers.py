"""Unit tests for the small pure helpers behind the Phase 4 reports (no database)."""

from datetime import date

import pytest

from app.core.exceptions import ValidationError
from app.services.reports.tax_depreciation import ay_window


def test_assessment_year_maps_to_the_financial_year_before_it():
    assert ay_window("2027-28") == (date(2026, 4, 1), date(2027, 3, 31))
    assert ay_window("2026-27") == (date(2025, 4, 1), date(2026, 3, 31))
    assert ay_window("2099-00") == (date(2098, 4, 1), date(2099, 3, 31))  # the century rolls over


@pytest.mark.parametrize("code", ["2027", "2027-29", "27-28", "abcd-ef", "2027-2028", ""])
def test_a_malformed_assessment_year_is_rejected(code):
    with pytest.raises(ValidationError):
        ay_window(code)


def test_abc_class_boundaries():
    from decimal import Decimal

    from app.services.reports.common import abc_class

    assert [abc_class(Decimal(x)) for x in ("0", "79.99", "80", "94.99", "95", "100")] == ["A", "A", "B", "B", "C", "C"]
