"""Integration: Budget vs Actual by Month, with hand-computed numbers as on 15 Jul 2026.

Financial year 1 Apr 2026 - 31 Mar 2027 (365 days); 106 days have passed by 15 July.
Budgets: Travel Expenses 12,000 and Sales 120,000 (company-wide, spread evenly) and Cost of Goods Sold 24,000 against
the main cost centre with a distribution of 25% / 25% / 50% for April / May / June and nothing after."""

import uuid

import pytest

from tests.integration.analytics_helpers import API, je, run, tenant_session
from tests.integration.conftest import coa_account

pytestmark = pytest.mark.asyncio

AS_OF = "2026-07-15"


async def _book(ctx, *, submit=True):
    client, company, headers = ctx
    cash = await coa_account(client, company, headers, "Cash")
    travel = await coa_account(client, company, headers, "Travel Expenses")
    cogs = await coa_account(client, company, headers, "Cost of Goods Sold")
    sales = await coa_account(client, company, headers, "Sales")
    fy = (await client.get(f"{API}/fiscal-years", headers=headers)).json()["items"][0]
    assert fy["year_start_date"] == "2026-04-01" and fy["year_end_date"] == "2027-03-31"

    from app.models.selling import MonthlyDistribution

    async with tenant_session(company["id"]) as db:
        md = MonthlyDistribution(company_id=uuid.UUID(company["id"]), distribution_name="Front loaded",
                                 month_1=25, month_2=25, month_3=50)
        db.add(md)
        await db.flush()
        md_id = str(md.id)
        await db.commit()

    for body in (
        {"fiscal_year_id": fy["id"], "accounts": [{"account_id": travel["id"], "budget_amount": 12000},
                                                  {"account_id": sales["id"], "budget_amount": 120000}]},
        {"fiscal_year_id": fy["id"], "cost_center_id": company["default_cost_center_id"],
         "monthly_distribution_id": md_id, "accounts": [{"account_id": cogs["id"], "budget_amount": 24000}]},
    ):
        r = await client.post(f"{API}/budgets", json=body, headers=headers)
        assert r.status_code == 201, r.text
        if submit:
            s = await client.post(f"{API}/budgets/{r.json()['id']}/submit", headers=headers)
            assert s.status_code == 200, s.text

    # Expenses (debit the expense, credit cash); the 1 Aug entry is after the 'as on' date and must not count.
    for day, account, amount in (
        ("2026-04-10", travel, 800), ("2026-05-05", travel, 1500), ("2026-06-20", travel, 700),
        ("2026-07-10", travel, 1200), ("2026-08-01", travel, 999),
        ("2026-04-12", cogs, 5000), ("2026-06-25", cogs, 13000), ("2026-07-02", cogs, 500),
    ):
        await je(client, headers, day, account["id"], cash["id"], amount)
    for day, amount in (("2026-04-15", 8000), ("2026-05-15", 12000), ("2026-07-05", 5000)):
        await je(client, headers, day, cash["id"], sales["id"], amount)
    return fy


async def test_monthly_expense_budget_against_actual_and_forecast(ctx):
    client, _company, headers = ctx
    await _book(ctx)
    body = await run(client, headers, "budget-vs-actual-monthly", as_of=AS_OF)

    assert len(body["rows"]) == 12 and (body["from_date"], body["to_date"]) == ("2026-04-01", "2027-03-31")
    apr, may, jun, jul, aug = body["rows"][:5]
    # Budget: COGS 6,000 / 6,000 / 12,000 (distribution) + Travel 1,000 a month (even). Actual: COGS 5,000 / 0 / 13,000
    # / 500 and Travel 800 / 1,500 / 700 / 1,200.
    assert (float(apr["budget"]), float(apr["actual"]), float(apr["variance"])) == (7000, 5800, 1200)
    assert (float(may["budget"]), float(may["actual"]), float(may["variance"])) == (7000, 1500, 5500)
    assert (float(jun["budget"]), float(jun["actual"]), float(jun["variance"])) == (13000, 13700, -700)
    assert (apr["basis"], jun["basis"]) == ("Actual", "Actual")
    assert float(jun["cumulative_budget"]) == 27000 and float(jun["cumulative_actual"]) == 21000

    # July is half over (15 of 31 days): budget so far 1,000 × 15/31 = 483.87, spent 1,700 → −1,216.13.
    # Pace: 22,700 ÷ 106 days = 214.15 a day; the 16 days left add 3,426.42 → 5,126.42.
    assert jul["basis"] == "Part month + forecast"
    assert (float(jul["actual"]), float(jul["variance"]), float(jul["forecast"])) == (1700, -1216.13, 5126.42)
    # August onward is pure forecast: 214.15 × 31 days. The 999 posted on 1 Aug is after the 'as on' date.
    assert aug["basis"] == "Forecast" and aug["actual"] is None and aug["variance"] is None
    assert float(aug["forecast"]) == 6638.68 and aug["cumulative_actual"] is None
    assert float(body["rows"][11]["cumulative_forecast"]) == 78165.09

    t = body["totals"]
    assert (float(t["annual_budget"]), float(t["budget_to_date"]), float(t["actual_to_date"])) == (36000, 27483.87, 22700)
    assert float(t["variance_to_date"]) == 4783.87
    # Straight line: 22,700 × 365 ÷ 106 = 78,165.09 against a 36,000 budget.
    assert (float(t["forecast_year_end"]), float(t["forecast_variance"])) == (78165.09, -42165.09)
    assert any("straight line" in n for n in body["notes"])


