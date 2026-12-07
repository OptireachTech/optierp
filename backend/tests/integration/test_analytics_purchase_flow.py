"""Integration: Supplier Delivery Performance, Goods Received Not Billed and Purchase Price Variance (June 2026).

PO1 Iron Co (10 STEEL at 120, ordered 2 Jun, promised 9 Jun): 6 received 8 Jun (on time, billed), 4 received 12 Jun
(3 days late, not billed). PO2 Wood Co (5 BOARD at 200, ordered 5 Jun, promised 10 Jun): received 15 Jun (5 days late), not billed."""

import pytest

from tests.integration.analytics_flow import purchase_bill, purchase_order, purchase_receipt
from tests.integration.analytics_helpers import API, run, supplier
from tests.integration.test_module03_05_supply_chain import make_item

pytestmark = pytest.mark.asyncio

JUNE = {"from_date": "2026-06-01", "to_date": "2026-06-30"}


async def _setup(ctx):
    client, _company, headers = ctx
    from tests.integration.test_module03_05_supply_chain import make_warehouse

    wh = await make_warehouse(client, headers, "Main Store")
    steel = await make_item(client, headers, "STEEL", wh["id"], lead_time_days=7)
    board = await make_item(client, headers, "BOARD", wh["id"])
    iron, wood = await supplier(client, headers, "Iron Co"), await supplier(client, headers, "Wood Co")

    po1 = await purchase_order(client, headers, iron["id"], steel, wh, 10, 120, "2026-06-02", "2026-06-09")
    r1 = await purchase_receipt(client, headers, iron["id"], steel, po1, 6, "2026-06-08")
    await purchase_bill(client, headers, iron["id"], steel, 6, 120, "2026-06-10", receipt=r1, po=po1)
    await purchase_receipt(client, headers, iron["id"], steel, po1, 4, "2026-06-12")
    po2 = await purchase_order(client, headers, wood["id"], board, wh, 5, 200, "2026-06-05", "2026-06-10")
    await purchase_receipt(client, headers, wood["id"], board, po2, 5, "2026-06-15")
    return client, headers, wh, steel, board, iron, wood


async def test_supplier_delivery_performance_by_supplier_and_item(ctx):
    client, headers, *_ = await _setup(ctx)
    body = await run(client, headers, "supplier-delivery-performance", **JUNE)

    wood, iron = body["rows"]  # least punctual first
    assert (wood["name"], wood["lines"], wood["on_time"], wood["late"], float(wood["on_time_pct"])) == ("Wood Co", 1, 0, 1, 0)
    assert (float(wood["avg_days_late"]), wood["worst_days_late"], float(wood["avg_lead_days"])) == (5, 5, 10)  # 5 Jun -> 15 Jun
    assert (iron["name"], iron["lines"], iron["on_time"], float(iron["on_time_pct"])) == ("Iron Co", 2, 1, 50)
    assert (float(iron["avg_days_late"]), iron["worst_days_late"], float(iron["avg_lead_days"])) == (3, 3, 8)  # (6 + 10) ÷ 2
    t = body["totals"]
    assert (t["receipt_lines"], t["on_time"], t["late"], float(t["on_time_pct"])) == (3, 1, 2, 33.33)

    by_item = {r["name"]: r for r in (await run(client, headers, "supplier-delivery-performance", group_by="item", **JUNE))["rows"]}
    assert (by_item["STEEL"]["lines"], float(by_item["STEEL"]["on_time_pct"]), by_item["STEEL"]["item_lead_time"]) == (2, 50, 7)
    assert (float(by_item["BOARD"]["on_time_pct"]), by_item["BOARD"]["item_lead_time"]) == (0, None)


