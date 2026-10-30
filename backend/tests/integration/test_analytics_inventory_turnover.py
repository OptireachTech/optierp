"""Integration: Inventory Turnover, with hand-computed numbers for June 2026 (30 days)."""

import pytest

from tests.integration.analytics_helpers import API, customer, run, supplier
from tests.integration.test_module03_05_supply_chain import make_item, make_warehouse

pytestmark = pytest.mark.asyncio

PERIOD = {"from_date": "2026-06-01", "to_date": "2026-06-30"}


async def _doc(client, headers, path, body):
    r = await client.post(f"{API}/{path}", json=body, headers=headers)
    assert r.status_code == 201, r.text
    s = await client.post(f"{API}/{path}/{r.json()['id']}/submit", headers=headers)
    assert s.status_code == 200, s.text


async def _stock_book(ctx):
    """FAST: 10 bought at 100, 6 delivered, 2 moved to another warehouse. SLOW: 10 bought at 50, 1 issued.

    Cost used in June: FAST 600 (the transfer is not use), SLOW 50.
    Closing value: FAST 400 (4 left, the 2 transferred still count), SLOW 450."""
    client, _company, headers = ctx
    main, other = await make_warehouse(client, headers, "Main"), await make_warehouse(client, headers, "Other")
    group = (await client.post(f"{API}/item-groups", json={"item_group_name": "Hardware"}, headers=headers)).json()
    fast = await make_item(client, headers, "FAST", main["id"], item_group_id=group["id"])
    slow = await make_item(client, headers, "SLOW", main["id"])
    supp, cust = await supplier(client, headers, "Stock Supplier"), await customer(client, headers, "Stock Customer")
    for item, rate in ((fast, 100), (slow, 50)):
        await _doc(client, headers, "purchase-receipts", {
            "supplier_id": supp["id"], "posting_date": "2026-06-02",
            "items": [{"item_id": item["id"], "qty": "10", "rate": str(rate), "warehouse_id": main["id"]}]})
    await _doc(client, headers, "delivery-notes", {
        "customer_id": cust["id"], "posting_date": "2026-06-10",
        "items": [{"item_id": fast["id"], "qty": "6", "warehouse_id": main["id"]}]})
    await _doc(client, headers, "stock-entries", {
        "purpose": "Material Transfer", "posting_date": "2026-06-12",
        "from_warehouse_id": main["id"], "to_warehouse_id": other["id"],
        "items": [{"item_id": fast["id"], "qty": "2"}]})
    await _doc(client, headers, "stock-entries", {
        "purpose": "Material Issue", "posting_date": "2026-06-20", "from_warehouse_id": main["id"],
        "items": [{"item_id": slow["id"], "qty": "1"}]})


async def test_turnover_by_item_counts_sales_and_consumption_but_not_transfers(ctx):
    client, _company, headers = ctx
    await _stock_book(ctx)
    body = await run(client, headers, "inventory-turnover", **PERIOD)
    rows = {r["code"]: r for r in body["rows"]}
    fast, slow = rows["FAST"], rows["SLOW"]
    # FAST: used 600, average (0 + 400) ÷ 2 = 200 → 3 turns, 200 ÷ 600 × 30 = 10 days of stock.
    assert (float(fast["cost_issued"]), float(fast["average_stock"])) == (600, 200)
    assert (float(fast["turnover"]), float(fast["days_of_stock"])) == (3, 10) and fast["flag"] is None
    # SLOW: used 50, average (0 + 450) ÷ 2 = 225 → 0.22 turns, 225 ÷ 50 × 30 = 135 days.
    assert (float(slow["cost_issued"]), float(slow["average_stock"])) == (50, 225)
    assert (float(slow["turnover"]), float(slow["days_of_stock"])) == (pytest.approx(0.22), 135)
    assert [r["code"] for r in body["rows"]] == ["SLOW", "FAST"]  # biggest average stock first
    t = body["totals"]
    assert (float(t["cost_of_stock_used"]), float(t["average_stock_value"])) == (650, 425)
    assert float(t["overall_turnover"]) == pytest.approx(1.53)
    assert float(t["overall_days_of_stock"]) == pytest.approx(19.62)
    assert t["members"] == 2


async def test_turnover_by_item_group_and_unused_stock_flag(ctx):
    client, _company, headers = ctx
    await _stock_book(ctx)
    # Only look at the days before anything was used: stock is held but nothing moved out yet.
    quiet = await run(client, headers, "inventory-turnover", from_date="2026-06-01", to_date="2026-06-09")
    assert all(r["flag"] == "No stock used in the period" for r in quiet["rows"])
    assert all(float(r["turnover"]) == 0 and r["days_of_stock"] is None for r in quiet["rows"])

    body = await run(client, headers, "inventory-turnover", group_by="item_group", **PERIOD)
    groups = {r["code"]: r for r in body["rows"]}
    assert (float(groups["Hardware"]["cost_issued"]), groups["Hardware"]["items"]) == (600, 1)
    assert float(groups["(No item group)"]["cost_issued"]) == 50
    assert "name" not in {c["key"] for c in body["columns"]}


async def test_turnover_validation_and_empty_stock(ctx):
    client, _company, headers = ctx
    empty = await run(client, headers, "inventory-turnover", **PERIOD)
    assert empty["rows"] == [] and empty["totals"]["overall_turnover"] is None
    for params in ({"top_n": "0"}, {"group_by": "warehouse"}, {"from_date": "2026-07-01", "to_date": "2026-06-01"}):
        r = await client.get(f"{API}/analytics/reports/inventory-turnover", params=params, headers=headers)
        assert r.status_code == 422, (params, r.text)
