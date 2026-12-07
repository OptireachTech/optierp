"""Integration: Assets by Location / Custodian and Maintenance Cost per Asset, on the asset schedule fixture."""

from datetime import date

import pytest

from app.services.asset import add_months
from tests.integration.analytics_helpers import API, run
from tests.integration.test_analytics_asset_schedule import _asset, _sell
from tests.integration.test_assets import _category, _fy_start

pytestmark = pytest.mark.asyncio


async def _location(client, headers, name):
    r = await client.post(f"{API}/registry/location", json={"location_name": name}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


async def test_assets_by_location_custodian_and_category(ctx):
    client, company, headers = ctx
    fy = _fy_start(date.today())
    machines = await _category(client, company, headers, name="Machines")
    vehicles = await _category(client, company, headers, name="Vehicles")
    plant, yard = await _location(client, headers, "Plant 1"), await _location(client, headers, "Yard")
    await _asset(client, headers, machines, "Lathe", 120000, fy, location_id=plant["id"], custodian="Ravi", opening_accumulated_depreciation="20000")
    await _asset(client, headers, machines, "Press", 60000, fy, location_id=plant["id"], custodian="Ravi")
    van = await _asset(client, headers, vehicles, "Van", 100000, fy, location_id=yard["id"], custodian="Sita", opening_accumulated_depreciation="40000")
    await _asset(client, headers, vehicles, "Truck", 50000, fy)                                   # no location, no custodian
    gone = await _asset(client, headers, vehicles, "Old van", 30000, fy, location_id=yard["id"])
    await _sell(client, company, headers, gone, add_months(fy, 1).replace(day=15))                # sold before the date

    as_of = str(add_months(fy, 6))
    body = await run(client, headers, "assets-by-location", as_of=as_of)
    rows = {r["name"]: r for r in body["rows"]}
    f = lambda name, key: float(rows[name][key])  # noqa: E731
    assert (rows["Plant 1"]["assets"], f("Plant 1", "gross_cost"), f("Plant 1", "net_book_value")) == (2, 180000, 160000)
    assert rows["Plant 1"]["assets_listed"] == "Lathe, Press"
    assert (rows["Yard"]["assets"], f("Yard", "net_book_value")) == (1, 60000)               # the sold van is not held
    assert (rows["(No location)"]["assets"], f("(No location)", "net_book_value")) == (1, 50000)
    assert f("Plant 1", "share_pct") == pytest.approx(59.26)  # 160,000 of 270,000
    assert [r["name"] for r in body["rows"]] == ["Plant 1", "Yard", "(No location)"]
    t = body["totals"]
    assert (t["assets"], float(t["net_book_value"]), t["without_location"]) == (4, 270000, 1)

    by_person = {r["name"]: r for r in (await run(client, headers, "assets-by-location", group_by="custodian", as_of=as_of))["rows"]}
    assert (by_person["Ravi"]["assets"], float(by_person["Ravi"]["net_book_value"])) == (2, 160000) and "(No custodian)" in by_person
    by_category = {r["name"]: r for r in (await run(client, headers, "assets-by-location", group_by="category", as_of=as_of))["rows"]}
    assert float(by_category["Vehicles"]["net_book_value"]) == 110000 and van["id"]
    # Before anything was bought, nothing is held.
    assert (await run(client, headers, "assets-by-location", as_of=str(add_months(fy, -1))))["rows"] == []


async def test_maintenance_cost_per_asset(ctx):
    client, company, headers = ctx
    fy = _fy_start(date.today())
    machines = await _category(client, company, headers, name="Machines")
    lathe = await _asset(client, headers, machines, "Lathe", 120000, fy)
    press = await _asset(client, headers, machines, "Press", 60000, fy)
    await _asset(client, headers, machines, "Idle", 10000, fy)

    async def log(asset, kind, day, cost, status="Completed"):
        r = await client.post(f"{API}/registry/asset-maintenance", json={
            "asset_id": asset["id"], "maintenance_type": kind, "maintenance_date": str(day), "cost": cost, "status": status},
            headers=headers)
        assert r.status_code == 201, r.text

    start = add_months(fy, 1)
    await log(lathe, "Repair", start, 6000)
    await log(lathe, "Repair", add_months(fy, 2), 3000)
    await log(lathe, "Preventive", add_months(fy, 3), 1000)
    await log(press, "Inspection", start, 500)
    await log(press, "Repair", add_months(fy, 4), 9999, status="Cancelled")   # cancelled: ignored
    period = {"from_date": str(fy), "to_date": str(add_months(fy, 12))}

    body = await run(client, headers, "asset-maintenance-cost", **period)
    lathe_row, press_row = body["rows"]
    f = lambda row, key: float(row[key])  # noqa: E731
    assert (lathe_row["asset_name"], lathe_row["events"], lathe_row["repairs"], f(lathe_row, "repair_cost"), f(lathe_row, "planned_cost")) == (
        "Lathe", 3, 2, 9000, 1000)
    assert (f(lathe_row, "total_cost"), f(lathe_row, "cost_pct_of_asset"), lathe_row["last_maintenance"]) == (
        10000, 8.33, str(add_months(fy, 3)))
    assert (press_row["asset_name"], f(press_row, "total_cost"), f(press_row, "planned_cost"), press_row["repairs"]) == ("Press", 500, 500, 0)
    t = body["totals"]
    assert (t["assets_maintained"], float(t["total_cost"]), float(t["repair_cost"]), float(t["planned_cost"])) == (2, 10500, 9000, 1500)
    assert (await run(client, headers, "asset-maintenance-cost", from_date=str(add_months(fy, 8)), to_date=str(add_months(fy, 9))))["rows"] == []


async def test_asset_ops_empty_and_validation(ctx):
    client, _company, headers = ctx
    assert (await run(client, headers, "assets-by-location"))["rows"] == []
    assert (await run(client, headers, "asset-maintenance-cost"))["rows"] == []
    for report, params in (("assets-by-location", {"group_by": "weather"}), ("asset-maintenance-cost", {"top_n": "0"}),
                           ("asset-maintenance-cost", {"from_date": "2026-07-01", "to_date": "2026-06-01"})):
        r = await client.get(f"{API}/analytics/reports/{report}", params=params, headers=headers)
        assert r.status_code == 422, (report, params)
