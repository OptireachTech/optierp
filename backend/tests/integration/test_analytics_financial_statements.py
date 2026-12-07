"""Integration: Comparative Statements, Financial Ratios and Working Capital Cycle, with hand-computed numbers."""

import pytest

from tests.integration.analytics_helpers import API, customer, je, purchase_invoice, run, sales_invoice, supplier
from tests.integration.conftest import coa_account

pytestmark = pytest.mark.asyncio


async def _books(ctx):
    """One quarter (Apr–Jun 2026) of simple books.

    Cash 100,000 introduced; stock bought 10,000 and 6,000 of it sold at cost; a 20,000 sale on credit;
    an 8,000 purchase on credit (a free-text purchase line posts to Cost of Goods Sold); 2,000 of travel.
    Closing: cash 88,000, stock 4,000, debtors 20,000, creditors 8,000; income 20,000, cost of goods
    sold 14,000, expenses 16,000, profit 4,000.
    """
    client, company, headers = ctx
    cash = await coa_account(client, company, headers, "Cash")
    equity = await coa_account(client, company, headers, "Shareholders Funds")
    stock = await coa_account(client, company, headers, "Stock In Hand")
    cogs = await coa_account(client, company, headers, "Cost of Goods Sold")
    travel = await coa_account(client, company, headers, "Travel Expenses")
    await je(client, headers, "2026-04-01", cash["id"], equity["id"], 100000)
    await je(client, headers, "2026-04-15", stock["id"], cash["id"], 10000)
    await je(client, headers, "2026-06-15", cogs["id"], stock["id"], 6000)
    await je(client, headers, "2026-06-10", travel["id"], cash["id"], 2000)
    cust = await customer(client, headers, "Ratio Customer")
    supp = await supplier(client, headers, "Ratio Supplier")
    await sales_invoice(client, headers, cust["id"], "2026-05-10", 20000)
    await purchase_invoice(client, headers, supp["id"], "2026-05-20", 8000)


def _by_ratio(body):
    return {r["ratio"]: r["value"] for r in body["rows"]}


async def test_financial_ratios_match_hand_computed_values(ctx):
    client, _company, headers = ctx
    await _books(ctx)
    body = await run(client, headers, "financial-ratios", from_date="2026-04-01", to_date="2026-06-30")
    v = _by_ratio(body)
    f = lambda name: float(v[name])  # noqa: E731
    assert f("Current ratio") == 14 and f("Quick ratio") == 13.5 and f("Cash ratio") == 11
    assert f("Gross margin %") == 30 and f("Net margin %") == 20
    assert f("Return on equity %") == pytest.approx(3.85) and f("Return on assets %") == pytest.approx(3.57)
    assert f("Receivable days (DSO)") == 91 and f("Payable days (DPO)") == 91
    assert f("Inventory days (DIO)") == 13  # average stock 2,000 ÷ cost 14,000 × 91
    assert f("Cash conversion cycle (days)") == 13  # 91 + 13 − 91
    assert f("Inventory turnover") == 7 and f("Asset turnover") == pytest.approx(0.18)
    assert f("Liabilities to equity") == pytest.approx(0.08)
    t = body["totals"]
    assert (float(t["income"]), float(t["net_profit"]), float(t["net_worth"]), t["days_in_period"]) == (
        20000, 4000, 104000, 91,
    )
    assert body["columns"][2]["type_key"] == "kind"
    assert {r["kind"] for r in body["rows"]} == {"qty", "percent"}


async def test_financial_ratios_on_an_empty_ledger_are_blank_not_errors(ctx):
    client, _company, headers = ctx
    body = await run(client, headers, "financial-ratios", from_date="2026-04-01", to_date="2026-06-30")
    v = _by_ratio(body)
    assert v["Current ratio"] is None and v["Net margin %"] is None and v["Receivable days (DSO)"] is None
    assert float(v["Inventory days (DIO)"]) == 0  # holds no stock: zero days, not "unknown"
    r = await client.get(f"{API}/analytics/reports/financial-ratios",
                         params={"from_date": "2026-07-01", "to_date": "2026-06-30"}, headers=headers)
    assert r.status_code == 422


