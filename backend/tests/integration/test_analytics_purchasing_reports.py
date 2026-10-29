"""Integration: purchasing & supplier analytics reports (hand-calculated expectations)."""

import pytest

pytestmark = pytest.mark.asyncio

API = "/api/v1"


async def _supplier(client, headers, name):
    r = await client.post(f"{API}/suppliers", json={"supplier_name": name}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


async def _order(client, headers, supplier_id, posting_date, schedule_date, rate):
    r = await client.post(
        f"{API}/purchase-orders",
        json={"supplier_id": supplier_id, "posting_date": posting_date, "schedule_date": schedule_date,
              "items": [{"item_name": "Raw material", "qty": 1, "rate": rate}]},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    po = r.json()
    s = await client.post(f"{API}/purchase-orders/{po['id']}/submit", headers=headers)
    assert s.status_code == 200, s.text
    return po


async def _bill(client, headers, supplier_id, due_date, rate, *, submit=True):
    r = await client.post(
        f"{API}/purchase-invoices",
        json={"supplier_id": supplier_id, "posting_date": "2026-07-01", "due_date": due_date,
              "items": [{"item_name": "Raw material", "qty": 1, "rate": rate}]},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    inv = r.json()
    if submit:
        s = await client.post(f"{API}/purchase-invoices/{inv['id']}/submit", headers=headers)
        assert s.status_code == 200, s.text
    return inv


async def _run(client, headers, report_id, **params):
    r = await client.get(f"{API}/analytics/reports/{report_id}", params=params, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


async def test_open_purchase_orders_flags_overdue_receipts(ctx):
    client, _company, headers = ctx
    s = await _supplier(client, headers, "Steel Supplier")
    await _order(client, headers, s["id"], "2026-06-20", "2026-07-10", 5000)  # expected, not received
    await _order(client, headers, s["id"], "2026-06-21", "2026-12-01", 1200)  # not due yet

    body = await _run(client, headers, "open-purchase-orders", as_of="2026-08-01")
    rows = body["rows"]
    assert [float(r["order_value"]) for r in rows] == [5000, 1200]  # soonest expected first
    assert [r["days_overdue"] for r in rows] == [22, 0]
    t = body["totals"]
    assert t["open_orders"] == 2 and t["overdue_orders"] == 1
    assert float(t["still_to_receive"]) == 6200 and float(t["overdue_value_to_receive"]) == 5000

    late = await _run(client, headers, "open-purchase-orders", as_of="2026-08-01", only_overdue="true")
    assert len(late["rows"]) == 1 and float(late["rows"][0]["order_value"]) == 5000


async def test_payables_due_schedule_groups_by_week(ctx):
    client, _company, headers = ctx
    s = await _supplier(client, headers, "Packaging Supplier")
    await _bill(client, headers, s["id"], "2026-07-20", 1000)  # overdue
    await _bill(client, headers, s["id"], "2026-08-01", 2000)  # today -> this week
    await _bill(client, headers, s["id"], "2026-08-07", 300)   # day 6 -> still this week
    await _bill(client, headers, s["id"], "2026-08-08", 400)   # day 7 -> week 2
    await _bill(client, headers, s["id"], "2026-09-30", 500)   # beyond 4 weeks -> later
    await _bill(client, headers, s["id"], "2026-08-02", 9999, submit=False)  # draft: ignored

    body = await _run(client, headers, "payables-due-schedule", as_of="2026-08-01", weeks=4)
    by_bucket = {r["bucket"]: r for r in body["rows"]}
    assert list(by_bucket) == ["Overdue", "Due this week", "Week 2", "Week 3", "Week 4", "Later"]
    assert float(by_bucket["Overdue"]["amount"]) == 1000 and by_bucket["Overdue"]["invoices"] == 1
    assert float(by_bucket["Due this week"]["amount"]) == 2300 and by_bucket["Due this week"]["invoices"] == 2
    assert float(by_bucket["Week 2"]["amount"]) == 400
    assert float(by_bucket["Week 3"]["amount"]) == 0 and float(by_bucket["Week 4"]["amount"]) == 0
    assert float(by_bucket["Later"]["amount"]) == 500
    t = body["totals"]
    assert float(t["total_payable"]) == 4200
    assert float(t["overdue"]) == 1000 and float(t["due_this_week"]) == 2300
    assert float(t["due_next_4_weeks"]) == 2700


async def test_payables_due_schedule_rejects_bad_weeks(ctx):
    client, _company, headers = ctx
    r = await client.get(f"{API}/analytics/reports/payables-due-schedule", params={"weeks": 0}, headers=headers)
    assert r.status_code == 422, r.text
