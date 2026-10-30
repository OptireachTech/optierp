"""Integration: Cash Payments Above ₹10,000 (Sec 40A(3)), with hand-computed cases for June 2026."""

import pytest

from tests.integration.analytics_helpers import API, bank_account, je, run, supplier
from tests.integration.conftest import coa_account

pytestmark = pytest.mark.asyncio

WINDOW = {"from_date": "2026-06-01", "to_date": "2026-06-30"}


async def _pay(client, headers, party_id, source_id, day, amount):
    r = await client.post(
        f"{API}/payment-entries",
        json={"posting_date": day, "payment_type": "Pay", "party_type": "Supplier", "party_id": party_id,
              "paid_from_id": source_id, "paid_amount": amount},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    s = await client.post(f"{API}/payment-entries/{r.json()['id']}/submit", headers=headers)
    assert s.status_code == 200, s.text
    return r.json()


async def _book(ctx):
    client, company, headers = ctx
    cash = await coa_account(client, company, headers, "Cash")
    travel = await coa_account(client, company, headers, "Travel Expenses")
    equity = await coa_account(client, company, headers, "Shareholders Funds")
    bank = await bank_account(client, company, headers)
    await je(client, headers, "2026-05-01", cash["id"], equity["id"], 500000)  # cash to spend
    asha = await supplier(client, headers, "Asha Metals")
    bala = await supplier(client, headers, "Bala Works")

    await _pay(client, headers, asha["id"], cash["id"], "2026-06-10", 12000)    # over the limit
    await _pay(client, headers, bala["id"], cash["id"], "2026-06-12", 6000)     # 6,000 + 5,000 on one day = 11,000
    await _pay(client, headers, bala["id"], cash["id"], "2026-06-12", 5000)
    await _pay(client, headers, bala["id"], cash["id"], "2026-06-13", 9000)     # a different day, under the limit
    await _pay(client, headers, asha["id"], cash["id"], "2026-06-20", 10000)    # exactly the limit: not "above"
    await _pay(client, headers, asha["id"], bank, "2026-06-22", 30000)          # paid from the bank, not cash
    cancelled = await _pay(client, headers, asha["id"], cash["id"], "2026-06-21", 20000)
    r = await client.post(f"{API}/payment-entries/{cancelled['id']}/cancel", headers=headers)
    assert r.status_code == 200, r.text
    await je(client, headers, "2026-06-15", travel["id"], cash["id"], 15000)    # expense in cash, no party
    await je(client, headers, "2026-06-16", bank, cash["id"], 50000)            # a deposit into the bank, not a payment
    await je(client, headers, "2026-07-02", travel["id"], cash["id"], 99000)    # after the window


async def test_cash_payments_above_the_limit_are_listed_per_person_and_day(ctx):
    client, _company, headers = ctx
    await _book(ctx)
    body = await run(client, headers, "cash-payments-40a3", **WINDOW)

    got = [(r["posting_date"], r["payee"], float(r["cash_paid"]), r["voucher_count"]) for r in body["rows"]]
    assert got == [
        ("2026-06-15", "No party recorded", 15000, 1),   # the travel journal entry, tested on its own
        ("2026-06-10", "Asha Metals", 12000, 1),
        ("2026-06-12", "Bala Works", 11000, 2),           # two payments added together
    ]
    bala = body["rows"][2]
    assert (float(bala["limit"]), float(bala["excess"]), float(bala["disallowable"])) == (10000, 1000, 11000)
    assert len(bala["vouchers"].split(", ")) == 2
    t = body["totals"]
    assert (t["cases"], float(t["cash_paid"]), float(t["may_be_disallowed"])) == (3, 38000, 38000)
    assert body["from_date"] == "2026-06-01" and body["filters"]["limit"] == "10000.00"


async def test_a_different_limit_and_period_change_the_cases(ctx):
    client, _company, headers = ctx
    await _book(ctx)
    strict = await run(client, headers, "cash-payments-40a3", limit=8000, **WINDOW)
    # Now 9,000 (13 Jun) and the exactly-10,000 payment (20 Jun) are above the limit too.
    assert sorted(float(r["cash_paid"]) for r in strict["rows"]) == [9000, 10000, 11000, 12000, 15000]
    july = await run(client, headers, "cash-payments-40a3", from_date="2026-07-01", to_date="2026-07-31")
    assert [float(r["cash_paid"]) for r in july["rows"]] == [99000]


async def test_empty_books_and_bad_parameters(ctx):
    client, _company, headers = ctx
    empty = await run(client, headers, "cash-payments-40a3", **WINDOW)
    assert empty["rows"] == [] and empty["totals"]["cases"] == 0
    for params in ({"limit": "0"}, {"limit": "-5"}, {"from_date": "2026-07-01", "to_date": "2026-06-01"}):
        r = await client.get(f"{API}/analytics/reports/cash-payments-40a3", params=params, headers=headers)
        assert r.status_code == 422, (params, r.text)


# --- I4 Reverse Charge Register ---------------------------------------------------------------


async def test_reverse_charge_register_lists_tax_owed_and_credit_booked(ctx):
    from tests.integration.test_gst_rcm import HSN, _gst_company, _seed_hsn

    client, _c, base_headers = ctx
    _co, h, _accounts = await _gst_company(client, base_headers)
    await _seed_hsn()
    wh = (await client.post(f"{API}/warehouses", json={"warehouse_name": "Main"}, headers=h)).json()
    item = (await client.post(f"{API}/items", json={"item_code": "SVC", "standard_rate": "0", "valuation_rate": "0",
                                                      "default_warehouse_id": wh["id"], "hsn_sac_code": HSN}, headers=h)).json()
    same_state = (await client.post(f"{API}/suppliers", json={"supplier_name": "GTA Transport", "tax_id": "27ZZZZZ1234Z1Z5"}, headers=h)).json()
    unregistered = (await client.post(f"{API}/suppliers", json={"supplier_name": "Village Carter"}, headers=h)).json()
    other_state = (await client.post(f"{API}/suppliers", json={"supplier_name": "Mysore Legal", "tax_id": "29AABCU9603R1ZX"}, headers=h)).json()

    async def bill(supplier, day, rate, bill_no, *, rcm=True):
        r = await client.post(f"{API}/purchase-invoices", json={
            "supplier_id": supplier["id"], "posting_date": day, "bill_no": bill_no, "is_reverse_charge": rcm,
            "items": [{"item_id": item["id"], "item_name": "SVC", "qty": 1, "rate": rate}]}, headers=h)
        assert r.status_code == 201, r.text
        assert (await client.post(f"{API}/purchase-invoices/{r.json()['id']}/submit", headers=h)).status_code == 200

    await bill(same_state, "2026-07-12", "10000", "R-1")      # CGST 900 + SGST 900, credit 1,800
    await bill(unregistered, "2026-07-20", "5000", "R-2")     # CGST 450 + SGST 450, credit 900
    await bill(other_state, "2026-08-05", "20000", "R-3")     # IGST 3,600, credit 3,600
    await bill(same_state, "2026-07-15", "8000", "N-1", rcm=False)   # ordinary bill: not on this register
    await bill(same_state, "2026-09-10", "7000", "R-4")       # after the window

    body = await run(client, h, "reverse-charge-register", from_date="2026-07-01", to_date="2026-08-31")
    assert [(r["bill_no"], float(r["taxable_value"]), float(r["tax_payable"]), float(r["itc_booked"])) for r in body["rows"]] == [
        ("R-1", 10000, 1800, 1800), ("R-2", 5000, 900, 900), ("R-3", 20000, 3600, 3600)]
    first, second, third = body["rows"]
    assert (float(first["cgst"]), float(first["sgst"]), float(first["igst"])) == (900, 900, 0)
    assert float(third["igst"]) == 3600 and float(third["cgst"]) == 0
    assert [r["registration"] for r in body["rows"]] == ["Registered", "Unregistered / no valid GSTIN", "Registered"]
    t = body["totals"]
    assert (t["bills"], float(t["taxable_value"]), float(t["tax_payable"]), float(t["credit_booked"])) == (3, 35000, 6300, 6300)
    assert (float(t["cgst"]), float(t["sgst"]), float(t["igst"]), t["unregistered_suppliers"]) == (1350, 1350, 3600, 1)


async def test_reverse_charge_register_is_empty_without_such_bills(ctx):
    client, _company, headers = ctx
    body = await run(client, headers, "reverse-charge-register", **WINDOW)
    assert body["rows"] == [] and body["totals"]["bills"] == 0
