"""Integration: Receivables Forecast, with hand-computed numbers (as on Monday 3 Aug 2026)."""

import pytest

from tests.integration.analytics_helpers import API, bank_account, customer, run, sales_invoice, settle

pytestmark = pytest.mark.asyncio

AS_OF = "2026-08-03"


async def _book(ctx):
    """Payment history: Asha paid 10,000 ten days late and 20,000 twenty days late; Bala paid 5,000 five days early.
    Chitra has never paid. Open invoices are listed with their due dates."""
    client, company, headers = ctx
    bank = await bank_account(client, company, headers)
    asha = await customer(client, headers, "Asha Traders")
    bala = await customer(client, headers, "Bala Stores")
    chitra = await customer(client, headers, "Chitra Co")

    a1 = await sales_invoice(client, headers, asha["id"], "2026-05-01", 10000, due_date="2026-06-01")
    a2 = await sales_invoice(client, headers, asha["id"], "2026-05-15", 20000, due_date="2026-06-15")
    b1 = await sales_invoice(client, headers, bala["id"], "2026-05-20", 5000, due_date="2026-06-20")
    await settle(client, headers, bank, a1, "2026-06-11", 10000)
    await settle(client, headers, bank, a2, "2026-07-05", 20000)
    await settle(client, headers, bank, b1, "2026-06-15", 5000)

    await sales_invoice(client, headers, asha["id"], "2026-07-20", 6000, due_date="2026-08-10")
    await sales_invoice(client, headers, bala["id"], "2026-07-01", 4000, due_date="2026-08-20")
    await sales_invoice(client, headers, bala["id"], "2026-06-25", 1000, due_date="2026-07-10")
    await sales_invoice(client, headers, chitra["id"], "2026-07-01", 3000, due_date="2026-07-20")
    await sales_invoice(client, headers, chitra["id"], "2026-07-01", 2500, due_date="2026-12-01")
    return asha, bala, chitra


def _weeks(body):
    return {r["bucket"]: float(r["expected_receipts"]) for r in body["rows"] if float(r["expected_receipts"])}


async def test_receipts_land_in_the_week_their_customer_usually_pays(ctx):
    client, _company, headers = ctx
    await _book(ctx)
    body = await run(client, headers, "receivables-forecast", as_of=AS_OF)

    # Asha's delay: (10,000×10 + 20,000×20) ÷ 30,000 = 16.67 → 17 days: due 10 Aug → 27 Aug (week 4).
    # Bala paid 5 days early: 20 Aug → 15 Aug (week 2); his 10 Jul invoice would be 5 Jul, already past → week 1.
    # Chitra uses the company average (475,000 ÷ 35,000 = 13.57 → 14 days): 20 Jul → 3 Aug (week 1, not "late");
    # 1 Dec → 15 Dec, beyond 13 weeks.
    assert _weeks(body) == {"This week": 4000, "Week 2": 4000, "Week 4": 6000, "Later": 2500}
    assert len(body["rows"]) == 14  # 13 weeks + Later

    first = body["rows"][0]
    assert (first["from_date"], first["to_date"], first["invoices"]) == ("2026-08-03", "2026-08-09", 2)
    assert float(body["rows"][3]["cumulative"]) == 14000 and float(body["rows"][-1]["cumulative"]) == 16500

    t = body["totals"]
    assert (float(t["total_outstanding"]), float(t["expected_in_horizon"]), float(t["expected_later"])) == (
        16500, 14000, 2500)
    assert float(t["overdue_placed_in_first_week"]) == 1000  # only Bala's 10 Jul invoice; Chitra's lands exactly today
    assert float(t["company_average_delay_days"]) == 13.57
    assert body["as_of"] == AS_OF and body["filters"]["weeks"] == 13


async def test_customer_view_shows_each_customers_delay_and_where_it_came_from(ctx):
    client, _company, headers = ctx
    await _book(ctx)
    body = await run(client, headers, "receivables-forecast", as_of=AS_OF, view="customer")

    assert [r["customer_name"] for r in body["rows"]] == ["Asha Traders", "Chitra Co", "Bala Stores"]  # by outstanding
    asha, chitra, bala = body["rows"]
    assert (float(asha["outstanding"]), float(asha["overdue"]), float(asha["usual_delay_days"])) == (6000, 0, 16.67)
    assert asha["basis"] == "own payments (2)"
    assert (float(bala["outstanding"]), float(bala["overdue"]), float(bala["usual_delay_days"])) == (5000, 1000, -5)
    assert (float(chitra["outstanding"]), float(chitra["overdue"]), float(chitra["usual_delay_days"])) == (
        5500, 3000, 13.57)
    assert chitra["basis"] == "company average"
    assert (float(chitra["expected_in_horizon"]), float(chitra["expected_later"])) == (3000, 2500)
    assert float(body["totals"]["total_outstanding"]) == 16500


async def test_what_if_delay_pushes_receipts_later(ctx):
    client, _company, headers = ctx
    await _book(ctx)
    body = await run(client, headers, "receivables-forecast", as_of=AS_OF, extra_delay_days=10)

    # +10 days: Asha 6 Sep (week 5), Bala 25 Aug (week 4), Bala's old invoice is still before today (week 1),
    # Chitra 13 Aug (week 2).
    assert _weeks(body) == {"This week": 1000, "Week 2": 3000, "Week 4": 4000, "Week 5": 6000, "Later": 2500}
    assert float(body["totals"]["overdue_placed_in_first_week"]) == 1000
    assert any("+ 10 day(s) (what-if)" in n for n in body["notes"])

    shorter = await run(client, headers, "receivables-forecast", as_of=AS_OF, weeks=2)
    assert _weeks(shorter) == {"This week": 4000, "Week 2": 4000, "Later": 8500}  # Asha's 6,000 now falls outside


async def test_without_any_payment_history_invoices_are_expected_on_their_due_date(ctx):
    client, _company, headers = ctx
    cust = await customer(client, headers, "New Customer")
    await sales_invoice(client, headers, cust["id"], "2026-07-01", 7000, due_date="2026-08-12")
    body = await run(client, headers, "receivables-forecast", as_of=AS_OF)

    assert _weeks(body) == {"Week 2": 7000}
    assert body["totals"]["company_average_delay_days"] is None
    assert any("No customer payments" in n for n in body["notes"])
    by_customer = await run(client, headers, "receivables-forecast", as_of=AS_OF, view="customer")
    assert by_customer["rows"][0]["basis"] == "due date"


async def test_empty_ledger_and_bad_parameters(ctx):
    client, _company, headers = ctx
    body = await run(client, headers, "receivables-forecast", as_of=AS_OF)
    assert float(body["totals"]["total_outstanding"]) == 0 and len(body["rows"]) == 14
    for params in ({"weeks": 0}, {"weeks": 53}, {"extra_delay_days": 181}, {"extra_delay_days": -61}, {"view": "year"}):
        r = await client.get(f"{API}/analytics/reports/receivables-forecast", params=params, headers=headers)
        assert r.status_code == 422, (params, r.status_code)
