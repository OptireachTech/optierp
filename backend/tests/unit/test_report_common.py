"""Unit: shared report maths, periods and the report registry (no database)."""

from datetime import date
from decimal import Decimal as D

import pytest

from app.core.exceptions import ValidationError
from app.schemas.report_envelope import ReportResult
from app.services.reports import common, registry
from app.services.reports.gaps import NOT_TRACKED, not_tracked_result


def test_safe_div_and_pct():
    assert common.safe_div(D(1), D(0)) is None
    assert common.safe_div(D(1), D(4)) == D("0.25")
    assert common.pct(D(1), D(4)) == D(25)
    assert common.pct(D(1), D(0)) is None


def test_pct_change_handles_zero_and_negative_base():
    assert common.pct_change(D(110), D(100)) == D(10)
    assert common.pct_change(D(50), D(100)) == D(-50)
    assert common.pct_change(D(5), D(0)) is None
    # a loss shrinking from -100 to -50 is an improvement
    assert common.pct_change(D(-50), D(-100)) == D(50)


def test_money_rounds_half_up():
    assert common.money(D("1.005")) == D("1.01")
    assert common.money(D("2.004")) == D("2.00")


def test_moving_average_waits_for_a_full_window():
    out = common.moving_average([D(10), D(20), D(30), D(40)], 3)
    assert out == [None, None, D(20), D(30)]
    with pytest.raises(ValueError):
        common.moving_average([D(1)], 0)


def test_periods():
    assert common.month_of(date(2026, 2, 10)) == common.Period(date(2026, 2, 1), date(2026, 2, 28))
    assert common.previous_month(date(2026, 1, 15)) == common.Period(
        date(2025, 12, 1), date(2025, 12, 31)
    )
    assert common.indian_fy(date(2026, 3, 31)) == common.Period(date(2025, 4, 1), date(2026, 3, 31))
    assert common.indian_fy(date(2026, 4, 1)) == common.Period(date(2026, 4, 1), date(2027, 3, 31))


def test_previous_period_has_same_length_and_abuts():
    p = common.Period(date(2026, 4, 1), date(2026, 4, 30))
    prev = common.previous_period(p)
    assert prev == common.Period(date(2026, 3, 2), date(2026, 3, 31))
    assert prev.days == p.days


def test_same_period_last_year_survives_leap_day():
    p = common.Period(date(2024, 2, 1), date(2024, 2, 29))
    assert common.same_period_last_year(p) == common.Period(date(2023, 2, 1), date(2023, 2, 28))


def test_month_starts():
    p = common.Period(date(2026, 11, 15), date(2027, 2, 3))
    assert common.month_starts(p) == [
        date(2026, 11, 1), date(2026, 12, 1), date(2027, 1, 1), date(2027, 2, 1),
    ]


def test_named_formulas():
    assert common.days_ratio(D(100), D(1000), 365) == D(36.5)
    assert common.days_ratio(D(100), D(0), 365) is None
    assert common.turnover(D(600), D(200)) == D(3)
    # one customer = maximum concentration; four equal customers = 2,500
    assert common.hhi([D(100)]) == D(10000)
    assert common.hhi([D(25)] * 4) == D(2500)
    assert common.hhi([]) is None


# --- registry ---------------------------------------------------------------------------


async def _dummy(db, company_id, **kw):
    return ReportResult(id="x", title="X")


def _report(*params: registry.Param) -> registry.ReportDef:
    return registry.ReportDef(
        id="x", title="X", description="", category="t", permission=("GL Entry", "report"),
        fn=_dummy, params=params,
    )


def test_parse_params_coerces_and_applies_defaults():
    rep = _report(
        registry.Param("as_of", "As on", "date"),
        registry.Param("top", "Top N", "int", default=10),
        registry.Param("flag", "Flag", "bool", default=False),
    )
    out = registry.parse_params(rep, {"as_of": "2026-06-30", "flag": "true"})
    assert out == {"as_of": date(2026, 6, 30), "top": 10, "flag": True}


