"""Integration: Production Cost Variance, with a price movement between creating and finishing a Work Order."""

import pytest

from tests.integration.analytics_helpers import API, run
from tests.integration.conftest import coa_account
from tests.integration.test_manufacturing import _combo_bom, make_warehouse, receive

pytestmark = pytest.mark.asyncio

PERIOD = {"from_date": "2026-06-01", "to_date": "2026-06-30"}


async def _work_order(client, company, headers, bom, wh, qty, start):
    op_acct = await coa_account(client, company, headers, "Expenses Included In Valuation")
    r = await client.post(
        f"{API}/work-orders",
        json={"bom_id": bom["id"], "qty": qty, "source_warehouse_id": wh["id"], "fg_warehouse_id": wh["id"],
              "operating_cost_account_id": op_acct["id"], "planned_start_date": start},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    wo = r.json()
    s = await client.post(f"{API}/work-orders/{wo['id']}/submit", headers=headers)
    assert s.status_code == 200, s.text
    return wo


async def _finish(client, headers, wo, qty, on):
    r = await client.post(f"{API}/work-orders/{wo['id']}/finish", json={"qty": qty, "posting_date": on}, headers=headers)
    assert r.status_code == 200, r.text


async def _setup(ctx):
    client, company, headers = ctx
    wh = await make_warehouse(client, headers, "Main Store")
    cooler, stand, combo, bom = await _combo_bom(client, headers, wh)  # 1 combo = 1 cooler @4000 + 1 stand @500
    await client.post(f"{API}/boms/{bom['id']}/submit", headers=headers)
    await receive(client, headers, cooler["id"], wh["id"], "10", "4000", "2026-06-01")
    await receive(client, headers, stand["id"], wh["id"], "10", "500", "2026-06-01")
    return client, company, headers, wh, cooler, stand, bom


async def test_price_variance_when_materials_cost_more_than_the_recipe(ctx):
    client, company, headers, wh, cooler, _stand, bom = await _setup(ctx)
    wo = await _work_order(client, company, headers, bom, wh, "10", "2026-06-02")
    # Ten more coolers arrive at 4,400: the moving average becomes (10×4,000 + 10×4,400) ÷ 20 = 4,200.
    await receive(client, headers, cooler["id"], wh["id"], "10", "4400", "2026-06-02")
    await _finish(client, headers, wo, "10", "2026-06-03")

    body = await run(client, headers, "production-cost-variance", **PERIOD)
    [row] = body["rows"]
    assert row["work_order"] == wo["name"] and row["item"] == "AC-COMBO" and float(row["produced_qty"]) == 10
    assert float(row["standard_material"]) == 45000      # 10 × (4,000 + 500)
    assert float(row["actual_material"]) == 47000        # 10 × 4,200 + 10 × 500
    assert float(row["usage_variance"]) == 0 and float(row["price_variance"]) == 2000
    assert float(row["total_variance"]) == 2000 and float(row["variance_pct"]) == pytest.approx(4.44)
    assert float(row["operating_cost"]) == 2000 and row["status"] == "Over standard"
    t = body["totals"]
    assert (t["work_orders"], float(t["total_variance"]), t["orders_over_standard"]) == (1, 2000, 1)


async def test_an_order_at_standard_cost_shows_no_variance_and_can_be_filtered_out(ctx):
    client, company, headers, wh, _cooler, _stand, bom = await _setup(ctx)
    wo = await _work_order(client, company, headers, bom, wh, "4", "2026-06-02")
    await _finish(client, headers, wo, "4", "2026-06-05")
    body = await run(client, headers, "production-cost-variance", **PERIOD)
    [row] = body["rows"]
    assert float(row["standard_material"]) == float(row["actual_material"]) == 18000  # 4 × 4,500
    assert float(row["total_variance"]) == 0 and row["status"] == "On standard"

    adverse = await run(client, headers, "production-cost-variance", only_adverse="true", **PERIOD)
    assert adverse["rows"] == [] and adverse["totals"]["work_orders"] == 0


async def test_a_partial_finish_compares_against_the_standard_for_what_was_made(ctx):
    client, company, headers, wh, _cooler, _stand, bom = await _setup(ctx)
    wo = await _work_order(client, company, headers, bom, wh, "10", "2026-06-02")
    await _finish(client, headers, wo, "3", "2026-06-05")
    [row] = (await run(client, headers, "production-cost-variance", **PERIOD))["rows"]
    assert float(row["produced_qty"]) == 3
    assert float(row["standard_material"]) == float(row["actual_material"]) == 13500  # 3 × 4,500
    assert float(row["operating_cost"]) == 600  # 3 × 200


async def test_period_filter_and_validation(ctx):
    client, company, headers, wh, _cooler, _stand, bom = await _setup(ctx)
    wo = await _work_order(client, company, headers, bom, wh, "2", "2026-06-02")
    await _finish(client, headers, wo, "2", "2026-06-05")
    later = await run(client, headers, "production-cost-variance", from_date="2026-07-01", to_date="2026-07-31")
    assert later["rows"] == []
    r = await client.get(f"{API}/analytics/reports/production-cost-variance",
                         params={"from_date": "2026-07-01", "to_date": "2026-06-01"}, headers=headers)
    assert r.status_code == 422
