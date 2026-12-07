"""Integration: Quotation Funnel, Campaign Performance, Order-to-Cash Cycle and On-Time Delivery (June 2026).

Asha: Q1 (4,000, Diwali, valid to 30 Jun) -> SO1 on 3 Jun, promised 4 Jun, delivered 5 Jun, invoiced 6 Jun, paid 20 Jun;
      Q4 (2,400, Web) -> SO2 on 14 Jun, promised 20 Jun, delivered 18 Jun, not invoiced.
Bala: Q2 (8,000, Diwali, valid to 20 Jun) never ordered; Q3 (1,600, no campaign, valid to 31 Jul) still open;
      SO3 (800, no quotation) on 8 Jun, promised and delivered 12 Jun."""

import pytest

from tests.integration.analytics_flow import (
    campaign, delivery_note, invoice_for, quotation, sales_order, stocked_item,
)
from tests.integration.analytics_helpers import API, bank_account, customer, run, settle

pytestmark = pytest.mark.asyncio

JUNE = {"from_date": "2026-06-01", "to_date": "2026-06-30"}


async def _book(ctx):
    client, company, headers = ctx
    wh, item = await stocked_item(client, headers, "GADGET", 100, 300)
    asha, bala = await customer(client, headers, "Asha Traders"), await customer(client, headers, "Bala Stores")
    diwali, web = await campaign(client, headers, "Diwali Push"), await campaign(client, headers, "Web")
    bank = await bank_account(client, company, headers)

    q1 = await quotation(client, headers, asha["id"], item, 5, "2026-06-01", valid_till="2026-06-30", campaign_id=diwali["id"])
    await quotation(client, headers, bala["id"], item, 10, "2026-06-02", valid_till="2026-06-20", campaign_id=diwali["id"])
    await quotation(client, headers, bala["id"], item, 2, "2026-06-10", valid_till="2026-07-31")
    q4 = await quotation(client, headers, asha["id"], item, 3, "2026-06-12", campaign_id=web["id"])

    so1 = await sales_order(client, headers, asha["id"], item, wh, 5, "2026-06-03", "2026-06-04", quote=q1, campaign_id=diwali["id"])
    dn1 = await delivery_note(client, headers, asha["id"], item, so1, 5, "2026-06-05")
    si1 = await invoice_for(client, headers, asha["id"], item, so1, dn1, 5, "2026-06-06")
    await settle(client, headers, bank, si1, "2026-06-20", 4000)

    so2 = await sales_order(client, headers, asha["id"], item, wh, 3, "2026-06-14", "2026-06-20", quote=q4, campaign_id=web["id"])
    await delivery_note(client, headers, asha["id"], item, so2, 3, "2026-06-18")

    so3 = await sales_order(client, headers, bala["id"], item, wh, 1, "2026-06-08", "2026-06-12")
    await delivery_note(client, headers, bala["id"], item, so3, 1, "2026-06-12")
    return so1, so2, so3


async def test_quotation_funnel_by_stage(ctx):
    client, _company, headers = ctx
    await _book(ctx)
    body = await run(client, headers, "quotation-funnel", as_of="2026-06-30", **JUNE)

    rows = {r["stage"]: r for r in body["rows"]}
    f = lambda stage, key: float(rows[stage][key])  # noqa: E731
    assert (f("Quotations raised", "count"), f("Quotations raised", "value")) == (4, 16000)
    assert (f("Turned into a sales order", "count"), f("Turned into a sales order", "value"),
            f("Turned into a sales order", "count_pct"), f("Turned into a sales order", "value_pct")) == (2, 6400, 50, 40)
    assert f("Delivered in full", "count") == 2 and f("Invoiced in full", "count") == 1
    assert (f("Invoiced in full", "value"), f("Invoiced in full", "count_pct")) == (4000, 25)
    assert (f("Still open (not yet decided)", "count"), f("Still open (not yet decided)", "value")) == (1, 1600)
    assert (f("Lost (expired without an order)", "count"), f("Lost (expired without an order)", "value")) == (1, 8000)
    t = body["totals"]
    assert (t["quotations"], float(t["quoted_value"]), t["orders"], float(t["value_won"])) == (4, 16000, 2, 6400)
    assert (float(t["conversion_pct"]), float(t["value_conversion_pct"]), t["still_open"], t["lost"]) == (50, 40, 1, 1)


async def test_quotation_funnel_by_campaign_and_customer(ctx):
    client, _company, headers = ctx
    await _book(ctx)
    by_campaign = await run(client, headers, "quotation-funnel", group_by="campaign", as_of="2026-06-30", **JUNE)
    diwali, web, none = by_campaign["rows"]  # biggest quoted value first
    assert (diwali["name"], diwali["quotations"], float(diwali["quoted_value"]), diwali["orders"], float(diwali["ordered_value"])) == (
        "Diwali Push", 2, 12000, 1, 4000)
    assert (float(diwali["conversion_pct"]), float(diwali["value_conversion_pct"]), diwali["lost"]) == (50, 33.33, 1)
    assert (web["name"], float(web["conversion_pct"]), float(web["value_conversion_pct"])) == ("Web", 100, 100)
    assert (none["name"], none["still_open"], none["orders"]) == ("(No campaign)", 1, 0)
    by_customer = {r["name"]: r for r in (await run(client, headers, "quotation-funnel", group_by="customer",
                                                    as_of="2026-06-30", **JUNE))["rows"]}
    assert (by_customer["Asha Traders"]["orders"], float(by_customer["Asha Traders"]["conversion_pct"])) == (2, 100)
    assert (by_customer["Bala Stores"]["orders"], by_customer["Bala Stores"]["lost"], by_customer["Bala Stores"]["still_open"]) == (0, 1, 1)
    # Earlier as-on date: on 15 June the 20 Jun quotation had not expired yet, so nothing is lost.
    early = await run(client, headers, "quotation-funnel", as_of="2026-06-15", **JUNE)
    assert early["totals"]["lost"] == 0 and early["totals"]["still_open"] == 2


