"""Integration: Asset Movement Schedule, with dates measured from the company's current fiscal year."""

from datetime import date, timedelta

import pytest

from app.services.asset import add_months
from tests.integration.analytics_helpers import API, run
from tests.integration.conftest import coa_account
from tests.integration.test_assets import _category, _fy_start

pytestmark = pytest.mark.asyncio


async def _asset(client, headers, cat, name, gross, start, **extra):
    r = await client.post(
        f"{API}/assets",
        json={"asset_name": name, "asset_category_id": cat["id"], "gross_purchase_amount": str(gross),
              "available_for_use_date": str(start), "purchase_date": str(start), **extra},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    asset = r.json()
    s = await client.post(f"{API}/assets/{asset['id']}/submit", headers=headers)
    assert s.status_code == 200, s.text
    return asset


async def _sell(client, company, headers, asset, on):
    cash = await coa_account(client, company, headers, "Cash")
    gain_loss = await coa_account(client, company, headers, "Gain/Loss on Asset Disposal")
    r = await client.post(
        f"{API}/assets/{asset['id']}/dispose",
        json={"disposal_type": "Sell", "disposal_date": str(on), "sale_amount": "50000",
              "proceeds_account_id": cash["id"], "gain_loss_account_id": gain_loss["id"]},
        headers=headers,
    )
    assert r.status_code == 200, r.text


async def _book(ctx):
    """Period = 1 Jul to 31 Mar of the current fiscal year (fy = its 1 April).

    Machines: A1 120,000 bought at fy, 6 monthly charges of 2,000 posted (2 before the period, 4 in it);
              A2 60,000 bought 1 Aug with 10,000 depreciation already on it.
    Vehicles: A3 120,000 bought at fy with 48,000 depreciation, sold 15 Sep;
              A4 30,000 bought at fy, sold 15 May (gone before the period starts)."""
    client, company, headers = ctx
    fy = _fy_start(date.today())
    machines = await _category(client, company, headers, name="Machines")
    vehicles = await _category(client, company, headers, name="Vehicles")
    a1 = await _asset(client, headers, machines, "Lathe", 120000, fy)
    r = await client.post(f"{API}/assets/{a1['id']}/depreciate", params={"on_date": str(add_months(fy, 6))}, headers=headers)
    assert r.json()["posted_count"] == 6, r.json()
    await _asset(client, headers, machines, "Press", 60000, add_months(fy, 4), opening_accumulated_depreciation="10000")
    a3 = await _asset(client, headers, vehicles, "Van", 120000, fy, opening_accumulated_depreciation="48000")
    await _sell(client, company, headers, a3, add_months(fy, 5).replace(day=15))
    a4 = await _asset(client, headers, vehicles, "Old truck", 30000, fy)
    await _sell(client, company, headers, a4, add_months(fy, 1).replace(day=15))
    return fy, {"from_date": str(add_months(fy, 3)), "to_date": str(add_months(fy, 12) - timedelta(days=1))}


async def test_movement_schedule_rolls_forward_by_category(ctx):
    client, _company, headers = ctx
    _fy, period = await _book(ctx)
    body = await run(client, headers, "asset-movement-schedule", **period)
    rows = {r["category"]: {k: float(v) for k, v in r.items() if k != "category"} for r in body["rows"]}

    assert rows["Machines"] == {
        "gross_opening": 120000, "additions": 60000, "disposals": 0, "gross_closing": 180000,
        "dep_opening": 4000, "dep_brought_in": 10000, "dep_charge": 8000, "dep_on_disposals": 0,
        "dep_closing": 22000, "net_opening": 116000, "net_closing": 158000,
    }
    assert rows["Vehicles"] == {
        "gross_opening": 120000, "additions": 0, "disposals": 120000, "gross_closing": 0,
        "dep_opening": 48000, "dep_brought_in": 0, "dep_charge": 0, "dep_on_disposals": 48000,
        "dep_closing": 0, "net_opening": 72000, "net_closing": 0,
    }
    t = body["totals"]
    assert t["assets"] == 3  # the truck sold before the period is not counted
    assert (float(t["gross_closing"]), float(t["net_opening"]), float(t["net_closing"])) == (180000, 188000, 158000)


async def test_closing_net_block_ties_to_the_fixed_asset_register(ctx):
    client, _company, headers = ctx
    _fy, period = await _book(ctx)
    body = await run(client, headers, "asset-movement-schedule", **period)
    register = (await client.get(f"{API}/asset-reports/fixed-asset-register",
                                 params={"as_of": period["to_date"]}, headers=headers)).json()
    assert sum(float(r["book_value"]) for r in register) == float(body["totals"]["net_closing"])
    for r in body["rows"]:  # every category's columns foot
        assert float(r["gross_closing"]) == float(r["gross_opening"]) + float(r["additions"]) - float(r["disposals"])
        assert float(r["net_closing"]) == float(r["gross_closing"]) - float(r["dep_closing"])


async def test_movement_schedule_empty_and_validation(ctx):
    client, _company, headers = ctx
    body = await run(client, headers, "asset-movement-schedule")
    assert body["rows"] == [] and body["totals"]["assets"] == 0
    r = await client.get(f"{API}/analytics/reports/asset-movement-schedule",
                         params={"from_date": "2026-07-01", "to_date": "2026-06-01"}, headers=headers)
    assert r.status_code == 422
