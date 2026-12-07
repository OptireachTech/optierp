"""Integration: Customer Profitability and New vs Repeat vs Lapsed Customers, with hand-computed numbers."""

from datetime import date

import pytest

from tests.integration.analytics_flow import stocked_item
from tests.integration.analytics_helpers import API, add_fiscal_year, customer, run, sales_invoice
from tests.integration.test_analytics_pricing import _sell

pytestmark = pytest.mark.asyncio

JUNE = {"from_date": "2026-06-01", "to_date": "2026-06-30"}


async def test_customer_profitability_uses_item_cost_and_credit_notes(ctx):
    client, _company, headers = ctx
    _wh, gadget = await stocked_item(client, headers, "GADGET", 100, 300)  # cost 300 each
    asha = await customer(client, headers, "Asha Traders")
    bala = await customer(client, headers, "Bala Stores")
    chitra = await customer(client, headers, "Chitra Co")

    await _sell(client, headers, asha["id"], "2026-06-03", gadget, 5, 800)          # 4,000; cost 1,500
    await _sell(client, headers, asha["id"], "2026-06-05", gadget, 2, 800, 10)      # list 1,600, charged 1,440; cost 600
    await _sell(client, headers, bala["id"], "2026-06-08", gadget, 1, 800)          # 800; cost 300
    await sales_invoice(client, headers, bala["id"], "2026-06-09", 1000, item_name="Installation")  # service: no cost
    big = await _sell(client, headers, chitra["id"], "2026-06-10", gadget, 3, 800)  # 2,400; cost 900
    await _sell(client, headers, chitra["id"], "2026-06-15", gadget, 1, 800, 0, is_return=True, return_against_id=big["id"])

    body = await run(client, headers, "customer-profitability", **JUNE)
    asha_row, bala_row, chitra_row = body["rows"]
    f = lambda row, key: float(row[key])  # noqa: E731
    assert [r["rank"] for r in body["rows"]] == [1, 2, 3]
    # Asha: 4,000 + 1,440 = 5,440 sales, cost 2,100 (7 × 300), profit 3,340, discount 160.
    assert (asha_row["customer"], f(asha_row, "revenue"), f(asha_row, "cogs"), f(asha_row, "gross_profit")) == (
        "Asha Traders", 5440, 2100, 3340)
    assert (f(asha_row, "discount_given"), f(asha_row, "margin_pct"), f(asha_row, "profit_share_pct")) == (160, 61.4, 57.19)
    # Bala: 800 + 1,000 service = 1,800 sales, cost 300, profit 1,500; the service line has no cost.
    assert (f(bala_row, "revenue"), f(bala_row, "cogs"), f(bala_row, "gross_profit"), bala_row["lines_without_cost"]) == (
        1800, 300, 1500, 1)
    assert (f(bala_row, "margin_pct"), f(bala_row, "profit_share_pct")) == (83.33, 25.68)
    # Chitra: 2,400 less a 800 credit note = 1,600 sales; cost 900 less 300 returned = 600.
    assert (f(chitra_row, "revenue"), f(chitra_row, "cogs"), f(chitra_row, "gross_profit"), f(chitra_row, "margin_pct")) == (
        1600, 600, 1000, 62.5)
    t = body["totals"]
    assert (t["customers"], float(t["net_sales"]), float(t["cost_of_goods"]), float(t["gross_profit"]), float(t["margin_pct"])) == (
        3, 8840, 3000, 5840, 66.06)
    assert t["loss_making_customers"] == 0


async def test_customer_lifecycle_segments(ctx):
    client, company, headers = ctx
    await add_fiscal_year(company["id"], "2025-26", date(2025, 4, 1), date(2026, 3, 31))
    asha, bala = await customer(client, headers, "Asha Traders"), await customer(client, headers, "Bala Stores")
    chitra, dinesh = await customer(client, headers, "Chitra Co"), await customer(client, headers, "Dinesh Ltd")
    await sales_invoice(client, headers, asha["id"], "2026-03-10", 1000)    # first purchase long before: repeat
    await sales_invoice(client, headers, asha["id"], "2026-06-03", 3000)
    await sales_invoice(client, headers, asha["id"], "2026-06-20", 2000)
    await sales_invoice(client, headers, bala["id"], "2026-06-12", 1500)    # first purchase in the period: new
    await sales_invoice(client, headers, chitra["id"], "2025-11-01", 700)   # last bought 197 days before 30 Jun: lapsed
    await sales_invoice(client, headers, chitra["id"], "2025-12-15", 300)
    await sales_invoice(client, headers, dinesh["id"], "2026-02-01", 900)   # 149 days: not lapsed, not active

    body = await run(client, headers, "customer-lifecycle", **JUNE)
    rows = {r["segment"]: r for r in body["rows"]}
    assert (rows["New"]["customers"], float(rows["New"]["revenue"]), rows["New"]["invoices"]) == (1, 1500, 1)
    assert (rows["Repeat"]["customers"], float(rows["Repeat"]["revenue"]), rows["Repeat"]["invoices"]) == (1, 5000, 2)
    assert (rows["Lapsed"]["customers"], float(rows["Lapsed"]["revenue"]), rows["Lapsed"]["revenue_share_pct"]) == (1, 0, None)
    assert (float(rows["New"]["revenue_share_pct"]), float(rows["Repeat"]["revenue_share_pct"])) == (23.08, 76.92)
    t = body["totals"]
    assert (t["active_customers"], t["new_customers"], t["repeat_customers"], t["lapsed_customers"]) == (2, 1, 1, 1)
    assert (float(t["repeat_rate_pct"]), float(t["new_customer_sales"])) == (50, 1500)

    people = (await run(client, headers, "customer-lifecycle", view="customers", **JUNE))["rows"]
    assert [(p["customer"], p["segment"]) for p in people] == [("Bala Stores", "New"), ("Asha Traders", "Repeat"), ("Chitra Co", "Lapsed")]
    asha_row = people[1]
    assert (asha_row["first_purchase"], asha_row["last_purchase"], asha_row["days_since_last"]) == ("2026-03-10", "2026-06-20", 10)
    assert people[2]["days_since_last"] == 197
    # A shorter lapse window also catches Dinesh (149 days); a longer one releases Chitra.
    short = await run(client, headers, "customer-lifecycle", lapsed_days=120, **JUNE)
    assert short["totals"]["lapsed_customers"] == 2
    long = await run(client, headers, "customer-lifecycle", lapsed_days=365, **JUNE)
    assert long["totals"]["lapsed_customers"] == 0


async def test_customer_reports_empty_and_validation(ctx):
    client, _company, headers = ctx
    assert (await run(client, headers, "customer-profitability", **JUNE))["rows"] == []
    empty = await run(client, headers, "customer-lifecycle", **JUNE)
    assert all(r["customers"] == 0 for r in empty["rows"]) and empty["totals"]["repeat_rate_pct"] is None
    for report, params in (("customer-profitability", {"top_n": "0"}), ("customer-lifecycle", {"lapsed_days": "0"}),
                           ("customer-lifecycle", {"view": "weather"}),
                           ("customer-profitability", {"from_date": "2026-07-01", "to_date": "2026-06-01"})):
        r = await client.get(f"{API}/analytics/reports/{report}", params=params, headers=headers)
        assert r.status_code == 422, (report, params)
