"""Integration: Margin Watch, Stock Reconciliation Variance and Stock Anomalies, with hand-computed numbers."""

import uuid

import pytest

from tests.integration.analytics_flow import _post, stocked_item
from tests.integration.analytics_helpers import API, customer, run, tenant_session
from tests.integration.test_analytics_pricing import _sell
from tests.integration.test_module03_05_supply_chain import make_item

pytestmark = pytest.mark.asyncio

AS_OF = "2026-07-31"


async def _receive(client, headers, wh, item, qty, cost, day):
    await _post(client, headers, "stock-entries", {
        "purpose": "Material Receipt", "posting_date": day, "to_warehouse_id": wh["id"],
        "items": [{"item_id": item["id"], "qty": str(qty), "basic_rate": str(cost)}]})


async def test_margin_watch_flags_low_margins_and_rising_costs(ctx):
    client, _company, headers = ctx
    wh, a = await stocked_item(client, headers, "ITEM-A", 10, 100, day="2026-04-10")
    b = await make_item(client, headers, "ITEM-B", wh["id"])
    c = await make_item(client, headers, "ITEM-C", wh["id"])
    d = await make_item(client, headers, "ITEM-D", wh["id"])
    await _receive(client, headers, wh, b, 10, 90, "2026-04-10")
    await _receive(client, headers, wh, c, 10, 100, "2026-04-10")
    await _receive(client, headers, wh, d, 10, 60, "2026-04-10")
    await _receive(client, headers, wh, a, 10, 160, "2026-06-10")   # A's average cost becomes (1,000 + 1,600) ÷ 20 = 130
    cust = await customer(client, headers, "Asha Traders")
    for item, rate in ((a, 200), (b, 100), (c, 80), (d, 100)):
        await _sell(client, headers, cust["id"], "2026-07-05", item, 1, rate)

    body = await run(client, headers, "margin-watch", as_of=AS_OF)
    got = {r["item_code"]: r for r in body["rows"]}
    f = lambda code, key: None if got[code][key] is None else float(got[code][key])  # noqa: E731
    assert [r["item_code"] for r in body["rows"]] == ["ITEM-C", "ITEM-B", "ITEM-A"]  # lowest margin first; D is fine, not listed
    assert (f("ITEM-C", "margin_pct"), got["ITEM-C"]["flags"]) == (-25, "Selling below cost")
    assert (f("ITEM-B", "margin_pct"), got["ITEM-B"]["flags"], f("ITEM-B", "price_for_target")) == (10, "Below target margin", 112.5)
    # A: cost 100 -> 130 (+30%), margin 50% -> 35% at the same price of 200: down 15 points.
    assert (f("ITEM-A", "cost_before"), f("ITEM-A", "cost_now"), f("ITEM-A", "cost_change_pct")) == (100, 130, 30)
    assert (f("ITEM-A", "margin_before_pct"), f("ITEM-A", "margin_pct"), f("ITEM-A", "margin_change_points")) == (50, 35, -15)
    assert got["ITEM-A"]["flags"] == "Cost rising" and got["ITEM-A"]["price_source"].startswith("Last invoiced")
    assert body["totals"] == {"items_listed": 3, "below_target": 2, "selling_below_cost": 1, "cost_rising": 1}

    everything = await run(client, headers, "margin-watch", as_of=AS_OF, show_all="true")
    assert len(everything["rows"]) == 4 and next(r for r in everything["rows"] if r["item_code"] == "ITEM-D")["flags"] is None
    strict = await run(client, headers, "margin-watch", as_of=AS_OF, target_margin_pct=40)
    assert strict["totals"]["below_target"] == 3  # A (35%) now misses the target too


