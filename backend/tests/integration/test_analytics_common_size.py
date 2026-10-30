"""Integration: Common-Size Statements, on the same books as the financial statement tests (Apr-Jun 2026)."""

import pytest

from tests.integration.analytics_helpers import API, run
from tests.integration.test_analytics_financial_statements import _books

pytestmark = pytest.mark.asyncio


def _accounts(body):
    return {r["account_name"]: r for r in body["rows"]}


async def test_profit_and_loss_as_a_percentage_of_income(ctx):
    client, _company, headers = ctx
    await _books(ctx)  # income 20,000; cost of goods sold 14,000; travel 2,000; profit 4,000
    body = await run(client, headers, "common-size-statements", from_date="2026-04-01", to_date="2026-06-30")
    rows = _accounts(body)

    f = lambda name, key: float(rows[name][key])  # noqa: E731
    assert (f("Sales", "amount"), f("Sales", "percent")) == (20000, 100)
    assert (f("Cost of Goods Sold", "amount"), f("Cost of Goods Sold", "percent")) == (14000, 70)
    assert (f("Travel Expenses", "amount"), f("Travel Expenses", "percent")) == (2000, 10)
    assert (f("Total expenses", "amount"), f("Total expenses", "percent")) == (16000, 80)
    assert (f("Net profit (loss)", "amount"), f("Net profit (loss)", "percent")) == (4000, 20)
    assert rows["Total income"]["is_total"] and not rows["Sales"]["is_total"]
    assert [r["section"] for r in body["rows"]][-1] == "Result"
    t = body["totals"]
    assert (float(t["total_income"]), float(t["total_expenses"]), float(t["net_profit"]), float(t["net_margin_pct"])) == (
        20000, 16000, 4000, 20)
    assert body["from_date"] == "2026-04-01" and body["to_date"] == "2026-06-30"
    # The profit and loss agrees with the comparative statement for the same dates.
    comparative = await run(client, headers, "comparative-statements", basis="quarter", to_date="2026-06-30")
    assert sum(float(r["c3"]) for r in comparative["rows"] if r["section"] == "Income") == f("Total income", "amount")


async def test_balance_sheet_as_a_percentage_of_total_assets(ctx):
    client, _company, headers = ctx
    await _books(ctx)  # assets 112,000: cash 88,000, stock 4,000, debtors 20,000; creditors 8,000; capital 100,000
    body = await run(client, headers, "common-size-statements", statement="balance_sheet", to_date="2026-06-30")
    rows = _accounts(body)
    f = lambda name, key: float(rows[name][key])  # noqa: E731

    assert (f("Cash", "amount"), f("Cash", "percent")) == (88000, 78.57)
    assert (f("Stock In Hand", "amount"), f("Stock In Hand", "percent")) == (4000, 3.57)
    assert (f("Total assets", "amount"), f("Total assets", "percent")) == (112000, 100)
    assert (f("Total liabilities", "amount"), f("Total liabilities", "percent")) == (8000, 7.14)
    assert (f("Total equity", "amount"), f("Total equity", "percent")) == (100000, 89.29)
    # Profit not yet closed to equity makes the sheet balance: 112,000 = 8,000 + 100,000 + 4,000.
    assert (f("Profit not yet closed to equity", "amount"), f("Profit not yet closed to equity", "percent")) == (4000, 3.57)
    assert sorted(float(rows[n]["amount"]) for n in rows if rows[n]["section"] == "Assets" and not rows[n]["is_total"]) == [
        4000, 20000, 88000]
    assert body["as_of"] == "2026-06-30" and body["from_date"] is None


async def test_common_size_empty_books_and_validation(ctx):
    client, _company, headers = ctx
    for statement in ("profit_loss", "balance_sheet"):
        body = await run(client, headers, "common-size-statements", statement=statement, to_date="2026-06-30")
        assert all(r["percent"] is None for r in body["rows"])  # nothing to take a percentage of
    for params in ({"statement": "cash_flow"}, {"from_date": "2026-07-01", "to_date": "2026-06-01"}):
        r = await client.get(f"{API}/analytics/reports/common-size-statements", params=params, headers=headers)
        assert r.status_code == 422, (params, r.text)
