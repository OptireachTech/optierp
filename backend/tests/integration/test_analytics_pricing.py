"""Integration: Discount & Price Realisation, with hand-computed numbers for Q2 2026."""

import pytest

from tests.integration.analytics_helpers import API, customer, run, sales_invoice
from tests.integration.test_analytics_trade_analysis import _group, _item

pytestmark = pytest.mark.asyncio

Q2 = {"from_date": "2026-07-01", "to_date": "2026-09-30"}


async def _sell(client, headers, customer_id, day, item, qty, list_rate, discount_pct=0, **extra):
    r = await client.post(
        f"{API}/sales-invoices",
        json={"customer_id": customer_id, "posting_date": day, **extra,
              "items": [{"item_id": item["id"], "item_name": item["item_name"], "qty": qty, "rate": list_rate,
                         "price_list_rate": list_rate, "discount_percentage": discount_pct}]},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    assert (await client.post(f"{API}/sales-invoices/{r.json()['id']}/submit", headers=headers)).status_code == 200
    return r.json()


async def _book(ctx):
    client, _company, headers = ctx
    asha = await customer(client, headers, "Asha Traders")
    bala = await customer(client, headers, "Bala Stores")
    chitra = await customer(client, headers, "Chitra Co")
    hardware = await _group(client, headers, "Hardware")
    gear, dial = await _item(client, headers, "GEAR", hardware["id"]), await _item(client, headers, "DIAL", hardware["id"])
    big = await _sell(client, headers, asha["id"], "2026-07-10", gear, 2, 2000, 10)   # list 4,000, charged 3,600
    await _sell(client, headers, asha["id"], "2026-07-12", dial, 1, 1000)             # no discount
    await _sell(client, headers, bala["id"], "2026-08-05", gear, 1, 2000, 25)         # list 2,000, charged 1,500
    await sales_invoice(client, headers, chitra["id"], "2026-08-09", 700, item_name="Custom job")  # no list price
    await _sell(client, headers, asha["id"], "2026-08-20", gear, 1, 500, 0, is_return=True, return_against_id=big["id"])
    await _sell(client, headers, asha["id"], "2026-06-15", gear, 1, 2000, 50)         # before the period


async def test_discount_and_price_realisation_by_customer(ctx):
    client, _company, headers = ctx
    await _book(ctx)
    body = await run(client, headers, "discount-realisation", **Q2)

    assert [r["name"] for r in body["rows"]] == ["Bala Stores", "Asha Traders", "Chitra Co"]  # most discount first
    bala, asha, chitra = body["rows"]
    assert (float(bala["list_value"]), float(bala["charged"]), float(bala["discount"])) == (2000, 1500, 500)
    assert (float(bala["discount_pct"]), float(bala["realisation_pct"]), bala["discounted_lines"]) == (25, 75, 1)
    # Asha: 4,000 + 1,000 at list, 3,600 + 1,000 charged. The credit note and the June sale are not counted.
    assert (float(asha["list_value"]), float(asha["charged"]), float(asha["discount"])) == (5000, 4600, 400)
    assert (float(asha["discount_pct"]), float(asha["realisation_pct"]), asha["discounted_lines"]) == (8, 92, 1)
    assert (float(chitra["list_value"]), float(chitra["discount"]), chitra["discounted_lines"]) == (700, 0, 0)
    t = body["totals"]
    assert (float(t["list_value"]), float(t["charged"]), float(t["discount"])) == (7700, 6800, 900)
    assert (float(t["discount_pct"]), float(t["realisation_pct"]), t["members"]) == (11.69, 88.31, 3)


async def test_discount_by_item_and_month(ctx):
    client, _company, headers = ctx
    await _book(ctx)
    items = {r["name"]: r for r in (await run(client, headers, "discount-realisation", group_by="item", **Q2))["rows"]}
    assert (float(items["GEAR"]["list_value"]), float(items["GEAR"]["discount"]), float(items["GEAR"]["discount_pct"])) == (
        6000, 900, 15)
    assert float(items["DIAL"]["discount"]) == 0 and float(items["Custom job"]["list_value"]) == 700
    months = {r["name"]: r for r in (await run(client, headers, "discount-realisation", group_by="month", **Q2))["rows"]}
    assert float(months["2026-07"]["discount"]) == 400 and float(months["2026-08"]["discount"]) == 500


async def test_discount_realisation_empty_and_validation(ctx):
    client, _company, headers = ctx
    empty = await run(client, headers, "discount-realisation", **Q2)
    assert empty["rows"] == [] and empty["totals"]["discount_pct"] is None
    for params in ({"top_n": "0"}, {"group_by": "supplier"}, {"from_date": "2026-09-30", "to_date": "2026-07-01"}):
        r = await client.get(f"{API}/analytics/reports/discount-realisation", params=params, headers=headers)
        assert r.status_code == 422, (params, r.text)