async def test_goods_received_not_billed_and_its_mirror(ctx):
    client, headers, wh, steel, board, iron, wood = await _setup(ctx)
    body = await run(client, headers, "goods-received-not-billed", as_of="2026-06-30")
    steel_row, board_row = body["rows"]  # oldest receipt first
    assert (steel_row["item"], float(steel_row["received_qty"]), float(steel_row["billed_qty"]), float(steel_row["unbilled_qty"])) == (
        "STEEL", 4, 0, 4)
    assert (float(steel_row["rate"]), float(steel_row["unbilled_value"]), steel_row["age_days"]) == (120, 480, 18)
    assert (board_row["supplier"], float(board_row["unbilled_value"]), board_row["age_days"]) == ("Wood Co", 1000, 15)
    t = body["totals"]
    assert (t["lines"], float(t["unbilled_value"]), float(t["older_than_30_days"]), t["oldest_days"]) == (2, 1480, 0, 18)
    late = await run(client, headers, "goods-received-not-billed", as_of="2026-07-20")
    assert float(late["totals"]["older_than_30_days"]) == 1480
    early = await run(client, headers, "goods-received-not-billed", as_of="2026-06-09")
    assert [(r["item"], float(r["unbilled_qty"])) for r in early["rows"]] == []  # receipt 1 is billed; the others came later

    # An invoice for stock with no receipt linked is billed-not-received.
    await purchase_bill(client, headers, wood["id"], board, 2, 200, "2026-06-20")
    mirror = await run(client, headers, "goods-received-not-billed", view="billed_not_received", as_of="2026-06-30")
    [row] = mirror["rows"]
    assert (row["supplier"], row["item"], float(row["qty"]), float(row["amount"]), row["age_days"]) == ("Wood Co", "BOARD", 2, 400, 10)
    assert (mirror["totals"]["lines"], float(mirror["totals"]["billed_value"])) == (1, 400)  # the receipt-linked bill is not listed


async def test_purchase_price_variance_across_suppliers_and_time(ctx):
    client, _company, headers = ctx
    from tests.integration.test_module03_05_supply_chain import make_warehouse

    wh = await make_warehouse(client, headers, "Main Store")
    steel, board = await make_item(client, headers, "STEEL", wh["id"]), await make_item(client, headers, "BOARD", wh["id"])
    iron, wood = await supplier(client, headers, "Iron Co"), await supplier(client, headers, "Wood Co")
    await purchase_bill(client, headers, iron["id"], steel, 10, 100, "2026-06-03")
    await purchase_bill(client, headers, wood["id"], steel, 10, 120, "2026-06-10")
    await purchase_bill(client, headers, iron["id"], steel, 5, 110, "2026-06-20")
    await purchase_bill(client, headers, wood["id"], board, 4, 200, "2026-06-12")

    body = await run(client, headers, "purchase-price-variance", **JUNE)
    steel_row, board_row = body["rows"]  # biggest saving first
    f = lambda row, key: float(row[key])  # noqa: E731
    assert (steel_row["item_code"], steel_row["suppliers"], steel_row["purchases"], f(steel_row, "qty")) == ("STEEL", 2, 3, 25)
    assert (f(steel_row, "lowest_rate"), steel_row["lowest_supplier"], f(steel_row, "highest_rate"), steel_row["highest_supplier"]) == (
        100, "Iron Co", 120, "Wood Co")
    assert (f(steel_row, "average_rate"), f(steel_row, "latest_rate"), steel_row["latest_date"]) == (110, 110, "2026-06-20")
    assert (f(steel_row, "spread_pct"), f(steel_row, "latest_vs_average_pct"), f(steel_row, "potential_saving")) == (20, 0, 250)
    assert (f(board_row, "spread_pct"), f(board_row, "potential_saving"), board_row["suppliers"]) == (0, 0, 1)
    t = body["totals"]
    assert (t["items"], float(t["spend"]), float(t["potential_saving"]), float(t["potential_saving_pct"])) == (2, 3550, 250, 7.04)


async def test_purchase_flow_reports_empty_and_validation(ctx):
    client, _company, headers = ctx
    for report in ("supplier-delivery-performance", "purchase-price-variance"):
        assert (await run(client, headers, report, **JUNE))["rows"] == []
        r = await client.get(f"{API}/analytics/reports/{report}", params={"from_date": "2026-07-01", "to_date": "2026-06-01"}, headers=headers)
        assert r.status_code == 422, report
    empty = await run(client, headers, "goods-received-not-billed", as_of="2026-06-30")
    assert empty["rows"] == [] and empty["totals"]["oldest_days"] is None
    for report, params in (("supplier-delivery-performance", {"group_by": "weather"}),
                           ("goods-received-not-billed", {"view": "weather"}), ("purchase-price-variance", {"top_n": "0"})):
        r = await client.get(f"{API}/analytics/reports/{report}", params=params, headers=headers)
        assert r.status_code == 422, report
