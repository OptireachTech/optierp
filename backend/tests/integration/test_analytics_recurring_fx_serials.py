"""Integration: Subscription MRR, Foreign Currency Exposure and Serial Number Tracking, with hand-computed numbers."""

import uuid
from datetime import date

import pytest

from tests.integration.analytics_helpers import API, add_fiscal_year, customer, run, supplier, tenant_session
from tests.integration.test_module03_05_supply_chain import make_item, make_warehouse
from tests.integration.test_subscription import _item, _plan

pytestmark = pytest.mark.asyncio


async def test_subscription_mrr_new_ended_and_upcoming(ctx):
    from sqlalchemy import update

    from app.models.accounts import Subscription

    client, company, headers = ctx
    await add_fiscal_year(company["id"], "2025-26", date(2025, 4, 1), date(2026, 3, 31))
    item = await _item(client, headers, "AMC")
    basic = await _plan(client, headers, item["id"], "Basic", price="1000")                          # 1,000 a month
    annual = await _plan(client, headers, item["id"], "Annual", interval="Year", price="12000")      # 12,000 a year = 1,000 a month
    quarterly = await _plan(client, headers, item["id"], "Quarterly", count=3, price="3000")         # 3,000 every 3 months = 1,000
    subs = {}
    for key, name, plan, start in (("s1", "Asha Traders", basic, "2026-01-01"), ("s2", "Bala Stores", annual, "2026-06-10"),
                                   ("s3", "Chitra Co", quarterly, "2026-02-01")):
        cust = await customer(client, headers, name)
        r = await client.post(f"{API}/subscriptions", json={"customer_id": cust["id"], "start_date": start,
                                                           "plans": [{"plan_id": plan["id"], "qty": 1}]}, headers=headers)
        assert r.status_code == 201, r.text
        subs[key] = r.json()
    async with tenant_session(company["id"]) as db:
        await db.execute(update(Subscription).where(Subscription.id == uuid.UUID(subs["s1"]["id"])).values(next_invoice_date=date(2026, 7, 15)))
        await db.execute(update(Subscription).where(Subscription.id == uuid.UUID(subs["s2"]["id"])).values(next_invoice_date=date(2026, 9, 10)))
        await db.execute(update(Subscription).where(Subscription.id == uuid.UUID(subs["s3"]["id"])).values(status="Completed", end_date=date(2026, 6, 20)))
        await db.commit()

    body = await run(client, headers, "subscription-mrr", as_of="2026-06-30")
    t = body["totals"]
    assert (float(t["mrr"]), float(t["arr"]), t["active_subscriptions"]) == (2000, 24000, 2)
    assert (float(t["new_mrr"]), float(t["ended_mrr"]), float(t["net_new_mrr"])) == (1000, 1000, 0)   # S2 started and S3 ended in the window
    assert (float(t["billing_in_next_30_days"]), float(t["average_per_subscription"])) == (1000, 1000)
    live = [r for r in body["rows"] if r["counts_in_mrr"]]
    assert sorted(r["customer"] for r in live) == ["Asha Traders", "Bala Stores"] and all(float(r["monthly_value"]) == 1000 for r in live)
    assert body["rows"][-1]["status"] == "Ended" and body["rows"][-1]["next_invoice_date"] is None
    wide = await run(client, headers, "subscription-mrr", as_of="2026-06-30", window_days=200)   # since mid-December: S1 and S3 are new too
    assert float(wide["totals"]["new_mrr"]) == 3000


