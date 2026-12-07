"""Integration: Unallocated / Advance Payments, with hand-computed numbers (as on 30 Jun 2026)."""

import pytest

from tests.integration.analytics_helpers import API, bank_account, customer, run, sales_invoice, supplier

pytestmark = pytest.mark.asyncio


async def _payment(client, headers, kind, party_id, bank, day, amount, invoice=None, allocated=None):
    body = {"posting_date": day, "payment_type": kind, "paid_amount": amount,
            "party_type": "Customer" if kind == "Receive" else "Supplier", "party_id": party_id,
            ("paid_to_id" if kind == "Receive" else "paid_from_id"): bank}
    if invoice:
        body["references"] = [{"reference_doctype": "Sales Invoice", "reference_id": invoice["id"],
                               "allocated_amount": allocated}]
    r = await client.post(f"{API}/payment-entries", json=body, headers=headers)
    assert r.status_code == 201, r.text
    assert (await client.post(f"{API}/payment-entries/{r.json()['id']}/submit", headers=headers)).status_code == 200


async def _book(ctx):
    client, company, headers = ctx
    bank = await bank_account(client, company, headers)
    asha, bala = await customer(client, headers, "Asha Traders"), await supplier(client, headers, "Bala Metals")
    inv = await sales_invoice(client, headers, asha["id"], "2026-06-02", 6000)
    inv2 = await sales_invoice(client, headers, asha["id"], "2026-06-03", 5000)
    await _payment(client, headers, "Receive", asha["id"], bank, "2026-06-01", 10000)                  # nothing matched
    await _payment(client, headers, "Receive", asha["id"], bank, "2026-06-10", 8000, inv, 6000)       # 2,000 left over
    await _payment(client, headers, "Receive", asha["id"], bank, "2026-06-12", 5000, inv2, 5000)      # fully matched
    await _payment(client, headers, "Pay", bala["id"], bank, "2026-06-20", 3000)                        # supplier advance


async def test_unmatched_payments_are_listed_oldest_first(ctx):
    client, _company, headers = ctx
    await _book(ctx)
    body = await run(client, headers, "unallocated-payments", as_of="2026-06-30")

    got = [(r["posting_date"], r["direction"], r["party"], float(r["amount"]), float(r["allocated"]), float(r["unallocated"]),
            r["age_days"]) for r in body["rows"]]
    assert got == [
        ("2026-06-01", "Received from customer", "Asha Traders", 10000, 0, 10000, 29),
        ("2026-06-10", "Received from customer", "Asha Traders", 8000, 6000, 2000, 20),
        ("2026-06-20", "Paid to supplier", "Bala Metals", 3000, 0, 3000, 10),
    ]  # the fully matched 5,000 is not listed
    t = body["totals"]
    assert (t["payments"], float(t["received_not_matched"]), float(t["paid_not_matched"]), t["oldest_days"]) == (
        3, 12000, 3000, 29)


async def test_side_filter_and_as_on_date(ctx):
    client, _company, headers = ctx
    await _book(ctx)
    received = await run(client, headers, "unallocated-payments", as_of="2026-06-30", side="received")
    assert [float(r["unallocated"]) for r in received["rows"]] == [10000, 2000]
    paid = await run(client, headers, "unallocated-payments", as_of="2026-06-30", side="paid")
    assert [float(r["unallocated"]) for r in paid["rows"]] == [3000]
    early = await run(client, headers, "unallocated-payments", as_of="2026-06-05")
    assert [r["payment_no"] for r in early["rows"]] and len(early["rows"]) == 1 and early["rows"][0]["age_days"] == 4


async def test_unallocated_payments_empty_and_validation(ctx):
    client, _company, headers = ctx
    empty = await run(client, headers, "unallocated-payments", as_of="2026-06-30")
    assert empty["rows"] == [] and empty["totals"]["oldest_days"] is None
    r = await client.get(f"{API}/analytics/reports/unallocated-payments", params={"side": "everything"}, headers=headers)
    assert r.status_code == 422