async def test_stock_reconciliation_variance_by_item(ctx):
    client, _company, headers = ctx
    wh, fast = await stocked_item(client, headers, "FAST", 10, 100, day="2026-06-01")
    slow = await make_item(client, headers, "SLOW", wh["id"])
    await _receive(client, headers, wh, slow, 10, 50, "2026-06-01")

    async def count(item, qty, day, purpose="Stock Reconciliation", **extra):
        await _post(client, headers, "stock-reconciliations", {
            "purpose": purpose, "posting_date": day, "set_warehouse_id": wh["id"],
            "items": [{"item_id": item["id"], "qty": str(qty), **extra}]})

    await count(fast, 8, "2026-06-05")    # 2 short at 100 = 200
    await count(fast, 7, "2026-06-20")    # 1 short at 100 = 100
    await count(slow, 12, "2026-06-10")   # 2 over at 50 = 100
    newbie = await make_item(client, headers, "NEWBIE", wh["id"])
    await count(newbie, 5, "2026-06-15", purpose="Opening Stock", valuation_rate="10")

    body = await run(client, headers, "stock-reconciliation-variance", from_date="2026-06-01", to_date="2026-06-30")
    fast_row, slow_row = body["rows"]
    f = lambda row, key: float(row[key])  # noqa: E731
    assert (fast_row["item_code"], fast_row["counts"], f(fast_row, "system_qty"), f(fast_row, "counted_qty"), f(fast_row, "difference_qty")) == (
        "FAST", 2, 18, 15, -3)
    assert (f(fast_row, "shortage_value"), f(fast_row, "gain_value"), f(fast_row, "net_value"), f(fast_row, "shrinkage_pct")) == (300, 0, -300, 16.67)
    assert (f(slow_row, "difference_qty"), f(slow_row, "gain_value"), f(slow_row, "shortage_value"), f(slow_row, "shrinkage_pct")) == (2, 100, 0, 0)
    t = body["totals"]
    assert (t["reconciliations"], t["items"], float(t["shortage_value"]), float(t["gain_value"]), float(t["net_value"])) == (3, 2, 300, 100, -200)
    assert float(t["shrinkage_pct"]) == 10.71  # 3 short of 28 in the books
    with_opening = await run(client, headers, "stock-reconciliation-variance", include_opening="true",
                             from_date="2026-06-01", to_date="2026-06-30")
    assert (with_opening["totals"]["reconciliations"], float(with_opening["totals"]["gain_value"])) == (4, 150)


async def test_stock_anomalies_negative_balance_no_value_and_rate_swing(ctx):
    client, company, headers = ctx
    from sqlalchemy import update

    from app.models.stock import Bin

    wh, neg = await stocked_item(client, headers, "NEGATIVE", 5, 100, day="2026-06-01")
    zero = await make_item(client, headers, "NOVALUE", wh["id"])
    swing = await make_item(client, headers, "SWINGY", wh["id"])
    steady = await make_item(client, headers, "STEADY", wh["id"])
    for item, cost, day in ((zero, 40, "2026-06-02"), (swing, 100, "2026-06-03"), (swing, 300, "2026-06-12"),
                            (steady, 100, "2026-06-04"), (steady, 120, "2026-06-13")):
        await _receive(client, headers, wh, item, 3, cost, day)
    async with tenant_session(company["id"]) as db:   # the API will not let stock go negative, so set the balances directly
        await db.execute(update(Bin).where(Bin.item_id == uuid.UUID(neg["id"])).values(actual_qty=-3, stock_value=-300))
        await db.execute(update(Bin).where(Bin.item_id == uuid.UUID(zero["id"])).values(valuation_rate=0, stock_value=0))
        await db.commit()

    body = await run(client, headers, "stock-anomalies", from_date="2026-06-01", to_date="2026-06-30")
    got = [(r["severity"], r["issue"], r["item_code"]) for r in body["rows"]]
    assert got == [("High", "Negative stock", "NEGATIVE"), ("Medium", "Stock with no value", "NOVALUE"), ("Low", "Rate swing", "SWINGY")]
    negative, no_value, rate = body["rows"]
    assert (float(negative["qty"]), float(negative["value"]), negative["warehouse"]) == (-3, -300, "Main Store")
    assert float(no_value["qty"]) == 3 and rate["detail"] == "Received at 300.00 after 100.00 (+200%)" and rate["date"] == "2026-06-12"
    assert body["totals"] == {"issues": 3, "negative_stock": 1, "no_value": 1, "rate_swings": 1}  # STEADY's +20% is not flagged
    tight = await run(client, headers, "stock-anomalies", swing_pct=10, from_date="2026-06-01", to_date="2026-06-30")
    assert tight["totals"]["rate_swings"] == 2


async def test_stock_checks_empty_and_validation(ctx):
    client, _company, headers = ctx
    assert (await run(client, headers, "margin-watch", as_of=AS_OF))["rows"] == []
    assert (await run(client, headers, "stock-reconciliation-variance"))["rows"] == []
    assert (await run(client, headers, "stock-anomalies"))["rows"] == []
    for report, params in (("margin-watch", {"target_margin_pct": "100"}), ("margin-watch", {"lookback_days": "0"}),
                           ("margin-watch", {"fall_points": "-1"}), ("stock-reconciliation-variance", {"top_n": "0"}),
                           ("stock-anomalies", {"swing_pct": "0"}),
                           ("stock-reconciliation-variance", {"from_date": "2026-07-01", "to_date": "2026-06-01"})):
        r = await client.get(f"{API}/analytics/reports/{report}", params=params, headers=headers)
        assert r.status_code == 422, (report, params)
