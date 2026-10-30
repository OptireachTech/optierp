"""Integration: Stock-Out Risk, with hand-computed numbers as on 30 June 2026."""

import pytest

from tests.integration.analytics_helpers import API, customer, run, supplier
from tests.integration.test_analytics_inventory_turnover import _doc
from tests.integration.test_module03_05_supply_chain import make_item, make_warehouse

pytestmark = pytest.mark.asyncio

AS_OF = "2026-06-30"


async def _stock_book(ctx, fast_lead_time=0):
    """FAST: 10 bought, 6 delivered on 10 Jun, 2 moved to another warehouse → 4 on hand.
    SLOW: 10 bought, 1 issued on 20 Jun → 9 on hand. GONE: 6 bought and all 6 delivered on 15 Jun → none left.
    IDLE: 5 bought and never sold."""
    client, _company, headers = ctx
    main, other = await make_warehouse(client, headers, "Main"), await make_warehouse(client, headers, "Other")
    fast = await make_item(client, headers, "FAST", main["id"], lead_time_days=fast_lead_time)
    slow = await make_item(client, headers, "SLOW", main["id"])
    gone = await make_item(client, headers, "GONE", main["id"])
    idle = await make_item(client, headers, "IDLE", main["id"])
    supp, cust = await supplier(client, headers, "Stock Supplier"), await customer(client, headers, "Stock Customer")
    for item, qty in ((fast, 10), (slow, 10), (gone, 6), (idle, 5)):
        await _doc(client, headers, "purchase-receipts", {
            "supplier_id": supp["id"], "posting_date": "2026-06-02",
            "items": [{"item_id": item["id"], "qty": str(qty), "rate": "100", "warehouse_id": main["id"]}]})
    await _doc(client, headers, "delivery-notes", {
        "customer_id": cust["id"], "posting_date": "2026-06-10",
        "items": [{"item_id": fast["id"], "qty": "6", "warehouse_id": main["id"]}]})
    await _doc(client, headers, "delivery-notes", {
        "customer_id": cust["id"], "posting_date": "2026-06-15",
        "items": [{"item_id": gone["id"], "qty": "6", "warehouse_id": main["id"]}]})
    await _doc(client, headers, "stock-entries", {
        "purpose": "Material Transfer", "posting_date": "2026-06-12",
        "from_warehouse_id": main["id"], "to_warehouse_id": other["id"],
        "items": [{"item_id": fast["id"], "qty": "2"}]})
    await _doc(client, headers, "stock-entries", {
        "purpose": "Material Issue", "posting_date": "2026-06-20", "from_warehouse_id": main["id"],
        "items": [{"item_id": slow["id"], "qty": "1"}]})


async def test_items_that_will_run_out_are_flagged_at_the_recent_pace(ctx):
    client, _company, headers = ctx
    await _stock_book(ctx)
    body = await run(client, headers, "stock-out-risk", as_of=AS_OF)

    # 30 days (1-30 Jun). GONE: sold 6 → 0.2/day, nothing left. FAST: 6 → 0.2/day, 4 on hand (the transferred 2 still
    # count) → 20 days, more than the 14-day warning. SLOW: 1 → 270 days. IDLE was never sold, so is not checked.
    [gone] = body["rows"]
    assert (gone["item_code"], gone["risk"], float(gone["on_hand"]), float(gone["sold_per_day"])) == (
        "GONE", "Out of stock", 0, 0.2)
    assert (float(gone["days_of_cover"]), gone["runs_out_on"]) == (0, AS_OF)
    assert float(gone["suggested_order_qty"]) == 2.8  # 0.2 × 14 days, nothing on hand
    t = body["totals"]
    assert (t["items_selling"], t["items_at_risk"], t["out_of_stock"], t["critical"], t["low"]) == (3, 1, 1, 0, 0)


async def test_wider_warning_window_adds_low_stock_and_orders_to_cover_it(ctx):
    client, _company, headers = ctx
    await _stock_book(ctx)
    body = await run(client, headers, "stock-out-risk", as_of=AS_OF, cover_days=30)

    gone, fast = body["rows"]  # out of stock first, then by days left
    assert fast["item_code"] == "FAST" and fast["risk"] == "Low"
    assert (float(fast["on_hand"]), float(fast["days_of_cover"]), fast["runs_out_on"]) == (4, 20, "2026-07-20")
    assert float(fast["suggested_order_qty"]) == 2  # 0.2 × 30 − 4
    assert float(gone["suggested_order_qty"]) == 6  # 0.2 × 30
    assert (body["totals"]["low"], body["totals"]["items_at_risk"]) == (1, 2)


async def test_stock_that_ends_before_the_lead_time_is_critical(ctx):
    client, _company, headers = ctx
    await _stock_book(ctx, fast_lead_time=25)
    body = await run(client, headers, "stock-out-risk", as_of=AS_OF)

    gone, fast = body["rows"]
    assert (fast["item_code"], fast["risk"], fast["lead_time_days"]) == ("FAST", "Critical", 25)
    assert float(fast["suggested_order_qty"]) == 3.8  # 0.2 × (25 + 14) − 4
    assert "25-day lead time" in fast["action"]
    assert body["totals"]["critical"] == 1


async def test_pace_window_and_boundary(ctx):
    client, _company, headers = ctx
    await _stock_book(ctx)
    # 21 days (10-30 Jun): FAST sold 6 → 4 on hand lasts exactly 14 days, which is not "under 14".
    edge = await run(client, headers, "stock-out-risk", as_of=AS_OF, lookback_days=21)
    assert [r["item_code"] for r in edge["rows"]] == ["GONE"]
    over = await run(client, headers, "stock-out-risk", as_of=AS_OF, lookback_days=21, cover_days=15)
    assert [(r["item_code"], float(r["days_of_cover"])) for r in over["rows"]] == [("GONE", 0), ("FAST", 14)]
    # A window that ends before anything was sold has no pace to measure.
    quiet = await run(client, headers, "stock-out-risk", as_of="2026-06-09")
    assert quiet["rows"] == [] and quiet["totals"]["items_selling"] == 0
    # An earlier date replays the ledger: on 16 Jun GONE has been delivered, FAST still has 4, SLOW none sold yet.
    earlier = await run(client, headers, "stock-out-risk", as_of="2026-06-16", cover_days=30)
    assert [r["item_code"] for r in earlier["rows"]] == ["GONE", "FAST"]
    assert float(earlier["rows"][1]["on_hand"]) == 4 and float(earlier["rows"][1]["sold_per_day"]) == 0.2


async def test_empty_stock_and_bad_parameters(ctx):
    client, _company, headers = ctx
    empty = await run(client, headers, "stock-out-risk", as_of=AS_OF)
    assert empty["rows"] == [] and empty["totals"]["items_at_risk"] == 0
    for params in ({"lookback_days": "0"}, {"lookback_days": "366"}, {"cover_days": "0"}, {"cover_days": "x"}):
        r = await client.get(f"{API}/analytics/reports/stock-out-risk", params=params, headers=headers)
        assert r.status_code == 422, (params, r.text)
