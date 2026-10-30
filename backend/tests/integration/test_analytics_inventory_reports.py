"""Integration: inventory & item-profitability analytics reports (hand-calculated expectations)."""

import pytest

from tests.integration.test_module03_05_supply_chain import _make_batch, make_item, make_warehouse

pytestmark = pytest.mark.asyncio

API = "/api/v1"


async def _supplier(client, headers, name="Stock Supplier"):
    return (await client.post(f"{API}/suppliers", json={"supplier_name": name}, headers=headers)).json()


async def _customer(client, headers, name="Stock Customer"):
    r = await client.post(f"{API}/customers", json={"customer_name": name}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


async def _receive(client, headers, supplier_id, wh_id, item_id, qty, rate, date="2026-06-02", batch_no=None):
    line = {"item_id": item_id, "qty": str(qty), "rate": str(rate), "warehouse_id": wh_id}
    if batch_no:
        line["batch_no"] = batch_no
    r = await client.post(
        f"{API}/purchase-receipts",
        json={"supplier_id": supplier_id, "posting_date": date, "items": [line]},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    s = await client.post(f"{API}/purchase-receipts/{r.json()['id']}/submit", headers=headers)
    assert s.status_code == 200, s.text


async def _deliver(client, headers, customer_id, wh_id, item_id, qty, date):
    r = await client.post(
        f"{API}/delivery-notes",
        json={"customer_id": customer_id, "posting_date": date,
              "items": [{"item_id": item_id, "qty": str(qty), "warehouse_id": wh_id}]},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    s = await client.post(f"{API}/delivery-notes/{r.json()['id']}/submit", headers=headers)
    assert s.status_code == 200, s.text


async def _invoice(client, headers, customer_id, posting_date, lines):
    r = await client.post(
        f"{API}/sales-invoices",
        json={"customer_id": customer_id, "posting_date": posting_date, "items": lines},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    s = await client.post(f"{API}/sales-invoices/{r.json()['id']}/submit", headers=headers)
    assert s.status_code == 200, s.text


async def _run(client, headers, report_id, **params):
    r = await client.get(f"{API}/analytics/reports/{report_id}", params=params, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


async def test_inventory_valuation_groups_and_ties_out_to_the_ledger(ctx):
    client, _company, headers = ctx
    wh = await make_warehouse(client, headers, "Main Store")
    a = await make_item(client, headers, "ITEM-A", wh["id"])
    b = await make_item(client, headers, "ITEM-B", wh["id"])
    s = await _supplier(client, headers)
    await _receive(client, headers, s["id"], wh["id"], a["id"], 10, 100)  # 1,000
    await _receive(client, headers, s["id"], wh["id"], b["id"], 5, 200)   # 1,000

    by_group = await _run(client, headers, "inventory-valuation")
    assert [(r["group_name"], r["items"], float(r["stock_value"]), float(r["share_pct"]))
            for r in by_group["rows"]] == [("(No item group)", 2, 2000, 100)]
    t = by_group["totals"]
    assert float(t["stock_value"]) == 2000
    assert float(t["gl_stock_balance"]) == 2000 and float(t["difference"]) == 0  # stock ties to ledger

    by_item = await _run(client, headers, "inventory-valuation", group_by="item")
    assert len(by_item["rows"]) == 2
    assert {float(r["stock_value"]) for r in by_item["rows"]} == {1000}
    assert {float(r["qty"]) for r in by_item["rows"]} == {10, 5}
    assert {float(r["share_pct"]) for r in by_item["rows"]} == {50}

    by_wh = await _run(client, headers, "inventory-valuation", group_by="warehouse")
    assert [(r["group_name"], float(r["stock_value"])) for r in by_wh["rows"]] == [("Main Store", 2000)]

    before = await _run(client, headers, "inventory-valuation", as_of="2026-06-01")  # before any receipt
    assert before["rows"] == [] and float(before["totals"]["stock_value"]) == 0
    assert float(before["totals"]["gl_stock_balance"]) == 0

    r = await client.get(f"{API}/analytics/reports/inventory-valuation", params={"group_by": "x"}, headers=headers)
    assert r.status_code == 422, r.text


async def test_slow_dead_stock_idle_days_and_actions(ctx):
    client, _company, headers = ctx
    wh = await make_warehouse(client, headers, "Main Store")
    old = await make_item(client, headers, "OLD-STOCK", wh["id"])
    moving = await make_item(client, headers, "MOVING-STOCK", wh["id"])
    s = await _supplier(client, headers)
    c = await _customer(client, headers)
    await _receive(client, headers, s["id"], wh["id"], old["id"], 10, 100)      # 1,000, never issued
    await _receive(client, headers, s["id"], wh["id"], moving["id"], 10, 100)   # 1,000
    await _deliver(client, headers, c["id"], wh["id"], moving["id"], 2, "2026-08-15")

    # 30 Sep 2026: OLD idle 120 days (since 2 Jun); MOVING idle 46 days (since 15 Aug)
    body = await _run(client, headers, "slow-dead-stock", as_of="2026-09-30", days=90)
    assert [r["item_code"] for r in body["rows"]] == ["OLD-STOCK"]
    row = body["rows"][0]
    assert row["days_idle"] == 120 and row["last_outflow_date"] is None
    assert float(row["stock_value"]) == 1000 and row["suggested_action"].startswith("Never issued")

    # a year later both are stale: OLD is dead (>=365), MOVING is slow-moving
    later = await _run(client, headers, "slow-dead-stock", as_of="2027-08-01", days=90)
    by_code = {r["item_code"]: r for r in later["rows"]}
    assert by_code["OLD-STOCK"]["days_idle"] == 425
    assert by_code["OLD-STOCK"]["suggested_action"].startswith("Dead stock")
    assert by_code["MOVING-STOCK"]["days_idle"] == 351
    assert by_code["MOVING-STOCK"]["suggested_action"].startswith("Slow-moving")
    assert float(later["totals"]["dead_stock_value"]) == 1000
    assert float(later["totals"]["value_locked"]) == 1800  # MOVING has 8 left at 100, plus OLD 1,000

    r = await client.get(f"{API}/analytics/reports/slow-dead-stock", params={"days": 0}, headers=headers)
    assert r.status_code == 422, r.text


async def test_batch_expiry_buckets_and_item_stock(ctx):
    client, _company, headers = ctx
    wh = await make_warehouse(client, headers, "Main Store")
    item = await make_item(client, headers, "MILK", wh["id"], has_batch_no=True)
    s = await _supplier(client, headers)
    await _make_batch(client, headers, item["id"], "B-OLD", "2026-05-01")
    await _make_batch(client, headers, item["id"], "B-SOON", "2026-06-20")
    await _make_batch(client, headers, item["id"], "B-MID", "2026-07-25")
    await _make_batch(client, headers, item["id"], "B-LATE", "2026-12-01")
    await _make_batch(client, headers, item["id"], "B-NONE")
    await _receive(client, headers, s["id"], wh["id"], item["id"], 10, 5, batch_no="B-SOON")  # stock 10, 50

    body = await _run(client, headers, "batch-expiry", as_of="2026-06-01", days=90)
    assert [(r["batch_no"], r["days_left"], r["status"]) for r in body["rows"]] == [
        ("B-OLD", -31, "Expired"), ("B-SOON", 19, "Within 30 days"), ("B-MID", 54, "Within 60 days"),
    ]
    assert all(float(r["item_stock_qty"]) == 10 and float(r["item_stock_value"]) == 50 for r in body["rows"])
    t = body["totals"]
    assert (t["batches"], t["expired"], t["within_30_days"]) == (3, 1, 1)
    assert float(t["item_stock_value_at_risk"]) == 50  # one item, counted once

    live = await _run(client, headers, "batch-expiry", as_of="2026-06-01", days=90, include_expired="false")
    assert [r["batch_no"] for r in live["rows"]] == ["B-SOON", "B-MID"]


async def test_item_profitability_ranks_flags_and_compares_periods(ctx):
    client, _company, headers = ctx
    wh = await make_warehouse(client, headers, "Main Store")
    p = await make_item(client, headers, "ITEM-P", wh["id"])
    q = await make_item(client, headers, "ITEM-Q", wh["id"])
    s = await _supplier(client, headers)
    c = await _customer(client, headers)
    await _receive(client, headers, s["id"], wh["id"], p["id"], 10, 100)  # cost 100
    await _receive(client, headers, s["id"], wh["id"], q["id"], 10, 200)  # cost 200

    def line(item, qty, rate):
        return {"item_id": item["id"], "item_name": item["item_name"], "qty": qty, "rate": rate}

    # previous period (2 May - 31 May): P sold at 120 (margin 16.67%), Q at 250 (margin 20%)
    await _invoice(client, headers, c["id"], "2026-05-10", [line(p, 1, 120), line(q, 1, 250)])
    # June: P 2 @150 (33.33%), Q 1 @150 (loss), plus a service line with no cost
    await _invoice(client, headers, c["id"], "2026-06-10", [
        line(p, 2, 150), line(q, 1, 150), {"item_name": "Consulting", "qty": 1, "rate": 500},
    ])

    body = await _run(client, headers, "item-profitability", from_date="2026-06-01", to_date="2026-06-30")
    rows = {r["item_name"]: r for r in body["rows"]}
    assert [r["item_name"] for r in body["rows"]] == ["Consulting", "ITEM-P", "ITEM-Q"]  # by gross profit
    assert [r["rank"] for r in body["rows"]] == [1, 2, 3]
    pr = rows["ITEM-P"]
    assert (float(pr["selling"]), float(pr["cogs"]), float(pr["gross_profit"]), float(pr["margin_pct"])) == (
        300, 200, 100, 33.33)
    assert float(pr["previous_margin_pct"]) == 16.67 and float(pr["margin_change"]) == 16.66
    assert pr["flags"] is None
    qr = rows["ITEM-Q"]
    assert float(qr["gross_profit"]) == -50 and float(qr["margin_pct"]) == -33.33
    assert float(qr["margin_change"]) == -53.33
    assert qr["flags"] == "Loss-making, Margin falling"
    cr = rows["Consulting"]
    assert float(cr["margin_pct"]) == 100 and cr["flags"] == "No cost recorded"
    assert cr["previous_margin_pct"] is None
    t = body["totals"]
    assert (float(t["total_sales"]), float(t["total_cost"]), float(t["total_gross_profit"])) == (950, 400, 550)
    assert float(t["overall_margin_pct"]) == 57.89 and t["loss_making_items"] == 1 and t["items"] == 3

    flagged = await _run(client, headers, "item-profitability", from_date="2026-06-01",
                         to_date="2026-06-30", only_flagged="true")
    assert [r["item_name"] for r in flagged["rows"]] == ["Consulting", "ITEM-Q"]

    top1 = await _run(client, headers, "item-profitability", from_date="2026-06-01",
                      to_date="2026-06-30", top_n=1)
    assert len(top1["rows"]) == 1 and top1["totals"]["items"] == 3
