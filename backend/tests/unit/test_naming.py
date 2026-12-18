"""Unit tests — naming series pattern engine (app.core.naming)."""

from datetime import date

from app.core.naming import expand_series, financial_year_label, format_name
from app.schemas.compliance import DEFAULT_SALES_INVOICE_SERIES, gst_series_problem


def test_expand_simple_prefix():
    prefix, digits = expand_series("SINV-", on_date=date(2026, 6, 11))
    assert prefix == "SINV-"
    assert digits == 5


def test_expand_year_token():
    prefix, digits = expand_series("SINV-.YYYY.-", on_date=date(2026, 6, 11))
    assert prefix == "SINV-2026-"
    assert digits == 5


def test_expand_all_date_tokens_and_width():
    prefix, digits = expand_series("PO-.YY.-.MM.-.DD.-.#####", on_date=date(2026, 6, 5))
    assert prefix == "PO-26-06-05-"
    assert digits == 5


def test_expand_custom_width():
    prefix, digits = expand_series("JV-.YYYY.-.###", on_date=date(2026, 1, 1))
    assert prefix == "JV-2026-"
    assert digits == 3


def test_format_name_zero_padding():
    assert format_name("SINV-2026-", 1, 5) == "SINV-2026-00001"
    assert format_name("SINV-2026-", 12345, 5) == "SINV-2026-12345"
    assert format_name("JV-", 7, 3) == "JV-007"


def test_format_name_overflow_keeps_digits():
    # counter beyond the padding width must not truncate
    assert format_name("X-", 123456, 5) == "X-123456"


def test_year_rollover_gives_new_prefix():
    p2026, _ = expand_series("SINV-.YYYY.-", on_date=date(2026, 12, 31))
    p2027, _ = expand_series("SINV-.YYYY.-", on_date=date(2027, 1, 1))
    assert p2026 != p2027  # separate counters per fiscal period, ERPNext-style


def test_financial_year_runs_april_to_march():
    assert financial_year_label(date(2026, 4, 1)) == "26-27"
    assert financial_year_label(date(2027, 3, 31)) == "26-27"
    assert financial_year_label(date(2027, 4, 1)) == "27-28"
    assert financial_year_label(date(2099, 12, 1)) == "99-00"


def test_default_sales_series_is_gst_ready():
    prefix, digits = expand_series(DEFAULT_SALES_INVOICE_SERIES, on_date=date(2026, 12, 18))
    name = format_name(prefix, 1, digits)
    assert name == "SINV/26-27/00001"
    assert len(name) == 16  # GST Rule 46 limit
    # a new financial year starts a new counter
    assert expand_series(DEFAULT_SALES_INVOICE_SERIES, on_date=date(2027, 4, 1))[0] == "SINV/27-28/"


def test_gst_series_rules():
    assert gst_series_problem("SINV/.FY./") is None
    assert gst_series_problem("INV-.YY.-.####") is None
    assert gst_series_problem("MAH/.FY./.###") is None
    assert "19 characters" in gst_series_problem("ACC-SINV-.YYYY.-")
    assert "only letters" in gst_series_problem("INV_.FY._")
    assert "only letters" in gst_series_problem("INV .FY./")
    assert "empty" in gst_series_problem("  ")