async def test_campaign_performance_follows_orders_to_invoiced_revenue(ctx):
    client, _company, headers = ctx
    await _book(ctx)
    body = await run(client, headers, "campaign-performance", **JUNE)
    diwali, web, none = body["rows"]
    assert (diwali["campaign"], diwali["quotations"], float(diwali["quoted_value"]), diwali["orders"],
            float(diwali["ordered_value"]), float(diwali["revenue_invoiced"]), float(diwali["invoiced_pct"])) == (
        "Diwali Push", 2, 12000, 1, 4000, 4000, 100)
    assert (web["campaign"], float(web["ordered_value"]), float(web["revenue_invoiced"]), float(web["invoiced_pct"])) == ("Web", 2400, 0, 0)
    assert (none["campaign"], none["quotations"], none["orders"], float(none["ordered_value"])) == ("(No campaign)", 1, 1, 800)
    t = body["totals"]
    assert (t["campaigns"], float(t["quoted_value"]), float(t["ordered_value"]), float(t["revenue_invoiced"])) == (2, 16000, 7200, 4000)


async def test_order_to_cash_cycle_times(ctx):
    client, _company, headers = ctx
    so1, so2, so3 = await _book(ctx)
    body = await run(client, headers, "order-to-cash-cycle", **JUNE)

    rows = {r["order_no"]: r for r in body["rows"]}
    r1, r2, r3 = rows[so1["name"]], rows[so2["name"]], rows[so3["name"]]
    # SO1: quoted 1 Jun, ordered 3 Jun, delivered 5 Jun, invoiced 6 Jun, paid 20 Jun.
    assert (r1["quote_to_order"], r1["order_to_delivery"], r1["delivery_to_invoice"], r1["invoice_to_payment"], r1["total_days"]) == (
        2, 2, 1, 14, 19)
    assert (r1["stage"], r1["paid_date"], r1["customer"]) == ("Paid", "2026-06-20", "Asha Traders")
    # SO2: quoted 12 Jun, ordered 14 Jun, delivered 18 Jun, not invoiced.
    assert (r2["quote_to_order"], r2["order_to_delivery"], r2["delivery_to_invoice"], r2["total_days"], r2["stage"]) == (
        2, 4, None, 6, "Delivered")
    assert (r3["quote_to_order"], r3["order_to_delivery"], r3["total_days"], r3["stage"]) == (None, 4, 4, "Delivered")  # no quotation
    t = body["totals"]
    assert t["orders"] == 3 and t["fully_paid"] == 1
    assert (float(t["avg_quote_to_order"]), float(t["avg_order_to_delivery"]), float(t["avg_delivery_to_invoice"]),
            float(t["avg_invoice_to_payment"])) == (2, 3.33, 1, 14)
    assert float(t["avg_total_days"]) == 9.67  # (19 + 6 + 4) ÷ 3


async def test_on_time_delivery_by_customer_and_item(ctx):
    client, _company, headers = ctx
    await _book(ctx)
    body = await run(client, headers, "on-time-delivery", **JUNE)
    asha, bala = body["rows"]  # least punctual first
    assert (asha["name"], asha["lines"], asha["on_time"], asha["late"], float(asha["on_time_pct"])) == ("Asha Traders", 2, 1, 1, 50)
    assert (float(asha["avg_days_late"]), asha["worst_days_late"]) == (1, 1)  # SO1: promised 4 Jun, delivered 5 Jun
    assert (bala["name"], bala["lines"], float(bala["on_time_pct"]), bala["avg_days_late"]) == ("Bala Stores", 1, 100, None)
    t = body["totals"]
    assert (t["delivery_lines"], t["on_time"], t["late"], float(t["on_time_pct"])) == (3, 2, 1, 66.67)
    by_item = await run(client, headers, "on-time-delivery", group_by="item", **JUNE)
    assert [(r["name"], r["lines"], r["late"]) for r in by_item["rows"]] == [("GADGET", 3, 1)]


async def test_sales_flow_reports_empty_and_validation(ctx):
    client, _company, headers = ctx
    for report in ("quotation-funnel", "campaign-performance", "order-to-cash-cycle", "on-time-delivery"):
        body = await run(client, headers, report, **JUNE)
        assert body["rows"] == [] or all(r.get("count") == 0 for r in body["rows"]), report
        r = await client.get(f"{API}/analytics/reports/{report}",
                             params={"from_date": "2026-07-01", "to_date": "2026-06-01"}, headers=headers)
        assert r.status_code == 422, report
    for report, params in (("quotation-funnel", {"group_by": "weather"}), ("on-time-delivery", {"group_by": "weather"})):
        r = await client.get(f"{API}/analytics/reports/{report}", params=params, headers=headers)
        assert r.status_code == 422, report
