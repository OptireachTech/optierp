"""Integration: Book vs Tax Depreciation, on the same fixture as the Asset Movement Schedule test.

Financial year = the company's current one (fy = its 1 April). Machines (tax block PLANT_15): Lathe 120,000 with 6
monthly charges of 2,000 posted, Press 60,000 bought in August with 10,000 already depreciated -> book depreciation
12,000, closing book value 158,000. Vehicles (block MOTOR_15): both sold within the year -> nothing left in the books.
Furniture has no tax block: one 10,000 desk bought at fy, nothing depreciated."""

import uuid
from datetime import date

import pytest

from app.services.asset import add_months
from tests.integration.analytics_helpers import API, run, tenant_session
from tests.integration.test_analytics_asset_schedule import _asset, _sell
from tests.integration.test_assets import _category, _fy_start

pytestmark = pytest.mark.asyncio


def _ay(fy: date) -> str:
    return f"{fy.year + 1}-{(fy.year + 2) % 100:02d}"


async def _register(company_id, ay, block, rate, opening, additions, dep, closing, additional=0):
    from app.models.tax_corporate import TaxDepreciationRegister

    async with tenant_session(company_id) as db:
        db.add(TaxDepreciationRegister(
            company_id=uuid.UUID(company_id), ay_code=ay, block_code=block, rate_percent=rate, opening_wdv=opening,
            additions_full=additions, depreciation_amount=dep, additional_depreciation_amount=additional,
            closing_wdv=closing))
        await db.commit()


async def _book(ctx):
    client, company, headers = ctx
    fy = _fy_start(date.today())
    machines = await _category(client, company, headers, name="Machines", tax_block_code="PLANT_15")
    vehicles = await _category(client, company, headers, name="Vehicles", tax_block_code="MOTOR_15")
    furniture = await _category(client, company, headers, name="Furniture")
    a1 = await _asset(client, headers, machines, "Lathe", 120000, fy)
    r = await client.post(f"{API}/assets/{a1['id']}/depreciate", params={"on_date": str(add_months(fy, 6))}, headers=headers)
    assert r.json()["posted_count"] == 6, r.json()
    await _asset(client, headers, machines, "Press", 60000, add_months(fy, 4), opening_accumulated_depreciation="10000")
    van = await _asset(client, headers, vehicles, "Van", 120000, fy, opening_accumulated_depreciation="48000")
    await _sell(client, company, headers, van, add_months(fy, 5).replace(day=15))
    await _asset(client, headers, furniture, "Desk", 10000, fy)
    # Tax side: plant block opening 200,000 + 60,000 added, depreciation 39,000 (15% of 260,000) incl. 4,000 additional.
    await _register(company["id"], _ay(fy), "PLANT_15", 15, 200000, 60000, 35000, 221000, additional=4000)
    await _register(company["id"], _ay(fy), "MOTOR_15", 15, 50000, 0, 7500, 42500)
    await _register(company["id"], _ay(fy), "BUILDING_10", 10, 80000, 0, 8000, 72000)  # no asset category linked
    return fy


async def test_book_and_tax_depreciation_are_matched_by_tax_block(ctx):
    client, _company, headers = ctx
    fy = await _book(ctx)
    body = await run(client, headers, "book-vs-tax-depreciation", ay_code=_ay(fy))

    assert body["from_date"] == str(fy) and body["to_date"] == str(date(fy.year + 1, 3, 31))
    rows = {r["tax_block"]: r for r in body["rows"]}
    f = lambda row, key: float(row[key])  # noqa: E731

    plant = rows["PLANT_15"]
    assert plant["categories"] == "Machines"
    assert (f(plant, "book_depreciation"), f(plant, "tax_depreciation"), f(plant, "depreciation_difference")) == (12000, 39000, -27000)
    # Book value: Lathe 120,000 - 12,000 + Press 60,000 - 10,000 = 158,000, against the block's WDV of 221,000.
    assert (f(plant, "book_value"), f(plant, "tax_value"), f(plant, "value_difference")) == (158000, 221000, 63000)
    assert plant["note"] is None

    motor = rows["MOTOR_15"]  # the van was sold in the year, so the books hold nothing, the block still has WDV
    assert (f(motor, "book_depreciation"), f(motor, "tax_depreciation"), f(motor, "book_value"), f(motor, "tax_value")) == (0, 7500, 0, 42500)

    building = rows["BUILDING_10"]
    assert building["categories"] is None and (f(building, "tax_value"), f(building, "book_value")) == (72000, 0)

    desk = rows["(No tax block set)"]
    assert (desk["categories"], f(desk, "book_value"), f(desk, "tax_depreciation")) == ("Furniture", 10000, 0)
    assert desk["note"] == "Set a tax block on the asset category"
    assert body["rows"][-1]["tax_block"] == "(No tax block set)"  # always listed last

    t = body["totals"]
    assert (f(t, "book_depreciation"), f(t, "tax_depreciation"), f(t, "depreciation_difference")) == (12000, 54500, -42500)
    assert (f(t, "book_value"), f(t, "tax_value"), f(t, "value_difference")) == (168000, 335500, 167500)


async def test_default_year_is_the_latest_with_a_tax_register(ctx):
    client, _company, headers = ctx
    fy = await _book(ctx)
    body = await run(client, headers, "book-vs-tax-depreciation")
    assert body["filters"]["ay_code"] == _ay(fy)
    # A year with no register shows the books only and says so.
    other = await run(client, headers, "book-vs-tax-depreciation", ay_code=f"{fy.year + 5}-{(fy.year + 6) % 100:02d}")
    assert all(r["tax_depreciation"] in ("0.00", 0) or float(r["tax_depreciation"]) == 0 for r in other["rows"])


async def test_empty_company_and_bad_ay_code(ctx):
    client, _company, headers = ctx
    body = await run(client, headers, "book-vs-tax-depreciation")
    assert body["rows"] == [] and float(body["totals"]["tax_value"]) == 0
    for code in ("2027", "2027-29", "27-28", "abcd-ef"):
        r = await client.get(f"{API}/analytics/reports/book-vs-tax-depreciation", params={"ay_code": code}, headers=headers)
        assert r.status_code == 422, (code, r.text)
