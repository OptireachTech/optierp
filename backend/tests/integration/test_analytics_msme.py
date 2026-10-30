"""Integration: MSME 45-day payment tracker, with hand-computed deadlines."""

import pytest

from tests.integration.analytics_helpers import API, purchase_invoice, run, supplier

pytestmark = pytest.mark.asyncio

AS_OF = "2026-10-15"


async def _bank_account_id(client, company, headers):
    r = await client.get(f"{API}/companies/{company['id']}/chart-of-accounts", headers=headers)
    group = next(a for a in r.json() if a["account_name"] == "Bank Accounts")
    r = await client.post(
        f"{API}/accounts",
        json={"account_name": "HDFC Current", "parent_account_id": group["id"], "account_type": "Bank"},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def _pay(client, headers, supplier_id, bank, invoice, posting_date, amount):
    r = await client.post(
        f"{API}/payment-entries",
        json={"posting_date": posting_date, "payment_type": "Pay", "party_type": "Supplier",
              "party_id": supplier_id, "paid_from_id": bank, "paid_amount": amount,
              "references": [{"reference_doctype": "Purchase Invoice", "reference_id": invoice["id"],
                              "allocated_amount": amount}]},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    s = await client.post(f"{API}/payment-entries/{r.json()['id']}/submit", headers=headers)
    assert s.status_code == 200, s.text


async def _book(ctx):
    client, company, headers = ctx
    bank = await _bank_account_id(client, company, headers)
    tiny = await supplier(client, headers, "Tiny Works", msme_category="Micro", udyam_number="UDYAM-MH-12-0001234")
    small = await supplier(client, headers, "Small Forge", msme_category="Small")
    mid = await supplier(client, headers, "Mid Mills", msme_category="Medium")
    plain = await supplier(client, headers, "Plain Traders")

    await purchase_invoice(client, headers, tiny["id"], "2026-08-01", 1000)        # pay by 15 Sep: overdue
    await purchase_invoice(client, headers, tiny["id"], "2026-09-20", 500)         # pay by 4 Nov: fine
    await purchase_invoice(client, headers, small["id"], "2026-09-05", 700)        # pay by 20 Oct: 5 days left
    await purchase_invoice(client, headers, small["id"], "2026-09-10", 400, due_date="2026-10-10")  # agreed 30 days
    await purchase_invoice(client, headers, mid["id"], "2026-06-01", 1500)         # Medium: not covered
    await purchase_invoice(client, headers, plain["id"], "2026-06-01", 900)        # no category: not checked
    paid_late = await purchase_invoice(client, headers, tiny["id"], "2026-07-01", 2000)  # pay by 15 Aug
    await _pay(client, headers, tiny["id"], bank, paid_late, "2026-09-10", 2000)          # paid 26 days late
    paid_on_time = await purchase_invoice(client, headers, small["id"], "2026-07-10", 300)  # pay by 24 Aug
    await _pay(client, headers, small["id"], bank, paid_on_time, "2026-08-20", 300)


async def test_supplier_master_takes_msme_category_and_validates_it(ctx):
    client, _company, headers = ctx
    s = await supplier(client, headers, "Checked Co", msme_category="Small", udyam_number="UDYAM-KA-03-1234567")
    assert s["msme_category"] == "Small" and s["udyam_number"] == "UDYAM-KA-03-1234567"
    for bad in ({"msme_category": "Tiny"}, {"udyam_number": "12345"}):
        r = await client.post(f"{API}/suppliers", json={"supplier_name": "Bad Co", **bad}, headers=headers)
        assert r.status_code == 422, (bad, r.text)


async def test_tracker_lists_covered_bills_against_the_45_day_deadline(ctx):
    client, _company, headers = ctx
    await _book(ctx)
    body = await run(client, headers, "msme-payment-tracker", as_of=AS_OF)
    rows = {(r["supplier_name"], float(r["amount"])): r for r in body["rows"]}

    worst = rows[("Tiny Works", 1000.0)]
    assert worst["deadline"] == "2026-09-15" and worst["days_left"] == -30 and worst["status"] == "Overdue"
    assert rows[("Small Forge", 400.0)]["deadline"] == "2026-10-10"  # the bill's shorter agreed due date wins
    assert rows[("Small Forge", 400.0)]["status"] == "Overdue" and rows[("Small Forge", 400.0)]["days_left"] == -5
    soon = rows[("Small Forge", 700.0)]
    assert soon["deadline"] == "2026-10-20" and soon["days_left"] == 5 and soon["status"] == "Due within 7 days"
    fine = rows[("Tiny Works", 500.0)]
    assert fine["deadline"] == "2026-11-04" and fine["days_left"] == 20 and fine["status"] == "Within limit"
    late = rows[("Tiny Works", 2000.0)]
    assert late["status"] == "Paid late on 10-09-2026" and late["days_left"] == -26

    assert not [r for r in body["rows"] if r["supplier_name"] in ("Mid Mills", "Plain Traders")]
    assert ("Small Forge", 300.0) not in rows  # paid in time

    assert [r["status"] for r in body["rows"][:2]] == ["Overdue", "Overdue"]  # worst first
    assert body["rows"][0]["amount"] == "1000.00" and body["rows"][-1]["status"].startswith("Paid late")
    t = body["totals"]
    assert (t["msme_suppliers"], t["open_bills"], t["overdue_bills"]) == (2, 4, 2)
    assert (float(t["overdue_amount"]), float(t["due_soon_amount"])) == (1400, 700)
    assert (t["paid_late_bills"], float(t["paid_late_amount"])) == (1, 2000)
    assert any("1 active supplier(s) have no MSME category" in n for n in body["notes"])


async def test_tracker_can_leave_out_paid_late_and_handles_no_msme_suppliers(ctx):
    client, _company, headers = ctx
    empty = await run(client, headers, "msme-payment-tracker", as_of=AS_OF)
    assert empty["rows"] == [] and empty["totals"]["msme_suppliers"] == 0
    await _book(ctx)
    body = await run(client, headers, "msme-payment-tracker", as_of=AS_OF, include_paid_late="false")
    assert len(body["rows"]) == 4 and body["totals"]["paid_late_bills"] == 0
