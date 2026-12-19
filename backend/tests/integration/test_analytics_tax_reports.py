"""Integration: ITC at Risk and TDS Payable vs Deposited, with hand-computed numbers."""

import uuid
from datetime import date

import pytest

from app.services.reports.tds import challan_due
from tests.integration.analytics_helpers import API, je, run, tenant_session
from tests.integration.conftest import coa_account
from tests.integration.test_gst_returns import _gst_company, _item, _seed_hsn, _warehouse

pytestmark = pytest.mark.asyncio


async def test_challan_due_dates():
    assert challan_due(date(2026, 7, 1)) == date(2026, 8, 7)
    assert challan_due(date(2026, 12, 1)) == date(2027, 1, 7)  # year rolls over
    assert challan_due(date(2027, 3, 1)) == date(2027, 4, 30)  # March is the exception


# --- I2 ITC at Risk --------------------------------------------------------------------------


async def _purchase(client, headers, item, supplier_id, posting_date, rate, bill_no, taxes=None):
    r = await client.post(
        f"{API}/purchase-invoices",
        json={"supplier_id": supplier_id, "posting_date": posting_date, "bill_no": bill_no,
              "items": [{"item_id": item["id"], "item_name": "FRIDGE", "qty": 1, "rate": rate}],
              **({"taxes": taxes} if taxes else {})},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    s = await client.post(f"{API}/purchase-invoices/{r.json()['id']}/submit", headers=headers)
    assert s.status_code == 200, s.text
    return s.json()


async def _itc_book(ctx):
    """As on 31 Dec 2026. Every bill carries 18% GST.
    C-1    1-Dec  1,000 from an unregistered supplier, GST keyed in by hand
                                                       -> ITC 180, GSTIN missing (all at risk)
    B-WARN 12-Jul 8,000 unpaid, 172 days old           -> ITC 1,440, reaches 180 days in 8 days (warning)
    B-OLD  1-May  5,000 half paid, 244 days old        -> ITC 900, half unpaid -> 450 to reverse
    B-PAID 20-Jul 3,000 paid in full                   -> no risk"""
    client, base_headers = ctx[0], ctx[2]
    company, h = await _gst_company(client, base_headers)
    await _seed_hsn()
    item = await _item(client, h, await _warehouse(client, h))
    vendor = (await client.post(f"{API}/suppliers", json={"supplier_name": "Vendor", "tax_id": "27ZZZZZ1234Z1Z5"},
                                headers=h)).json()
    cash_vendor = (await client.post(f"{API}/suppliers", json={"supplier_name": "Cash Vendor"}, headers=h)).json()
    group = await coa_account(client, company, h, "Bank Accounts")
    bank = (await client.post(f"{API}/accounts", json={"account_name": "HDFC Current",
                             "parent_account_id": group["id"], "account_type": "Bank"}, headers=h)).json()

    # A bill from a supplier with no GSTIN carries no GST by default; this one has it typed in.
    input_gst = await coa_account(client, company, h, "Input GST")
    await _purchase(client, h, item, cash_vendor["id"], "2026-12-01", "1000", "C-1",
                    taxes=[{"charge_type": "On Net Total", "rate": 18, "account_head_id": input_gst["id"],
                            "description": "Input GST"}])
    await _purchase(client, h, item, vendor["id"], "2026-07-12", "8000", "B-WARN")
    old = await _purchase(client, h, item, vendor["id"], "2026-05-01", "5000", "B-OLD")
    paid = await _purchase(client, h, item, vendor["id"], "2026-07-20", "3000", "B-PAID")
    for inv, amount in ((old, 2950), (paid, 3540)):
        r = await client.post(f"{API}/payment-entries", json={
            "posting_date": "2026-08-01", "payment_type": "Pay", "party_type": "Supplier",
            "party_id": vendor["id"], "paid_from_id": bank["id"], "paid_amount": amount,
            "references": [{"reference_doctype": "Purchase Invoice", "reference_id": inv["id"],
                            "allocated_amount": amount}]}, headers=h)
        assert r.status_code == 201, r.text
        assert (await client.post(f"{API}/payment-entries/{r.json()['id']}/submit", headers=h)).status_code == 200
    return h


async def test_itc_at_risk_flags_missing_gstin_and_rule_37(ctx):
    h = await _itc_book(ctx)
    client = ctx[0]
    body = await run(client, h, "itc-at-risk", as_of="2026-12-31")
    rows = {r["bill_no"]: r for r in body["rows"]}
    assert set(rows) == {"C-1", "B-WARN", "B-OLD"}  # the paid bill is not at risk

    assert rows["C-1"]["risk"] == "Supplier GSTIN missing or invalid"
    assert (float(rows["C-1"]["itc_booked"]), float(rows["C-1"]["itc_at_risk"])) == (180, 180)
    old = rows["B-OLD"]
    assert old["risk"] == "Unpaid 244 days (over 180)" and old["age_days"] == 244
    assert (float(old["itc_booked"]), float(old["outstanding"]), float(old["itc_at_risk"])) == (900, 2950, 450)
    warn = rows["B-WARN"]
    assert warn["risk"] == "Reaches 180 days unpaid in 8 days" and float(warn["itc_at_risk"]) == 1440
    assert [r["bill_no"] for r in body["rows"]][0] == "B-WARN"  # biggest exposure first

    t = body["totals"]
    assert float(t["itc_booked"]) == 180 + 1440 + 900 + 540  # including the paid bill's credit
    assert float(t["gstin_missing_or_invalid"]) == 180 and float(t["reverse_now"]) == 450
    assert float(t["reverse_within_30_days"]) == 1440 and float(t["itc_at_risk"]) == 630
    assert t["bills_listed"] == 3


async def test_itc_at_risk_lookback_and_validation(ctx):
    h = await _itc_book(ctx)
    client = ctx[0]
    short = await run(client, h, "itc-at-risk", as_of="2026-12-31", lookback_days=60)
    assert [r["bill_no"] for r in short["rows"]] == ["C-1"]  # only the December bill is that recent
    r = await client.get(f"{API}/analytics/reports/itc-at-risk", params={"lookback_days": "0"}, headers=h)
    assert r.status_code == 422


# --- I6 TDS Payable vs Deposited -------------------------------------------------------------


async def _tds_book(ctx):
    from app.models.accounts import TaxWithholdingCategory

    client, company, headers = ctx
    duties = await coa_account(client, company, headers, "Duties and Taxes")
    acct = (await client.post(f"{API}/accounts", json={"account_name": "TDS Payable",
                              "parent_account_id": duties["id"], "account_type": "Tax"}, headers=headers)).json()
    async with tenant_session(company["id"]) as db:
        twc = TaxWithholdingCategory(company_id=uuid.UUID(company["id"]), category_name="TDS 194C - Contractor 2%",
                                     kind="TDS", rate=2, account_id=uuid.UUID(acct["id"]))
        db.add(twc)
        await db.flush()
        twc_id = str(twc.id)
        await db.commit()
    item = (await client.post(f"{API}/items", json={"item_code": "WORK", "is_stock_item": False},
                              headers=headers)).json()
    sup = (await client.post(f"{API}/suppliers", json={"supplier_name": "Contractor"}, headers=headers)).json()
    for day, rate in (("2026-07-05", 100000), ("2026-08-10", 50000), ("2026-09-10", 100000)):
        r = await client.post(f"{API}/purchase-invoices", json={
            "supplier_id": sup["id"], "posting_date": day, "tax_withholding_category_id": twc_id,
            "items": [{"item_id": item["id"], "item_name": "Contract work", "qty": 1, "rate": rate}]},
            headers=headers)
        assert r.status_code == 201, r.text
        assert (await client.post(f"{API}/purchase-invoices/{r.json()['id']}/submit", headers=headers)).status_code == 200
    cash = await coa_account(client, company, headers, "Cash")
    await je(client, headers, "2026-08-07", acct["id"], cash["id"], 2500)  # deposit: all of July and 500 of August


async def test_tds_payable_applies_deposits_to_the_oldest_deduction_first(ctx):
    client, _company, headers = ctx
    await _tds_book(ctx)
    body = await run(client, headers, "tds-payable-vs-deposited", as_of="2026-10-20")
    aug, sep = body["rows"]  # July is fully deposited, so it does not appear
    assert aug["month"] == "2026-08-01" and aug["sections"] == "TDS 194C - Contractor 2%"
    assert (float(aug["deducted"]), float(aug["deposited"]), float(aug["unpaid"])) == (1000, 500, 500)
    assert aug["due_date"] == "2026-09-07" and aug["days_overdue"] == 43 and aug["status"] == "Overdue"
    assert (float(sep["deducted"]), float(sep["unpaid"])) == (2000, 2000)
    assert sep["due_date"] == "2026-10-07" and sep["days_overdue"] == 13
    t = body["totals"]
    assert (float(t["tds_payable"]), float(t["overdue_amount"]), t["overdue_months"]) == (2500, 2500, 2)
    assert (float(t["deducted_this_year"]), float(t["deposited_this_year"])) == (5000, 2500)
    assert float(t["deposited_in_excess"]) == 0


async def test_tds_payable_earlier_date_and_due_soon_status(ctx):
    client, _company, headers = ctx
    await _tds_book(ctx)
    body = await run(client, headers, "tds-payable-vs-deposited", as_of="2026-09-02")
    [aug] = body["rows"]  # September's deduction is after this date; the 7 Aug deposit already counts
    assert float(aug["unpaid"]) == 500 and aug["status"] == "Due within 7 days" and aug["days_overdue"] == 0
    assert float(body["totals"]["overdue_amount"]) == 0


async def test_tds_payable_with_no_tds_categories_is_empty(ctx):
    client, _company, headers = ctx
    body = await run(client, headers, "tds-payable-vs-deposited")
    assert body["rows"] == [] and float(body["totals"]["tds_payable"]) == 0
