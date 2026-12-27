"""Integration: HSN Summary, TDS Default Watch and the Statutory Due-Date Calendar, with hand-computed numbers."""

import uuid

import pytest

from tests.integration.analytics_flow import purchase_bill, stocked_item
from tests.integration.analytics_helpers import API, customer, purchase_invoice, run, sales_invoice, supplier, tenant_session
from tests.integration.test_analytics_pricing import _sell
from tests.integration.test_analytics_tax_reports import _tds_book
from tests.integration.test_module03_05_supply_chain import make_item

pytestmark = pytest.mark.asyncio

JUNE = {"from_date": "2026-06-01", "to_date": "2026-06-30"}


async def _seed_hsn():
    from app.core.database import async_session_factory
    from app.models.core import HsnCode

    async with async_session_factory() as db:
        db.add_all([HsnCode(hsn_code="8418", description="Refrigerators", gst_rate=18, gst_treatment="Taxable"),
                    HsnCode(hsn_code="1006", description="Rice", gst_rate=5, gst_treatment="Taxable")])
        await db.commit()


async def test_hsn_summary_by_code_and_rate(ctx):
    client, _company, headers = ctx
    await _seed_hsn()
    wh, fridge = await stocked_item(client, headers, "FRIDGE", 10, 300, day="2026-05-01")
    rice = await make_item(client, headers, "RICE", wh["id"], hsn_sac_code="1006")
    odd = await make_item(client, headers, "ODD", wh["id"], hsn_sac_code="9999")
    fridge_hsn = await client.patch(f"{API}/items/{fridge['id']}", json={"hsn_sac_code": "8418"}, headers=headers)
    assert fridge_hsn.status_code == 200, fridge_hsn.text
    cust = await customer(client, headers, "Asha Traders")
    await _sell(client, headers, cust["id"], "2026-06-03", fridge, 2, 1000)     # 2,000
    await _sell(client, headers, cust["id"], "2026-06-10", fridge, 1, 1000)     # 1,000
    await _sell(client, headers, cust["id"], "2026-06-12", rice, 10, 100)       # 1,000 at 5%
    await _sell(client, headers, cust["id"], "2026-06-14", odd, 1, 700)         # a code the master does not know
    await sales_invoice(client, headers, cust["id"], "2026-06-15", 500, item_name="Custom job")  # no code at all

    body = await run(client, headers, "hsn-summary", **JUNE)
    got = [(r["hsn"], float(r["taxable_value"]), r["rate"], None if r["tax"] is None else float(r["tax"]), r["issue"]) for r in body["rows"]]
    assert got == [
        ("8418", 3000, "18%", 540, None),
        ("1006", 1000, "5%", 50, None),
        ("9999", 700, None, None, "Code not found in the HSN master"),
        ("(No HSN / SAC code)", 500, None, None, "No HSN / SAC code on these lines"),
    ]
    assert (body["rows"][0]["invoices"], body["rows"][0]["lines"], body["rows"][0]["digits"]) == (2, 2, 4)
    t = body["totals"]
    assert (t["hsn_codes"], float(t["taxable_value"]), float(t["tax_at_master_rate"]), float(t["taxable_without_rate"]), t["lines_without_hsn"]) == (
        3, 5200, 590, 1200, 1)

    by_rate = await run(client, headers, "hsn-summary", view="rate", **JUNE)
    assert [(r["rate"], float(r["taxable_value"]), r["hsn_codes"], float(r["share_pct"])) for r in by_rate["rows"]] == [
        ("5%", 1000, 1, 19.23), ("18%", 3000, 1, 57.69), ("Not in HSN master", 1200, 2, 23.08)]
    # The purchase side reads purchase invoices.
    sup = await supplier(client, headers, "Cool Parts")
    await purchase_bill(client, headers, sup["id"], fridge, 4, 250, "2026-06-20")
    bought = await run(client, headers, "hsn-summary", side="purchase", **JUNE)
    assert [(r["hsn"], float(r["taxable_value"]), float(r["tax"])) for r in bought["rows"]] == [("8418", 1000, 180)]


async def test_tds_default_watch_flags_missing_pan_and_untaxed_billing(ctx):
    from sqlalchemy import update

    from app.models.accounts import PurchaseInvoice

    client, company, headers = ctx
    iron = await supplier(client, headers, "Iron Co", tax_id="27AABCU9603R1ZX")
    wood = await supplier(client, headers, "Wood Co")                       # no GSTIN, so no PAN on record
    steel = await supplier(client, headers, "Steel Ltd", tax_id="29AAACS1234F1Z5")
    tiny = await supplier(client, headers, "Tiny Works", tax_id="33AAAPT5678K1Z2")
    await purchase_invoice(client, headers, iron["id"], "2026-06-05", 150000)
    await purchase_invoice(client, headers, wood["id"], "2026-06-06", 50000)
    paid = await purchase_invoice(client, headers, steel["id"], "2026-06-07", 200000)
    await purchase_invoice(client, headers, tiny["id"], "2026-06-08", 10000)
    async with tenant_session(company["id"]) as db:
        await db.execute(update(PurchaseInvoice).where(PurchaseInvoice.id == uuid.UUID(paid["id"])).values(tax_withholding_amount=4000))
        await db.commit()

    body = await run(client, headers, "tds-default-watch", **JUNE)
    iron_row, wood_row = body["rows"]
    assert (iron_row["supplier"], iron_row["pan"], float(iron_row["billed"]), float(iron_row["tds_deducted"])) == ("Iron Co", "AABCU9603R", 150000, 0)
    assert iron_row["flags"] == "Billed above 100000.00 with no TDS deducted"
    assert (wood_row["supplier"], wood_row["pan"], wood_row["flags"]) == ("Wood Co", None, "No PAN on record (higher TDS rate applies)")
    t = body["totals"]
    assert (t["suppliers_listed"], t["without_pan"], t["billed_without_tds"], float(t["total_billed"])) == (2, 1, 1, 200000)

    everything = await run(client, headers, "tds-default-watch", show_all="true", **JUNE)
    steel_row = next(r for r in everything["rows"] if r["supplier"] == "Steel Ltd")
    assert (float(steel_row["tds_deducted"]), float(steel_row["effective_rate_pct"]), steel_row["flags"]) == (4000, 2, None)
    assert len(everything["rows"]) == 4
    strict = await run(client, headers, "tds-default-watch", annual_threshold=40000, **JUNE)
    assert next(r for r in strict["rows"] if r["supplier"] == "Wood Co")["flags"].endswith("Billed above 40000.00 with no TDS deducted")