async def test_working_capital_cycle_by_quarter(ctx):
    client, _company, headers = ctx
    await _books(ctx)
    body = await run(client, headers, "working-capital-cycle", basis="quarter", periods=2, to_date="2026-06-30")
    before, now = body["rows"]
    assert before["period"] == "2026-03-31" and before["dso"] is None and before["ccc"] is None
    assert now["period"] == "2026-06-30"
    assert (float(now["receivables"]), float(now["inventory"]), float(now["payables"])) == (20000, 2000, 8000)
    assert float(now["net_working_capital"]) == 14000
    assert (float(now["dso"]), float(now["dpo"])) == (91, 91)
    assert float(now["dio"]) == 13 and float(now["ccc"]) == 13
    assert float(body["totals"]["latest_cash_conversion_cycle"]) == 13
    assert float(body["totals"]["latest_net_working_capital"]) == 14000


async def test_comparative_profit_and_loss_matches_the_single_period_statement(ctx):
    client, company, headers = ctx
    cash = await coa_account(client, company, headers, "Cash")
    travel = await coa_account(client, company, headers, "Travel Expenses")
    cust = await customer(client, headers, "Comparative Customer")
    await sales_invoice(client, headers, cust["id"], "2026-05-10", 10000)   # Q1
    await je(client, headers, "2026-05-15", travel["id"], cash["id"], 2000)
    await sales_invoice(client, headers, cust["id"], "2026-08-10", 15000)   # Q2
    await je(client, headers, "2026-08-20", travel["id"], cash["id"], 3000)

    body = await run(client, headers, "comparative-statements",
                     statement="profit_loss", basis="quarter", periods=2, to_date="2026-09-30")
    assert [c["label"] for c in body["columns"][3:5]] == ["Apr–Jun 2026", "Jul–Sep 2026"]
    t = body["totals"]
    assert (float(t["total_income"]), float(t["total_income_previous"])) == (15000, 10000)
    assert (float(t["total_expenses"]), float(t["total_expenses_previous"])) == (3000, 2000)
    assert (float(t["net_profit"]), float(t["net_profit_previous"])) == (12000, 8000)
    assert float(t["total_income_change_pct"]) == 50

    travel_row = next(r for r in body["rows"] if r["account_name"] == "Travel Expenses")
    assert (float(travel_row["c0"]), float(travel_row["c1"]), float(travel_row["change"])) == (2000, 3000, 1000)
    assert float(travel_row["change_pct"]) == 50

    # Each column equals the single-period Profit & Loss screen for the same dates.
    for key, (start, end) in {"c0": ("2026-04-01", "2026-06-30"), "c1": ("2026-07-01", "2026-09-30")}.items():
        single = (await client.get(f"{API}/reports/profit-loss",
                                   params={"from_date": start, "to_date": end}, headers=headers)).json()
        income_total = sum(float(r[key]) for r in body["rows"] if r["section"] == "Income" and r["account_id"])
        expense_total = sum(float(r[key]) for r in body["rows"] if r["section"] == "Expenses" and r["account_id"])
        assert income_total == float(single["total_income"])
        assert expense_total == float(single["total_expense"])


async def test_comparative_balance_sheet_balances_with_unclosed_profit(ctx):
    client, _company, headers = ctx
    await _books(ctx)
    body = await run(client, headers, "comparative-statements",
                     statement="balance_sheet", basis="quarter", periods=2, to_date="2026-06-30")
    by_name = {r["account_name"]: r for r in body["rows"]}
    assert (float(by_name["Total assets"]["c0"]), float(by_name["Total assets"]["c1"])) == (0, 112000)
    assert float(by_name["Total liabilities"]["c1"]) == 8000
    assert float(by_name["Net worth (assets − liabilities)"]["c1"]) == 104000
    assert float(by_name["Profit / loss not yet closed to equity"]["c1"]) == 4000
    assert float(by_name["Cash"]["c1"]) == 88000
    assert float(body["totals"]["total_assets"]) == 112000


async def test_comparative_statements_reject_bad_parameters(ctx):
    client, _company, headers = ctx
    for params in ({"periods": "1"}, {"periods": "13"}, {"basis": "week"}, {"statement": "cash_flow"}):
        r = await client.get(f"{API}/analytics/reports/comparative-statements", params=params, headers=headers)
        assert r.status_code == 422, (params, r.text)
