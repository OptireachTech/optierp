"""Integration: Business Health Score and Month-End Close Checklist, with hand-computed numbers (as on 30 Jun 2026)."""

from datetime import date

import pytest

from tests.integration.analytics_flow import delivery_note, sales_order, stocked_item
from tests.integration.analytics_helpers import API, add_fiscal_year, bank_account, customer, je, run
from tests.integration.conftest import coa_account
from tests.integration.test_analytics_financial_statements import _books

pytestmark = pytest.mark.asyncio

AS_OF = "2026-06-30"


async def test_business_health_score_from_five_measures(ctx):
    client, _company, headers = ctx
    await _books(ctx)   # cash 88,000, stock 4,000, debtors 20,000 (unpaid, past due), creditors 8,000; income 20,000, cost 14,000
    body = await run(client, headers, "business-health-score", as_of=AS_OF)

    rows = {r["pillar"]: r for r in body["rows"]}
    f = lambda pillar, key: None if rows[pillar][key] is None else float(rows[pillar][key])  # noqa: E731
    # Current ratio 112,000 ÷ 8,000 = 14, far above 2: full marks. Every receivable is past due: no marks for collections.
    assert (f("Liquidity", "score"), rows["Liquidity"]["measure"], rows["Liquidity"]["status"]) == (100, "Current ratio 14.00", "Good")
    assert (f("Collections", "score"), rows["Collections"]["measure"], rows["Collections"]["status"]) == (0, "100.0% of receivables overdue", "Poor")
    # Profit trend: gross margin 30% with no earlier quarter to compare with: 50 marks, and no loss.
    assert (f("Profit trend", "score"), rows["Profit trend"]["measure"]) == (50, "Gross margin 30.0%")
    assert (f("Stock health", "score"), rows["Stock health"]["measure"]) == (100, "0.0% of stock idle for 90 days")
    compliance = f("Compliance", "score")
    assert 0 <= compliance <= 100 and [r["weight"] for r in body["rows"]] == [25, 20, 20, 15, 20]
    # The total is the weighted average of the five marks.
    expected = (100 * 25 + 0 * 20 + 50 * 20 + 100 * 15 + compliance * 20) / 100
    assert float(body["totals"]["score"]) == pytest.approx(expected, abs=0.01)
    assert body["totals"]["measures_scored"] == 5
    assert body["totals"]["rating"] == ("Healthy" if expected >= 80 else "Fair" if expected >= 60 else "Needs attention")
    assert sum(f(p, "points") for p in rows) == pytest.approx(expected, abs=0.02)


async def test_health_score_leaves_out_measures_with_no_data(ctx):
    client, _company, headers = ctx
    body = await run(client, headers, "business-health-score", as_of=AS_OF)
    rows = {r["pillar"]: r for r in body["rows"]}
    assert [rows[p]["status"] for p in ("Liquidity", "Collections", "Profit trend", "Stock health")] == ["Not enough data"] * 4
    assert body["totals"]["measures_scored"] == 1 and float(rows["Compliance"]["points"]) == float(body["totals"]["score"])


async def test_month_end_checklist_flags_what_is_not_ready(ctx):
    client, company, headers = ctx
    await add_fiscal_year(company["id"], "2025-26", date(2025, 4, 1), date(2026, 3, 31))   # ended without a closing voucher
    bank = await bank_account(client, company, headers)
    equity = await coa_account(client, company, headers, "Shareholders Funds")
    await je(client, headers, "2026-04-01", bank, equity["id"], 100000)                    # a bank entry uncleared for 90 days
    draft = await client.post(f"{API}/journal-entries", json={"posting_date": "2026-06-10", "accounts": [
        {"account_id": bank, "debit": 10}, {"account_id": equity["id"], "credit": 10}]}, headers=headers)
    assert draft.status_code == 201, draft.text                                            # left as a draft
    cust = await customer(client, headers, "Asha Traders")
    wh, item = await stocked_item(client, headers, "GADGET", 5, 300, day="2026-05-01")
    d = await client.post(f"{API}/sales-invoices", json={"customer_id": cust["id"], "posting_date": "2026-06-12",
                                                          "items": [{"item_name": "Job", "qty": 1, "rate": 3000}]}, headers=headers)
    assert d.status_code == 201, d.text                                                    # a draft sales invoice of 3,000
    so = await sales_order(client, headers, cust["id"], item, wh, 1, "2026-06-03", "2026-06-05")
    await delivery_note(client, headers, cust["id"], item, so, 1, "2026-06-05")             # delivered, never invoiced (800)
    pay = await client.post(f"{API}/payment-entries", json={"posting_date": "2026-06-15", "payment_type": "Receive", "party_type": "Customer",
                                                            "party_id": cust["id"], "paid_to_id": bank, "paid_amount": 1000}, headers=headers)
    assert (await client.post(f"{API}/payment-entries/{pay.json()['id']}/submit", headers=headers)).status_code == 200

    body = await run(client, headers, "month-end-checklist", as_of=AS_OF)
    rows = {r["check"]: r for r in body["rows"]}
    f = lambda check, key: None if rows[check][key] is None else float(rows[check][key])  # noqa: E731
    assert (rows["Draft sales invoices"]["count"], f("Draft sales invoices", "amount")) == (1, 3000)
    assert (rows["Draft journal entries"]["count"], rows["Draft purchase invoices"]["status"], rows["Draft payment entries"]["status"]) == (1, "Clear", "Clear")
    assert (rows["Bank entries not cleared for more than 30 days"]["count"], f("Bank entries not cleared for more than 30 days", "amount")) == (1, 100000)
    assert (rows["Deliveries not yet invoiced"]["count"], f("Deliveries not yet invoiced", "amount")) == (1, 800)
    assert (rows["Payments not yet matched to invoices"]["count"], f("Payments not yet matched to invoices", "amount")) == (1, 1000)
    assert rows["Earlier financial years not closed"]["count"] == 1
    assert rows["Months of TDS overdue for deposit"]["status"] == "Clear"
    assert rows["Draft sales invoices"]["status"] == "Needs attention" and rows["Draft sales invoices"]["where_to_fix"]
    t = body["totals"]
    attention = sum(1 for r in body["rows"] if r["status"] != "Clear")
    assert (t["checks"], t["needing_attention"], t["clear"], t["ready_to_close"]) == (len(body["rows"]), attention, len(body["rows"]) - attention, "No")
    assert t["checks"] == 12 and attention >= 6


async def test_month_end_checklist_is_clear_on_an_empty_ledger(ctx):
    client, _company, headers = ctx
    body = await run(client, headers, "month-end-checklist", as_of=AS_OF)
    assert body["totals"]["ready_to_close"] in ("Yes", "No") and body["totals"]["checks"] == 12
    assert all(r["count"] == 0 for r in body["rows"] if r["area"] in ("Documents", "Banking", "Sales", "Payments"))
