"""Integration: sales & customer analytics reports (hand-calculated expectations)."""

import pytest

pytestmark = pytest.mark.asyncio

API = "/api/v1"


async def _customer(client, headers, name, **extra):
    r = await client.post(f"{API}/customers", json={"customer_name": name, **extra}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


async def _invoice(client, headers, customer_id, posting_date, rate, *, submit=True):
    r = await client.post(
        f"{API}/sales-invoices",
        json={"customer_id": customer_id, "posting_date": posting_date,
              "items": [{"item_name": "Widget", "qty": 1, "rate": rate}]},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    inv = r.json()
    if submit:
        s = await client.post(f"{API}/sales-invoices/{inv['id']}/submit", headers=headers)
        assert s.status_code == 200, s.text
    return inv


async def _order(client, headers, customer_id, posting_date, delivery_date, rate):
    r = await client.post(
        f"{API}/sales-orders",
        json={"customer_id": customer_id, "posting_date": posting_date, "delivery_date": delivery_date,
              "items": [{"item_name": "Custom job", "qty": 1, "rate": rate}]},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    so = r.json()
    s = await client.post(f"{API}/sales-orders/{so['id']}/submit", headers=headers)
    assert s.status_code == 200, s.text
    return so


async def _run(client, headers, report_id, **params):
    r = await client.get(f"{API}/analytics/reports/{report_id}", params=params, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


async def test_sales_trend_months_growth_and_moving_average(ctx):
    client, _company, headers = ctx
    c = await _customer(client, headers, "Trend Co")
    await _invoice(client, headers, c["id"], "2026-04-10", 1000)
    await _invoice(client, headers, c["id"], "2026-05-10", 2000)
    await _invoice(client, headers, c["id"], "2026-05-20", 500)
    await _invoice(client, headers, c["id"], "2026-06-05", 900, submit=False)  # draft: ignored

    body = await _run(client, headers, "sales-trend",
                      from_date="2026-04-01", to_date="2026-06-30", window=2)
    rows = {r["month"]: r for r in body["rows"]}
    assert list(rows) == ["2026-04-01", "2026-05-01", "2026-06-01"]
    assert [float(rows[m]["net_sales"]) for m in rows] == [1000, 2500, 0]
    assert [rows[m]["invoices"] for m in rows] == [1, 2, 0]
    # growth: April has no March to compare with; May is +150%; June (no sales) is -100%
    assert rows["2026-04-01"]["mom_change_pct"] is None
    assert float(rows["2026-05-01"]["mom_change_pct"]) == 150
    assert float(rows["2026-06-01"]["mom_change_pct"]) == -100
    # 2-month average: (Mar 0 + Apr 1000)/2, (1000+2500)/2, (2500+0)/2
    assert [float(rows[m]["moving_average"]) for m in rows] == [500, 1750, 1250]
    assert float(body["totals"]["total_net_sales"]) == 3500
    assert body["chart"]["kind"] == "line"


async def test_sales_trend_rejects_bad_window(ctx):
    client, _company, headers = ctx
    r = await client.get(f"{API}/analytics/reports/sales-trend", params={"window": 0}, headers=headers)
    assert r.status_code == 422, r.text
    r = await client.get(
        f"{API}/analytics/reports/sales-trend",
        params={"from_date": "2026-06-01", "to_date": "2026-05-01"}, headers=headers,
    )
    assert r.status_code == 422, r.text


async def test_top_customers_pareto_classes_and_concentration(ctx):
    client, _company, headers = ctx
    big = await _customer(client, headers, "Big")
    mid = await _customer(client, headers, "Mid")
    small = await _customer(client, headers, "Small")
    await _invoice(client, headers, big["id"], "2026-06-10", 8000)
    await _invoice(client, headers, mid["id"], "2026-06-11", 1500)
    await _invoice(client, headers, small["id"], "2026-06-12", 500)

    body = await _run(client, headers, "top-customers", from_date="2026-06-01", to_date="2026-06-30")
    rows = body["rows"]
    assert [r["customer_name"] for r in rows] == ["Big", "Mid", "Small"]
    assert [float(r["share_pct"]) for r in rows] == [80, 15, 5]
    assert [float(r["cumulative_pct"]) for r in rows] == [80, 95, 100]
    assert [r["abc_class"] for r in rows] == ["A", "B", "C"]
    t = body["totals"]
    assert float(t["total_net_sales"]) == 10000 and t["customers"] == 3
    assert float(t["top_1_share"]) == 80 and float(t["top_5_share"]) == 100
    assert float(t["hhi"]) == 6650  # 80² + 15² + 5²

    top1 = await _run(client, headers, "top-customers",
                      from_date="2026-06-01", to_date="2026-06-30", top_n=1)
    assert len(top1["rows"]) == 1 and top1["totals"]["customers"] == 3


async def test_credit_limit_utilisation_counts_unpaid_invoices_and_unbilled_orders(ctx):
    client, _company, headers = ctx
    over = await _customer(client, headers, "Over Co", credit_limit=5000)
    near = await _customer(client, headers, "Near Co", credit_limit=10000)
    await _customer(client, headers, "No Limit Co")
    await _invoice(client, headers, over["id"], "2026-06-10", 3000)
    await _order(client, headers, over["id"], "2026-06-11", "2026-07-01", 4000)
    await _invoice(client, headers, near["id"], "2026-06-10", 8500)

    body = await _run(client, headers, "credit-limit-utilisation")
    rows = {r["customer_name"]: r for r in body["rows"]}
    assert set(rows) == {"Over Co", "Near Co"}
    o = rows["Over Co"]
    assert float(o["outstanding"]) == 3000 and float(o["unbilled_orders"]) == 4000
    assert float(o["exposure"]) == 7000 and float(o["utilisation_pct"]) == 140
    assert float(o["available"]) == -2000 and o["status"] == "Over limit"
    n = rows["Near Co"]
    assert float(n["utilisation_pct"]) == 85 and n["status"] == "Near limit"
    assert [r["customer_name"] for r in body["rows"]] == ["Over Co", "Near Co"]  # most used first
    assert body["totals"]["over_limit"] == 1 and body["totals"]["near_limit"] == 1
    assert any("1 active customer(s) have no credit limit" in note for note in body["notes"])

    only_over = await _run(client, headers, "credit-limit-utilisation", min_utilisation_pct=100)
    assert [r["customer_name"] for r in only_over["rows"]] == ["Over Co"]


async def test_open_sales_orders_flags_late_orders(ctx):
    client, _company, headers = ctx
    c = await _customer(client, headers, "Backlog Co")
    await _order(client, headers, c["id"], "2026-06-20", "2026-07-10", 10000)  # due, undelivered
    await _order(client, headers, c["id"], "2026-06-21", "2026-12-01", 2000)  # not due yet

    body = await _run(client, headers, "open-sales-orders", as_of="2026-08-01")
    rows = body["rows"]
    assert [float(r["order_value"]) for r in rows] == [10000, 2000]  # soonest due first
    assert [r["days_late"] for r in rows] == [22, 0]
    t = body["totals"]
    assert t["open_orders"] == 2 and t["late_orders"] == 1
    assert float(t["still_to_bill"]) == 12000 and float(t["late_value_to_deliver"]) == 10000

    late = await _run(client, headers, "open-sales-orders", as_of="2026-08-01", only_late="true")
    assert len(late["rows"]) == 1 and float(late["rows"][0]["order_value"]) == 10000
