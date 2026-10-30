"""Integration: 13-week Cash Forecast, with hand-computed numbers (as on Monday 3 Aug 2026).

Builds on the receivables book from the Receivables Forecast tests: 35,000 already in the bank, and customers
expected to pay 4,000 (this week), 4,000 (week 2), 6,000 (week 4) with 2,500 later."""

import pytest

from tests.integration.analytics_helpers import API, purchase_invoice, run, supplier
from tests.integration.test_analytics_receivables_forecast import AS_OF, _book
from tests.integration.test_analytics_tax_reports import _tds_book

pytestmark = pytest.mark.asyncio


async def _bills(ctx):
    client, _company, headers = ctx
    s = await supplier(client, headers, "Steel Supplies")
    await purchase_invoice(client, headers, s["id"], "2026-07-01", 12000, due_date="2026-08-05")  # this week
    await purchase_invoice(client, headers, s["id"], "2026-06-20", 3000, due_date="2026-07-20")   # overdue → this week
    await purchase_invoice(client, headers, s["id"], "2026-07-10", 9000, due_date="2026-08-20")   # week 3
    await purchase_invoice(client, headers, s["id"], "2026-07-10", 500, due_date="2026-12-15")    # after 13 weeks


def _closing(body):
    return [float(r["closing"]) for r in body["rows"]]


async def test_cash_runs_week_by_week_from_the_bank_balance(ctx):
    client, _company, headers = ctx
    await _book(ctx)
    await _bills(ctx)
    body = await run(client, headers, "cash-forecast-13-week", as_of=AS_OF)

    assert len(body["rows"]) == 13
    w1, w2, w3, w4, w5 = body["rows"][:5]
    assert (float(w1["opening"]), float(w1["receipts"]), float(w1["supplier_payments"]), float(w1["closing"])) == (
        35000, 4000, 15000, 24000)
    assert (float(w2["receipts"]), float(w2["supplier_payments"]), float(w2["closing"])) == (4000, 0, 28000)
    assert (float(w3["supplier_payments"]), float(w3["closing"])) == (9000, 19000)
    assert (float(w4["receipts"]), float(w4["closing"])) == (6000, 25000)
    assert float(w5["opening"]) == 25000 and float(w5["closing"]) == 25000
    assert {r["status"] for r in body["rows"]} == {"OK"}
    assert (w1["from_date"], w1["to_date"], w1["bucket"], body["rows"][12]["to_date"]) == (
        "2026-08-03", "2026-08-09", "This week", "2026-11-01")

    t = body["totals"]
    assert (float(t["opening_cash"]), float(t["total_receipts"]), float(t["total_supplier_payments"])) == (
        35000, 14000, 24000)
    assert (float(t["total_tax_deposits"]), float(t["total_other_spend"]), float(t["closing_cash"])) == (0, 0, 25000)
    assert (float(t["lowest_cash"]), t["lowest_cash_week"], t["first_short_week"]) == (19000, "Week 3", None)
    assert (float(t["payables_after_horizon"]), float(t["overdue_payables_in_first_week"])) == (500, 3000)
    assert any("none entered" in n for n in body["notes"])


async def test_weekly_other_spend_shows_the_week_cash_runs_out(ctx):
    client, _company, headers = ctx
    await _book(ctx)
    await _bills(ctx)
    body = await run(client, headers, "cash-forecast-13-week", as_of=AS_OF, weekly_other_outflow=3000)

    assert _closing(body) == [21000, 22000, 10000, 13000, 10000, 7000, 4000, 1000,
                              -2000, -5000, -8000, -11000, -14000]
    assert body["rows"][7]["status"] == "OK" and body["rows"][8]["status"] == "Cash short"
    t = body["totals"]
    assert (t["first_short_week"], t["lowest_cash_week"]) == ("Week 9", "Week 13")
    assert (float(t["lowest_cash"]), float(t["total_other_spend"]), float(t["closing_cash"])) == (-14000, 39000, -14000)
    assert body["filters"]["weekly_other_outflow"] == "3000.00"


async def test_what_if_delays_move_receipts_and_payments(ctx):
    client, _company, headers = ctx
    await _book(ctx)
    await _bills(ctx)

    slow_customers = await run(client, headers, "cash-forecast-13-week", as_of=AS_OF, extra_delay_days=10)
    # Receipts become 1,000 / 3,000 / 0 / 4,000 / 6,000 in weeks 1-5; payments are unchanged.
    assert _closing(slow_customers)[:5] == [21000, 24000, 15000, 19000, 25000]

    slow_payments = await run(client, headers, "cash-forecast-13-week", as_of=AS_OF, payables_delay_days=10)
    # 12,000 moves to week 2 (15 Aug), 9,000 to week 4 (30 Aug); the 3,000 overdue bill is still paid in week 1.
    assert _closing(slow_payments)[:4] == [36000, 28000, 28000, 25000]
    assert float(slow_payments["totals"]["overdue_payables_in_first_week"]) == 3000
    assert any("+ 10 day(s) (what-if)" in n for n in slow_payments["notes"])


async def test_unpaid_tds_is_deposited_on_its_challan_due_date(ctx):
    client, _company, headers = ctx
    await _tds_book(ctx)  # deducted 1,000 (Aug) and 2,000 (Sep) with 500 of it deposited on 7 Aug
    body = await run(client, headers, "cash-forecast-13-week", as_of="2026-10-20")

    # Both months' challans (7 Sep, 7 Oct) are already past, so the 2,500 still unpaid goes in the first week.
    assert float(body["rows"][0]["tax_deposits"]) == 2500
    assert float(body["totals"]["total_tax_deposits"]) == 2500
    # As on 5 Oct, August's unpaid 500 is overdue (week 1) and September's 2,000 falls due on 7 Oct (also week 1).
    earlier = await run(client, headers, "cash-forecast-13-week", as_of="2026-10-05")
    assert float(earlier["rows"][0]["tax_deposits"]) == 2500


async def test_empty_ledger_and_bad_parameters(ctx):
    client, _company, headers = ctx
    body = await run(client, headers, "cash-forecast-13-week", as_of=AS_OF)
    assert len(body["rows"]) == 13 and set(_closing(body)) == {0}
    assert body["totals"]["first_short_week"] is None
    for params in ({"weeks": 0}, {"weeks": 53}, {"extra_delay_days": 181}, {"payables_delay_days": -61},
                   {"weekly_other_outflow": "-1"}, {"weekly_other_outflow": "lots"}):
        r = await client.get(f"{API}/analytics/reports/cash-forecast-13-week", params=params, headers=headers)
        assert r.status_code == 422, (params, r.status_code)