async def test_fx_exposure_values_open_foreign_invoices_at_the_latest_rate(ctx):
    from app.core.database import async_session_factory
    from app.models.core import CurrencyExchange

    client, _company, headers = ctx
    async with async_session_factory() as db:
        db.add_all([CurrencyExchange(date=date(2026, 5, 1), from_currency="USD", to_currency="INR", exchange_rate=79),
                    CurrencyExchange(date=date(2026, 6, 20), from_currency="USD", to_currency="INR", exchange_rate=83),
                    CurrencyExchange(date=date(2026, 8, 1), from_currency="USD", to_currency="INR", exchange_rate=90)])  # after the date
        await db.commit()
    buyer, vendor = await customer(client, headers, "Foreign Buyer"), await supplier(client, headers, "Euro Vendor")

    async def invoice(path, party_key, party, currency, rate, amount, day):
        r = await client.post(f"{API}/{path}", json={party_key: party["id"], "posting_date": day, "currency": currency,
                                                      "conversion_rate": str(rate), "items": [{"item_name": "Goods", "qty": 1, "rate": amount}]}, headers=headers)
        assert r.status_code == 201, r.text
        assert (await client.post(f"{API}/{path}/{r.json()['id']}/submit", headers=headers)).status_code == 200

    await invoice("sales-invoices", "customer_id", buyer, "USD", 80, 100, "2026-06-10")     # booked 8,000
    await invoice("sales-invoices", "customer_id", buyer, "USD", 82, 200, "2026-06-12")     # booked 16,400
    await invoice("purchase-invoices", "supplier_id", vendor, "EUR", 90, 50, "2026-06-15")  # booked 4,500; no EUR rate in the list

    body = await run(client, headers, "fx-exposure", as_of="2026-06-30")
    usd, eur = body["rows"]
    f = lambda row, key: None if row[key] is None else float(row[key])  # noqa: E731
    assert (usd["currency"], usd["side"], usd["invoices"], f(usd, "foreign_amount"), f(usd, "booked_value")) == ("USD", "Receivable", 2, 300, 24400)
    assert (f(usd, "booked_rate"), f(usd, "current_rate"), usd["rate_date"]) == (81.33, 83, "2026-06-20")   # the 1 Aug rate is ignored
    assert (f(usd, "current_value"), f(usd, "unrealised_gain_loss")) == (24900, 500)
    assert (eur["currency"], eur["side"], f(eur, "foreign_amount"), f(eur, "booked_value")) == ("EUR", "Payable", 50, 4500)
    assert eur["current_rate"] is None and eur["unrealised_gain_loss"] is None and eur["note"].startswith("No exchange rate")
    t = body["totals"]
    assert (t["currencies"], t["open_invoices"], float(t["unrealised_gain_loss"]), t["rows_without_rate"], t["company_currency"]) == (2, 3, 500, 1, "INR")
    assert (float(t["net_exposure_usd"]), float(t["net_exposure_eur"])) == (300, -50)
    assert (await run(client, headers, "fx-exposure", as_of="2026-06-01"))["rows"] == []   # nothing had been invoiced yet


async def test_serial_number_tracking_and_warranty(ctx):
    from app.models.stock import SerialNo

    client, company, headers = ctx
    wh = await make_warehouse(client, headers, "Main Store")
    tv = await make_item(client, headers, "TV", wh["id"], has_serial_no=True)
    lap = await make_item(client, headers, "LAPTOP", wh["id"], has_serial_no=True)
    async with tenant_session(company["id"]) as db:
        for serial, item, status, warranty in (
            ("TV-1", tv, "In Stock", date(2026, 12, 31)), ("TV-2", tv, "In Stock", date(2026, 7, 15)),
            ("TV-3", tv, "Delivered", date(2026, 5, 1)), ("LP-1", lap, "In Stock", None),
        ):
            db.add(SerialNo(company_id=uuid.UUID(company["id"]), serial_no=serial, item_id=uuid.UUID(item["id"]),
                            warehouse_id=uuid.UUID(wh["id"]) if status == "In Stock" else None, status=status, warranty_expiry=warranty))
        await db.commit()

    body = await run(client, headers, "serial-number-tracking", as_of="2026-06-30")
    got = [(r["serial_no"], r["status"], r["warranty"], r["days_to_expiry"]) for r in body["rows"]]
    assert got == [("LP-1", "In Stock", "No warranty recorded", None), ("TV-1", "In Stock", "In warranty", 184),
                   ("TV-2", "In Stock", "Expires within 60 days", 15), ("TV-3", "Delivered", "Warranty expired", -60)]
    assert body["rows"][1]["warehouse"] == "Main Store" and body["rows"][3]["warehouse"] is None
    t = body["totals"]
    assert (t["serials"], t["warranty_expired"], t["warranty_expiring"], t["status_in_stock"], t["status_delivered"]) == (4, 1, 1, 3, 1)
    only = await run(client, headers, "serial-number-tracking", as_of="2026-06-30", status="Delivered")
    assert [r["serial_no"] for r in only["rows"]] == ["TV-3"]
    wide = await run(client, headers, "serial-number-tracking", as_of="2026-06-30", warranty_days=365)
    assert wide["totals"]["warranty_expiring"] == 2   # TV-1 (31 Dec) now falls inside the window


async def test_recurring_fx_serial_reports_empty_and_validation(ctx):
    client, _company, headers = ctx
    assert (await run(client, headers, "subscription-mrr", as_of="2026-06-30"))["rows"] == []
    assert (await run(client, headers, "fx-exposure", as_of="2026-06-30"))["rows"] == []
    assert (await run(client, headers, "serial-number-tracking"))["rows"] == []
    for report, params in (("subscription-mrr", {"window_days": "0"}), ("serial-number-tracking", {"warranty_days": "0"})):
        r = await client.get(f"{API}/analytics/reports/{report}", params=params, headers=headers)
        assert r.status_code == 422, (report, params)
