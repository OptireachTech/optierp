"""Integration: Owner KPI Scorecard, with hand-computed numbers for June 2026 against May 2026 and June 2025."""

from datetime import date

import pytest

from tests.integration.analytics_helpers import API, add_fiscal_year, customer, je, purchase_invoice, run, sales_invoice, supplier
from tests.integration.conftest import coa_account

pytestmark = pytest.mark.asyncio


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


async def _payment(client, headers, **body):
    r = await client.post(f"{API}/payment-entries", json=body, headers=headers)
    assert r.status_code == 201, r.text
    s = await client.post(f"{API}/payment-entries/{r.json()['id']}/submit", headers=headers)
    assert s.status_code == 200, s.text


async def test_scorecard_for_a_month_against_previous_and_last_year(ctx):
    client, company, headers = ctx
    cash = await coa_account(client, company, headers, "Cash")
    equity = await coa_account(client, company, headers, "Shareholders Funds")
    bank = await _bank_account_id(client, company, headers)
    cust = await customer(client, headers, "Score Customer")
    supp = await supplier(client, headers, "Score Supplier")

    await add_fiscal_year(company["id"], "2025-26", date(2025, 4, 1), date(2026, 3, 31))
    await je(client, headers, "2026-04-01", cash["id"], equity["id"], 100000)
    await sales_invoice(client, headers, cust["id"], "2025-06-20", 5000)    # same period last year
    await sales_invoice(client, headers, cust["id"], "2026-05-15", 10000)   # previous period
    await sales_invoice(client, headers, cust["id"], "2026-06-10", 20000)   # this period
    await purchase_invoice(client, headers, supp["id"], "2026-06-05", 3000)  # posts to cost of goods sold
    await _payment(client, headers, posting_date="2026-06-20", payment_type="Receive", party_type="Customer",
                   party_id=cust["id"], paid_to_id=bank, paid_amount=4000)
    await _payment(client, headers, posting_date="2026-06-25", payment_type="Pay", party_type="Supplier",
                   party_id=supp["id"], paid_from_id=bank, paid_amount=1500)

    body = await run(client, headers, "owner-kpi-scorecard", basis="month", to_date="2026-06-30")
    kpi = {r["kpi"]: r for r in body["rows"]}
    f = lambda row, key: None if row[key] is None else float(row[key])  # noqa: E731

    sales = kpi["Net sales"]
    assert (f(sales, "current"), f(sales, "previous"), f(sales, "change"), f(sales, "change_pct")) == (
        20000, 10000, 10000, 100,
    )
    assert (f(sales, "last_year"), f(sales, "yoy_change"), f(sales, "yoy_pct")) == (5000, 15000, 300)
    assert (f(kpi["Invoices raised"], "current"), f(kpi["Invoices raised"], "previous")) == (1, 1)

    # June: income 20,000, cost of goods sold 3,000 (the purchase). May: income 10,000, no cost.
    assert (f(kpi["Gross profit"], "current"), f(kpi["Gross profit"], "previous")) == (17000, 10000)
    margin = kpi["Gross margin"]
    assert (f(margin, "current"), f(margin, "previous"), f(margin, "change")) == (85, 100, -15)
    assert margin["change_pct"] is None  # a margin changes in points, not per cent
    assert (f(kpi["Net profit"], "current"), f(kpi["Net margin"], "current")) == (17000, 85)

    collected = kpi["Collections received"]
    assert (f(collected, "current"), f(collected, "previous"), f(collected, "change_pct")) == (4000, 0, None)
    assert f(kpi["Payments made"], "current") == 1500

    # Closing balances: bank 4,000 − 1,500 plus 100,000 in the cash account.
    assert (f(kpi["Cash & bank balance"], "current"), f(kpi["Cash & bank balance"], "previous")) == (102500, 100000)
    # The unpaid June 2025 invoice (5,000) is still owed: 35,000 billed − 4,000 paid at the end of June.
    assert (f(kpi["Receivables"], "current"), f(kpi["Receivables"], "previous")) == (31000, 15000)
    assert f(kpi["Receivables"], "last_year") == 5000
    assert (f(kpi["Payables"], "current"), f(kpi["Payables"], "previous")) == (1500, 0)
    assert f(kpi["Stock on hand"], "current") == 0

    dso = kpi["Receivable days (DSO)"]  # 31,000 ÷ 20,000 × 30; 15,000 ÷ 10,000 × 30; 5,000 ÷ 5,000 × 30
    assert (f(dso, "current"), f(dso, "previous"), f(dso, "last_year"), f(dso, "change")) == (46.5, 45, 30, 1.5)

    assert body["from_date"] == "2026-06-01" and body["to_date"] == "2026-06-30"
    assert body["filters"]["previous_from"] == "2026-05-02" and body["filters"]["last_year_from"] == "2025-06-01"
    t = body["totals"]
    assert (float(t["net_sales"]), float(t["net_profit"]), float(t["cash_and_bank"])) == (20000, 17000, 102500)
    assert body["columns"][1]["type_key"] == "kind"
    assert {r["kind"] for r in body["rows"]} == {"money", "int", "percent", "qty"}


async def test_scorecard_on_an_empty_ledger_and_bad_parameters(ctx):
    client, _company, headers = ctx
    body = await run(client, headers, "owner-kpi-scorecard", basis="quarter", to_date="2026-06-30")
    kpi = {r["kpi"]: r for r in body["rows"]}
    assert float(kpi["Net sales"]["current"]) == 0 and kpi["Net sales"]["change_pct"] is None
    assert kpi["Gross margin"]["current"] is None and kpi["Receivable days (DSO)"]["current"] is None
    r = await client.get(f"{API}/analytics/reports/owner-kpi-scorecard", params={"basis": "week"}, headers=headers)
    assert r.status_code == 422
