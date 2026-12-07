"""Integration: ABC Analysis and Stock Movement Summary, on the same stock book as the Inventory Turnover tests (June 2026).

FAST: 10 bought at 100, 6 delivered, 2 moved to another warehouse -> 4 left. SLOW: 10 bought at 50, 1 issued -> 9 left."""

import pytest

from tests.integration.analytics_helpers import API, run
from tests.integration.test_analytics_inventory_turnover import PERIOD, _stock_book

pytestmark = pytest.mark.asyncio


async def test_abc_analysis_ranks_items_by_cost_of_stock_used(ctx):
    client, _company, headers = ctx
    await _stock_book(ctx)
    body = await run(client, headers, "abc-analysis", **PERIOD)

    fast, slow = body["rows"]
    # Cost used: FAST 6 × 100 = 600 (the transfer is not use), SLOW 1 × 50 = 50; total 650.
    assert (fast["item_code"], float(fast["cost_used"]), float(fast["qty_used"]), float(fast["share_pct"]), fast["abc_class"]) == (
        "FAST", 600, 6, 92.31, "A")
    assert (slow["item_code"], float(slow["cost_used"]), float(slow["share_pct"]), float(slow["cumulative_pct"]), slow["abc_class"]) == (
        "SLOW", 50, 7.69, 100, "B")  # FAST already holds 92.31%, which is past 80%, so SLOW is class B
    t = body["totals"]
    assert (t["items_used"], float(t["total_cost_used"]), t["a_items"], t["b_items"], t["c_items"]) == (2, 650, 1, 1, 0)
    assert (float(t["a_share"]), float(t["b_share"]), float(t["c_share"])) == (92.31, 7.69, 0)
    # A window with no stock used ranks nothing.
    quiet = await run(client, headers, "abc-analysis", from_date="2026-06-01", to_date="2026-06-09")
    assert quiet["rows"] == [] and float(quiet["totals"]["total_cost_used"]) == 0


async def test_stock_movement_rolls_each_item_from_opening_to_closing(ctx):
    client, _company, headers = ctx
    await _stock_book(ctx)
    body = await run(client, headers, "stock-movement-summary", **PERIOD)

    slow, fast = body["rows"]  # by closing value: SLOW 9 × 50 = 450, FAST 4 × 100 = 400
    f = lambda row, key: float(row[key])  # noqa: E731
    assert (f(fast, "opening_qty"), f(fast, "purchased"), f(fast, "sold"), f(fast, "manufactured"), f(fast, "other"),
            f(fast, "closing_qty"), f(fast, "closing_value")) == (0, 10, -6, 0, 0, 4, 400)  # the transfer nets to nothing
    assert (f(slow, "purchased"), f(slow, "sold"), f(slow, "other"), f(slow, "closing_qty"), f(slow, "closing_value")) == (
        10, 0, -1, 9, 450)  # the one issued is an adjustment
    for row in body["rows"]:
        assert f(row, "closing_qty") == sum(f(row, k) for k in ("opening_qty", "purchased", "sold", "manufactured", "other"))
    assert body["totals"]["items"] == 2 and float(body["totals"]["closing_value"]) == 850

    # The closing quantities tie to the Inventory Valuation quantities for the same date.
    valuation = await run(client, headers, "inventory-valuation", group_by="item", as_of=PERIOD["to_date"])
    assert sum(float(r["qty"]) for r in valuation["rows"]) == sum(f(r, "closing_qty") for r in body["rows"]) == 13


async def test_a_later_period_opens_with_what_the_earlier_one_closed(ctx):
    client, _company, headers = ctx
    await _stock_book(ctx)
    july = await run(client, headers, "stock-movement-summary", from_date="2026-07-01", to_date="2026-07-31")
    rows = {r["item_code"]: r for r in july["rows"]}
    assert (float(rows["FAST"]["opening_qty"]), float(rows["FAST"]["closing_qty"]), float(rows["FAST"]["purchased"])) == (4, 4, 0)
    assert (float(rows["SLOW"]["opening_qty"]), float(rows["SLOW"]["closing_qty"])) == (9, 9)  # kept though nothing moved


async def test_stock_reports_empty_and_validation(ctx):
    client, _company, headers = ctx
    for report in ("abc-analysis", "stock-movement-summary"):
        assert (await run(client, headers, report, **PERIOD))["rows"] == []
        for params in ({"top_n": "0"}, {"from_date": "2026-07-01", "to_date": "2026-06-01"}):
            r = await client.get(f"{API}/analytics/reports/{report}", params=params, headers=headers)
            assert r.status_code == 422, (report, params, r.text)
