"""Integration: Cost Centre P&L and Break-Even Analysis, with hand-computed numbers."""

import pytest

from tests.integration.analytics_helpers import API, run
from tests.integration.conftest import coa_account
from tests.integration.test_analytics_financial_statements import _books

pytestmark = pytest.mark.asyncio

Q1 = {"from_date": "2026-04-01", "to_date": "2026-06-30"}


async def _post_je(client, headers, day, lines):
    r = await client.post(f"{API}/journal-entries", json={"posting_date": day, "accounts": lines}, headers=headers)
    assert r.status_code == 201, r.text
    assert (await client.post(f"{API}/journal-entries/{r.json()['id']}/submit", headers=headers)).status_code == 200


async def test_cost_centre_profit_and_loss(ctx):
    client, company, headers = ctx
    cash = await coa_account(client, company, headers, "Cash")
    sales = await coa_account(client, company, headers, "Sales")
    travel = await coa_account(client, company, headers, "Travel Expenses")
    main = company["default_cost_center_id"]
    r = await client.post(f"{API}/registry/cost-center", json={"cost_center_name": "Branch B"}, headers=headers)
    assert r.status_code == 201, r.text
    branch = r.json()["id"]

    def lines(debit, credit, amount, cc):
        return [{"account_id": debit["id"], "debit": amount, "cost_center_id": cc},
                {"account_id": credit["id"], "credit": amount, "cost_center_id": cc}]

    await _post_je(client, headers, "2026-05-02", lines(cash, sales, 10000, main))      # Main income 10,000
    await _post_je(client, headers, "2026-05-03", lines(cash, sales, 6000, branch))     # Branch income 6,000
    await _post_je(client, headers, "2026-05-10", lines(travel, cash, 1000, main))      # Main expense 1,000
    await _post_je(client, headers, "2026-05-11", lines(travel, cash, 2500, branch))    # Branch expense 2,500
    await _post_je(client, headers, "2026-05-12", lines(travel, cash, 500, None))       # no cost centre

    body = await run(client, headers, "cost-centre-pnl", **Q1)
    rows = {r_["cost_centre"]: r_ for r_ in body["rows"]}
    f = lambda name, key: None if rows[name][key] is None else float(rows[name][key])  # noqa: E731
    main_name = next(n for n in rows if n not in ("Branch B", "(No cost centre)"))
    assert (f(main_name, "income"), f(main_name, "expenses"), f(main_name, "profit"), f(main_name, "margin_pct")) == (10000, 1000, 9000, 90)
    assert (f(main_name, "income_share_pct"), f(main_name, "expense_share_pct")) == (62.5, 25)
    assert (f("Branch B", "income"), f("Branch B", "expenses"), f("Branch B", "profit"), f("Branch B", "margin_pct")) == (6000, 2500, 3500, 58.33)
    assert (f("(No cost centre)", "income"), f("(No cost centre)", "profit"), f("(No cost centre)", "margin_pct")) == (0, -500, None)
    assert [r_["cost_centre"] for r_ in body["rows"]] == [main_name, "Branch B", "(No cost centre)"]  # most profitable first
    t = body["totals"]
    assert (t["cost_centres"], float(t["income"]), float(t["expenses"]), float(t["profit"]), float(t["unassigned_expenses"])) == (
        2, 16000, 4000, 12000, 500)

    detail = await run(client, headers, "cost-centre-pnl", view="by_account", **Q1)
    got = [(r_["cost_centre"], r_["account"], r_["type"], float(r_["amount"])) for r_ in detail["rows"]]
    assert ("Branch B", "Sales", "Income", 6000) in got and ("Branch B", "Travel Expenses", "Expense", 2500) in got
    assert got[-1] == ("(No cost centre)", "Travel Expenses", "Expense", 500)  # unassigned always last
    # The grand total equals the profit and loss for the same dates.
    pnl = await run(client, headers, "common-size-statements", **Q1)
    assert float(pnl["totals"]["net_profit"]) == 12000


async def test_break_even_from_contribution_margin_classes(ctx):
    client, company, headers = ctx
    await _books(ctx)  # income 20,000; cost of goods sold 14,000; travel 2,000
    cogs = await coa_account(client, company, headers, "Cost of Goods Sold")
    travel = await coa_account(client, company, headers, "Travel Expenses")

    # Nothing classified: all 16,000 of expenses count as fixed, so there is no variable cost and break-even is 16,000.
    plain = await run(client, headers, "break-even-analysis", **Q1)
    t = plain["totals"]
    assert (float(t["variable_costs"]), float(t["fixed_costs"]), float(t["unclassified_expenses"])) == (0, 16000, 16000)
    assert (float(t["contribution_margin_pct"]), float(t["break_even_sales"]), float(t["margin_of_safety"])) == (100, 16000, 4000)

    for account, klass in ((cogs, "variable_cost"), (travel, "corporate_overhead")):
        r = await client.patch(f"{API}/accounts/{account['id']}", json={"cm_class": klass}, headers=headers)
        assert r.status_code == 200, r.text
    body = await run(client, headers, "break-even-analysis", **Q1)
    t = body["totals"]
    # Variable 14,000 -> contribution margin 6,000 (30%); fixed 2,000; profit 4,000.
    assert (float(t["net_sales"]), float(t["variable_costs"]), float(t["contribution_margin"]), float(t["contribution_margin_pct"])) == (
        20000, 14000, 6000, 30)
    assert (float(t["fixed_costs"]), float(t["operating_profit"]), float(t["unclassified_expenses"])) == (2000, 4000, 0)
    # Break-even sales = 2,000 ÷ 0.30 = 6,666.67; margin of safety = 13,333.33 (66.67%); leverage = 6,000 ÷ 4,000.
    assert (float(t["break_even_sales"]), float(t["margin_of_safety"]), float(t["margin_of_safety_pct"]), float(t["operating_leverage"])) == (
        6666.67, 13333.33, 66.67, 1.5)
    lines = {r_["line"]: r_ for r_ in body["rows"]}
    assert float(lines["Contribution margin"]["percent_of_sales"]) == 30 and "Corporate overhead" in lines
    assert float(lines["Break-even sales"]["amount"]) == 6666.67

    # Unclassified expenses treated as variable change the picture.
    await client.patch(f"{API}/accounts/{travel['id']}", json={"cm_class": None}, headers=headers)
    var = await run(client, headers, "break-even-analysis", unclassified="variable", **Q1)
    assert (float(var["totals"]["variable_costs"]), float(var["totals"]["fixed_costs"]), float(var["totals"]["break_even_sales"])) == (
        16000, 0, 0)


async def test_break_even_edge_cases_and_validation(ctx):
    client, _company, headers = ctx
    empty = await run(client, headers, "break-even-analysis", **Q1)
    assert empty["totals"]["break_even_sales"] is None and empty["totals"]["operating_leverage"] is None
    for report, params in (("break-even-analysis", {"unclassified": "mixed"}), ("cost-centre-pnl", {"view": "weekly"}),
                           ("cost-centre-pnl", {"from_date": "2026-07-01", "to_date": "2026-06-01"})):
        r = await client.get(f"{API}/analytics/reports/{report}", params=params, headers=headers)
        assert r.status_code == 422, (report, params)