async def test_statutory_calendar_lists_the_usual_deadlines_with_status(ctx):
    client, _company, headers = ctx
    body = await run(client, headers, "statutory-calendar", as_of="2026-07-05", days_ahead=30, days_back=30)
    got = [(r["due_date"], r["area"], r["status"]) for r in body["rows"]]
    assert got == [
        ("2026-06-07", "TDS / TCS", "Overdue"), ("2026-06-11", "GST", "Overdue"), ("2026-06-15", "Income tax", "Overdue"),
        ("2026-06-20", "GST", "Overdue"), ("2026-07-07", "TDS / TCS", "Due within 7 days"), ("2026-07-11", "GST", "Due within 7 days"),
        ("2026-07-20", "GST", "Upcoming"), ("2026-07-31", "Income tax", "Upcoming"), ("2026-07-31", "TDS", "Upcoming"),
    ]
    assert body["rows"][0]["obligation"] == "Deposit TDS / TCS deducted in May 2026" and body["rows"][0]["days_left"] == -28
    assert any(r["obligation"].startswith("GSTR-3B for June 2026") for r in body["rows"])
    t = body["totals"]
    assert (t["deadlines"], t["overdue"], t["due_within_7_days"]) == (9, 4, 2)


async def test_statutory_calendar_shows_returns_marked_filed(ctx):
    client, _company, headers = ctx
    for key, filed_on, ref in (("GSTR3B:2026-05", "2026-06-19", "AA270626123456"), ("GSTR1:2026-06", "2026-07-02", None)):
        r = await client.post(f"{API}/compliance/filing-marks", json={"obligation_key": key, "filed_on": filed_on, "reference": ref},
                              headers=headers)
        assert r.status_code == 201, r.text
    body = await run(client, headers, "statutory-calendar", as_of="2026-07-05", days_ahead=30, days_back=30)
    by_key = {r["obligation_key"]: r for r in body["rows"] if r["obligation_key"]}
    assert (by_key["GSTR3B:2026-05"]["status"], by_key["GSTR3B:2026-05"]["filed"]) == ("Filed", "19 Jun 2026 · AA270626123456")
    assert (by_key["GSTR1:2026-06"]["status"], by_key["GSTR1:2026-06"]["filed"]) == ("Filed", "02 Jul 2026")
    assert by_key["GSTR1:2026-05"]["status"] == "Overdue" and by_key["GSTR1:2026-05"]["filed"] is None
    assert by_key["TDSRET:2026-Q1"]["due_date"] == "2026-07-31"
    assert (body["totals"]["overdue"], body["totals"]["due_within_7_days"]) == (3, 1)   # 4 and 2 before the marks


async def test_statutory_calendar_includes_unpaid_tds(ctx):
    client, _company, headers = ctx
    await _tds_book(ctx)   # 500 of August's TDS and 2,000 of September's are still unpaid
    body = await run(client, headers, "statutory-calendar", as_of="2026-10-20", days_ahead=10, days_back=30)
    owed = [(r["obligation"], float(r["amount"]), r["status"]) for r in body["rows"] if r["amount"] is not None]
    assert [(o[1], o[2]) for o in owed] == [(500, "Overdue"), (2000, "Overdue")]  # August's is pinned to the start of the window
    assert "August 2026" in owed[0][0] and "September 2026" in owed[1][0]
    assert float(body["totals"]["tds_still_to_deposit"]) == 2500


async def test_compliance_reports_empty_and_validation(ctx):
    client, _company, headers = ctx
    assert (await run(client, headers, "hsn-summary", **JUNE))["rows"] == []
    assert (await run(client, headers, "tds-default-watch", **JUNE))["rows"] == []
    assert len((await run(client, headers, "statutory-calendar", as_of="2026-07-05"))["rows"]) > 0   # rule-based, never empty
    for report, params in (("hsn-summary", {"side": "both"}), ("hsn-summary", {"view": "weekly"}),
                           ("tds-default-watch", {"annual_threshold": "0"}), ("statutory-calendar", {"days_ahead": "0"}),
                           ("statutory-calendar", {"days_back": "-1"}),
                           ("hsn-summary", {"from_date": "2026-07-01", "to_date": "2026-06-01"})):
        r = await client.get(f"{API}/analytics/reports/{report}", params=params, headers=headers)
        assert r.status_code == 422, (report, params)
    r = await client.get(f"{API}/analytics/reports/e-invoice-status", headers=headers)
    assert r.status_code == 200 and r.json()["status"] == "not_tracked"
