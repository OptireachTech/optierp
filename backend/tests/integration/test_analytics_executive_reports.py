"""Integration: executive analytics reports (Daily Flash) with hand-calculated expectations."""

import pytest

pytestmark = pytest.mark.asyncio

API = "/api/v1"


async def _bank_account_id(client, company, headers):
    r = await client.get(f"{API}/companies/{company['id']}/chart-of-accounts", headers=headers)
    group = next(a for a in r.json() if a["account_name"] == "Bank Accounts")
    r = await client.post(
        f"{API}/accounts",
        json={"account_name": "HDFC Current", "parent_account_id": group["id"], "account_type": "Bank"},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def _invoice(client, headers, customer_id, posting_date, rate):
    r = await client.post(
        f"{API}/sales-invoices",
        json={"customer_id": customer_id, "posting_date": posting_date,
              "items": [{"item_name": "Widget", "qty": 1, "rate": rate}]},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    s = await client.post(f"{API}/sales-invoices/{r.json()['id']}/submit", headers=headers)
    assert s.status_code == 200, s.text


async def _order(client, headers, customer_id, posting_date, rate):
    r = await client.post(
        f"{API}/sales-orders",
        json={"customer_id": customer_id, "posting_date": posting_date, "delivery_date": "2026-07-30",
              "items": [{"item_name": "Custom job", "qty": 1, "rate": rate}]},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    s = await client.post(f"{API}/sales-orders/{r.json()['id']}/submit", headers=headers)
    assert s.status_code == 200, s.text


async def _payment(client, headers, **body):
    r = await client.post(f"{API}/payment-entries", json=body, headers=headers)
    assert r.status_code == 201, r.text
    s = await client.post(f"{API}/payment-entries/{r.json()['id']}/submit", headers=headers)
    assert s.status_code == 200, s.text


async def test_daily_flash_today_yesterday_and_month_to_date(ctx):
    client, company, headers = ctx
    bank = await _bank_account_id(client, company, headers)
    cust = (await client.post(f"{API}/customers", json={"customer_name": "Flash Co"}, headers=headers)).json()
    supp = (await client.post(f"{API}/suppliers", json={"supplier_name": "Flash Supplier"}, headers=headers)).json()

    await _invoice(client, headers, cust["id"], "2026-06-10", 1000)  # today
    await _invoice(client, headers, cust["id"], "2026-06-09", 500)   # yesterday
    await _invoice(client, headers, cust["id"], "2026-06-02", 300)   # earlier this month
    await _invoice(client, headers, cust["id"], "2026-05-31", 9999)  # last month: never counted
    await _order(client, headers, cust["id"], "2026-06-10", 2000)
    await _order(client, headers, cust["id"], "2026-06-05", 700)
    await _payment(client, headers, posting_date="2026-06-10", payment_type="Receive", party_type="Customer",
                   party_id=cust["id"], paid_to_id=bank, paid_amount=400)
    await _payment(client, headers, posting_date="2026-06-10", payment_type="Pay", party_type="Supplier",
                   party_id=supp["id"], paid_from_id=bank, paid_amount=150)

    r = await client.get(f"{API}/analytics/reports/daily-flash", params={"as_of": "2026-06-10"}, headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    by = {row["metric"]: row for row in body["rows"]}

    def triple(metric):
        row = by[metric]
        return (float(row["today"]), float(row["yesterday"]), float(row["month_to_date"]))

    assert triple("Sales booked") == (1000, 500, 1800)
    assert triple("Invoices raised") == (1, 1, 3)
    assert triple("New sales orders") == (1, 0, 2)
    assert triple("Order value booked") == (2000, 0, 2700)
    assert triple("Deliveries made") == (0, 0, 0)
    assert triple("Collections received") == (400, 0, 400)
    assert triple("Payments made") == (150, 0, 150)
    assert triple("Collections less payments") == (250, 0, 250)
    assert by["Invoices raised"]["kind"] == "int" and by["Sales booked"]["kind"] == "money"
    assert body["columns"][1]["type_key"] == "kind"
    assert float(body["totals"]["sales_today"]) == 1000 and float(body["totals"]["collections_today"]) == 400


async def test_daily_flash_on_an_empty_day(ctx):
    client, _company, headers = ctx
    r = await client.get(f"{API}/analytics/reports/daily-flash", params={"as_of": "2026-06-10"}, headers=headers)
    assert r.status_code == 200, r.text
    assert all(float(row["today"]) == 0 and float(row["month_to_date"]) == 0 for row in r.json()["rows"])