async def test_account_view_flags_projected_overspend_and_shortfall(ctx):
    client, _company, headers = ctx
    await _book(ctx)
    body = await run(client, headers, "budget-vs-actual-monthly", as_of=AS_OF, view="account")

    cogs, sales, travel = body["rows"]  # by account name
    assert [r["account_name"] for r in body["rows"]] == ["Cost of Goods Sold", "Sales", "Travel Expenses"]
    # COGS: 24,000 budgeted and all due by June; 18,500 spent → 5,500 under so far. 18,500 × 365 ÷ 106 = 63,702.83.
    assert (float(cogs["annual_budget"]), float(cogs["budget_to_date"]), float(cogs["actual_to_date"])) == (
        24000, 24000, 18500)
    assert (float(cogs["variance"]), float(cogs["variance_pct"])) == (5500, 22.92)
    assert (float(cogs["forecast_year_end"]), float(cogs["forecast_variance"])) == (63702.83, -39702.83)
    assert cogs["status"] == "Projected overspend"
    # Sales (income): target to date 30,000 + 10,000 × 15/31 = 34,838.71, achieved 25,000 → 28.24% behind.
    assert (sales["type"], float(sales["budget_to_date"]), float(sales["actual_to_date"])) == (
        "Income", 34838.71, 25000)
    assert (float(sales["variance"]), float(sales["variance_pct"])) == (-9838.71, -28.24)
    assert (float(sales["forecast_year_end"]), float(sales["forecast_variance"])) == (86084.91, -33915.09)
    assert sales["status"] == "Projected shortfall"
    # Travel: 3,483.87 allowed so far, 4,200 spent → 20.56% over. 4,200 × 365 ÷ 106 = 14,462.26 against 12,000.
    assert (float(travel["budget_to_date"]), float(travel["variance"]), float(travel["variance_pct"])) == (
        3483.87, -716.13, -20.56)
    assert (float(travel["forecast_year_end"]), float(travel["forecast_variance"])) == (14462.26, -2462.26)
    assert body["totals"] == {"accounts": 3, "projected_overspend": 2, "projected_shortfall": 1}


async def test_income_view_and_a_finished_year(ctx):
    client, _company, headers = ctx
    fy = await _book(ctx)
    body = await run(client, headers, "budget-vs-actual-monthly", as_of=AS_OF, budget_type="income")
    t = body["totals"]
    assert (float(t["annual_budget"]), float(t["budget_to_date"]), float(t["actual_to_date"])) == (
        120000, 34838.71, 25000)
    # For income a positive variance means ahead of target, so this is behind.
    assert (float(t["variance_to_date"]), float(t["forecast_year_end"]), float(t["forecast_variance"])) == (
        -9838.71, 86084.91, -33915.09)
    assert float(body["rows"][0]["budget"]) == 10000 and float(body["rows"][0]["actual"]) == 8000

    # A date past the end of the chosen year is read as the whole year: nothing left to forecast.
    done = await run(client, headers, "budget-vs-actual-monthly", fiscal_year_id=fy["id"], as_of="2028-01-01",
                     view="account")
    assert done["as_of"] == "2027-03-31"
    travel = next(r for r in done["rows"] if r["account_name"] == "Travel Expenses")
    assert (float(travel["actual_to_date"]), float(travel["budget_to_date"])) == (5199, 12000)  # includes the 1 Aug entry
    assert float(travel["forecast_year_end"]) == 5199


async def test_draft_budgets_do_not_count_and_before_the_year_nothing_is_forecast(ctx):
    client, _company, headers = ctx
    fy = await _book(ctx, submit=False)
    body = await run(client, headers, "budget-vs-actual-monthly", as_of=AS_OF)
    assert all(float(r["budget"]) == 0 for r in body["rows"]) and float(body["totals"]["annual_budget"]) == 0
    assert any("No submitted budget" in n for n in body["notes"])

    early = await run(client, headers, "budget-vs-actual-monthly", fiscal_year_id=fy["id"], as_of="2026-01-01")
    assert early["as_of"] == "2026-03-31"  # the day before the year starts
    assert {r["basis"] for r in early["rows"]} == {"Not started"} and early["totals"]["forecast_year_end"] is None


async def test_bad_parameters(ctx):
    client, _company, headers = ctx
    cases = (
        ({"as_of": "2020-01-01"}, 422),                      # no financial year covers it
        ({"fiscal_year_id": str(uuid.uuid4())}, 404),
        ({"view": "week"}, 422),
        ({"budget_type": "profit"}, 422),
        ({"fiscal_year_id": "nope"}, 422),
    )
    for params, status in cases:
        r = await client.get(f"{API}/analytics/reports/budget-vs-actual-monthly", params=params, headers=headers)
        assert r.status_code == status, (params, r.status_code, r.text)
