"""Integration: Sales / Purchase Returns Analysis and Supplier Concentration, with hand-computed numbers."""

import pytest

from tests.integration.analytics_helpers import API, run, supplier
from tests.integration.test_analytics_trade_analysis import _group, _item, _line_invoice, _sales_book

pytestmark = pytest.mark.asyncio

Q2 = {"from_date": "2026-07-01", "to_date": "2026-09-30"}


async def test_sales_returns_against_what_was_invoiced(ctx):
    client, _company, headers = ctx
    await _sales_book(ctx)  # Q2: Asha 6,000 invoiced and a 500 credit note; Bala 2,000; Chitra 2,000
    body = await run(client, headers, "sales-returns-analysis", **Q2)

    [asha] = body["rows"]  # only customers with returns are listed
    assert asha["name"] == "Asha Traders"
    assert (float(asha["invoiced"]), float(asha["returned"]), float(asha["return_pct"])) == (6000, 500, 8.33)
    assert (float(asha["returned_qty"]), asha["notes"], float(asha["share_pct"])) == (1, 1, 100)
    t = body["totals"]
    assert (float(t["invoiced"]), float(t["returned"]), float(t["return_pct"]), t["notes"], t["members"]) == (
        10000, 500, 5, 1, 1)

    by_item = await run(client, headers, "sales-returns-analysis", group_by="item", **Q2)
    [gear] = by_item["rows"]
    assert (gear["name"], float(gear["invoiced"]), float(gear["returned"]), float(gear["returned_qty"])) == (
        "GEAR", 6000, 500, 1)
    # The Q1 window has sales but no returns.
    quiet = await run(client, headers, "sales-returns-analysis", from_date="2026-04-01", to_date="2026-06-30")
    assert quiet["rows"] == [] and float(quiet["totals"]["invoiced"]) == 5000 and float(quiet["totals"]["returned"]) == 0
    # The totals tie to the net figure of Sales Analysis: invoiced less returned.
    net = await run(client, headers, "sales-analysis", compare="none", **Q2)
    assert float(net["totals"]["total_value"]) == 10000 - 500


async def test_purchase_returns_and_the_percentage_can_exceed_the_invoiced_amount(ctx):
    client, _company, headers = ctx
    iron, wood = await supplier(client, headers, "Iron Co"), await supplier(client, headers, "Wood Co")
    metal = await _group(client, headers, "Metals")
    bar = await _item(client, headers, "BAR", metal["id"])
    big = await _line_invoice(client, headers, "supplier_id", iron["id"], "2026-08-10", bar, 300, qty=20, path="purchase-invoices")
    await _line_invoice(client, headers, "supplier_id", iron["id"], "2026-08-20", bar, 300, qty=5, path="purchase-invoices",
                        is_return=True, return_against_id=big["id"])  # 1,500 sent back
    await _line_invoice(client, headers, "supplier_id", wood["id"], "2026-08-15", bar, 150, qty=10, path="purchase-invoices")

    body = await run(client, headers, "purchase-returns-analysis", **Q2)
    [iron_row] = body["rows"]
    assert iron_row["name"] == "Iron Co"
    assert (float(iron_row["invoiced"]), float(iron_row["returned"]), float(iron_row["return_pct"])) == (6000, 1500, 25)
    assert (float(iron_row["returned_qty"]), iron_row["notes"]) == (5, 1)
    t = body["totals"]
    assert (float(t["invoiced"]), float(t["returned"]), float(t["return_pct"])) == (7500, 1500, 20)

    # A later window holds the note's month but not the invoice's: returned with nothing invoiced to compare against.
    late = await run(client, headers, "purchase-returns-analysis", from_date="2026-08-18", to_date="2026-08-31")
    [row] = late["rows"]
    assert float(row["invoiced"]) == 0 and row["return_pct"] is None and float(row["returned"]) == 1500


async def test_returns_reports_validate_and_handle_an_empty_ledger(ctx):
    client, _company, headers = ctx
    for report in ("sales-returns-analysis", "purchase-returns-analysis"):
        empty = await run(client, headers, report, **Q2)
        assert empty["rows"] == [] and empty["totals"]["return_pct"] is None
        for params in ({"top_n": "0"}, {"group_by": "weather"}, {"from_date": "2026-09-30", "to_date": "2026-07-01"}):
            r = await client.get(f"{API}/analytics/reports/{report}", params=params, headers=headers)
            assert r.status_code == 422, (report, params, r.text)


async def test_supplier_concentration_ranks_spend_and_finds_single_source_items(ctx):
    client, _company, headers = ctx
    iron, wood = await supplier(client, headers, "Iron Co"), await supplier(client, headers, "Wood Co")
    metal = await _group(client, headers, "Metals")
    bar, nail = await _item(client, headers, "BAR", metal["id"]), await _item(client, headers, "NAIL", metal["id"])
    inv = dict(path="purchase-invoices")
    await _line_invoice(client, headers, "supplier_id", iron["id"], "2026-08-10", bar, 300, qty=20, **inv)   # 6,000
    await _line_invoice(client, headers, "supplier_id", iron["id"], "2026-08-12", nail, 100, qty=10, **inv)  # 1,000
    await _line_invoice(client, headers, "supplier_id", wood["id"], "2026-08-15", bar, 50, qty=10, **inv)    # 500
    from tests.integration.analytics_helpers import purchase_invoice
    await purchase_invoice(client, headers, wood["id"], "2026-08-16", 1000, item_name="Plank")               # free text

    body = await run(client, headers, "supplier-concentration", **Q2)
    iron_row, wood_row = body["rows"]
    # Iron 7,000 and Wood 1,500 of 8,500: 82.35% and 17.65%. The supplier that crosses 80% is still class A.
    assert (iron_row["supplier_name"], float(iron_row["spend"]), float(iron_row["share_pct"]), iron_row["abc_class"]) == (
        "Iron Co", 7000, 82.35, "A")
    assert (float(wood_row["share_pct"]), float(wood_row["cumulative_pct"]), wood_row["abc_class"]) == (17.65, 100, "B")
    t = body["totals"]
    assert (float(t["total_spend"]), t["suppliers"], float(t["top_1_share"]), float(t["top_5_share"])) == (8500, 2, 82.35, 100)
    assert float(t["hhi"]) == pytest.approx(7093.43, abs=0.01)  # 82.35² + 17.65²
    # BAR has two suppliers; NAIL has only Iron Co; the free-text Plank has no item record, so it is not checked.
    assert (t["single_source_items"], float(t["single_source_spend"])) == (1, 1000)

    singles = await run(client, headers, "supplier-concentration", view="single_source_items", **Q2)
    [row] = singles["rows"]
    assert (row["item_name"], row["supplier_name"], float(row["spend"]), row["invoices"]) == ("NAIL", "Iron Co", 1000, 1)
    assert float(row["supplier_share_pct"]) == 14.29  # 1,000 of Iron Co's 7,000


async def test_supplier_concentration_empty_and_validation(ctx):
    client, _company, headers = ctx
    empty = await run(client, headers, "supplier-concentration", **Q2)
    assert empty["rows"] == [] and empty["totals"]["hhi"] is None and empty["totals"]["top_1_share"] is None
    for params in ({"top_n": "0"}, {"view": "ranking"}, {"from_date": "2026-09-30", "to_date": "2026-07-01"}):
        r = await client.get(f"{API}/analytics/reports/supplier-concentration", params=params, headers=headers)
        assert r.status_code == 422, (params, r.text)