def test_parse_params_rejects_bad_input():
    rep = _report(
        registry.Param("as_of", "As on", "date", required=True),
        registry.Param("mode", "Mode", "str", choices=("a", "b")),
    )
    with pytest.raises(ValidationError):
        registry.parse_params(rep, {})  # required missing
    with pytest.raises(ValidationError):
        registry.parse_params(rep, {"as_of": "30/06/2026"})  # not ISO
    with pytest.raises(ValidationError):
        registry.parse_params(rep, {"as_of": "2026-06-30", "mode": "c"})  # not a choice
    with pytest.raises(ValidationError):
        registry.parse_params(rep, {"as_of": "2026-06-30", "form_date": "2026-01-01"})  # typo


def test_duplicate_registration_is_an_error():
    @registry.register_report(
        id="__dup_test__", title="t", description="d", category="c", permission=("GL Entry", "report")
    )
    async def first(db, company_id):  # pragma: no cover - never called
        ...

    try:
        with pytest.raises(RuntimeError):
            registry.register_report(
                id="__dup_test__", title="t", description="d", category="c",
                permission=("GL Entry", "report"),
            )(first)
    finally:
        registry._REGISTRY.pop("__dup_test__", None)


def test_not_tracked_topics_answer_explicitly():
    topic = NOT_TRACKED["sales-rep-performance"]
    result = not_tracked_result(topic)
    assert result.status == "not_tracked"
    assert result.rows == []
    assert "sales person" in result.notes[0]


def test_cash_bank_position_is_registered():
    import app.services.reports  # noqa: F401

    rep = registry.get_report("cash-bank-position")
    assert rep is not None and rep.permission == ("GL Entry", "report")


def test_menu_lists_owner_categories_first_and_unknown_ones_last():
    import app.services.reports  # noqa: F401

    categories = []
    for r in registry.all_reports():
        if r.category not in categories:
            categories.append(r.category)
    assert categories[0] == "Executive" and categories[-1] == "Accounts"
    assert categories == sorted(categories, key=registry._category_rank)
    assert registry.all_reports()[0].id == "daily-flash"  # the screen opens on the owner's snapshot


def test_containing_period_for_month_quarter_and_year():
    d = date(2026, 11, 17)
    assert common.containing_period("month", d) == common.Period(date(2026, 11, 1), date(2026, 11, 30))
    assert common.containing_period("quarter", d) == common.Period(date(2026, 10, 1), date(2026, 12, 31))
    assert common.containing_period("year", d) == common.Period(date(2026, 4, 1), date(2027, 3, 31))
    # the Jan-Mar quarter belongs to the previous financial year but is still one calendar quarter
    assert common.containing_period("quarter", date(2027, 2, 3)) == common.Period(date(2027, 1, 1), date(2027, 3, 31))
    with pytest.raises(ValueError):
        common.containing_period("week", d)


def test_trailing_periods_end_on_the_chosen_date_and_step_back_whole_periods():
    quarters = common.trailing_periods(date(2026, 11, 17), "quarter", 3)
    assert quarters == [
        common.Period(date(2026, 4, 1), date(2026, 6, 30)),
        common.Period(date(2026, 7, 1), date(2026, 9, 30)),
        common.Period(date(2026, 10, 1), date(2026, 11, 17)),  # the newest runs only to the chosen date
    ]
    months = common.trailing_periods(date(2027, 1, 31), "month", 3)
    assert [m.from_date for m in months] == [date(2026, 11, 1), date(2026, 12, 1), date(2027, 1, 1)]
    years = common.trailing_periods(date(2027, 3, 31), "year", 2)
    assert years[0] == common.Period(date(2025, 4, 1), date(2026, 3, 31)) and years[1].to_date == date(2027, 3, 31)
    assert common.trailing_periods(date(2026, 6, 30), "month", 1) == [common.Period(date(2026, 6, 1), date(2026, 6, 30))]
    with pytest.raises(ValueError):
        common.trailing_periods(date(2026, 6, 30), "month", 0)


def test_comparison_gives_the_previous_period_and_the_same_dates_last_year():
    c = common.comparison(common.Period(date(2026, 6, 1), date(2026, 6, 30)))
    assert c.previous == common.Period(date(2026, 5, 2), date(2026, 5, 31))  # same 30 days, ending the day before
    assert c.last_year == common.Period(date(2025, 6, 1), date(2025, 6, 30))
