"""Integration: Payment Mode Analysis and Bank Reconciliation Ageing, with hand-computed numbers."""

import uuid
from datetime import date

import pytest

from tests.integration.analytics_helpers import API, bank_account, customer, je, run, supplier, tenant_session
from tests.integration.conftest import coa_account

pytestmark = pytest.mark.asyncio

JUNE = {"from_date": "2026-06-01", "to_date": "2026-06-30"}


async def _mode(client, headers, name):
    r = await client.post(f"{API}/registry/mode-of-payment", json={"mode_name": name, "type": "Bank"}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


async def _payment(client, headers, kind, party_id, bank, day, amount, mode=None):
    body = {"posting_date": day, "payment_type": kind, "paid_amount": amount,
            "party_type": "Customer" if kind == "Receive" else "Supplier", "party_id": party_id,
            ("paid_to_id" if kind == "Receive" else "paid_from_id"): bank}
    if mode:
        body["mode_of_payment_id"] = mode["id"]
    r = await client.post(f"{API}/payment-entries", json=body, headers=headers)
    assert r.status_code == 201, r.text
    s = await client.post(f"{API}/payment-entries/{r.json()['id']}/submit", headers=headers)
    assert s.status_code == 200, s.text
    return r.json()


async def test_payment_modes_overall_and_by_month(ctx):
    client, company, headers = ctx
    bank = await bank_account(client, company, headers)
    asha, bala = await customer(client, headers, "Asha Traders"), await supplier(client, headers, "Bala Metals")
    cash, upi, transfer = await _mode(client, headers, "Cash"), await _mode(client, headers, "UPI"), await _mode(client, headers, "Bank Transfer")
    await _payment(client, headers, "Receive", asha["id"], bank, "2026-06-02", 3000, cash)
    await _payment(client, headers, "Receive", asha["id"], bank, "2026-06-05", 5000, upi)
    await _payment(client, headers, "Receive", asha["id"], bank, "2026-06-09", 1000, upi)
    await _payment(client, headers, "Receive", asha["id"], bank, "2026-06-15", 10000, transfer)
    await _payment(client, headers, "Receive", asha["id"], bank, "2026-06-20", 500)                  # no mode recorded
    await _payment(client, headers, "Receive", asha["id"], bank, "2026-05-10", 2000, cash)           # an earlier month
    await _payment(client, headers, "Pay", bala["id"], bank, "2026-06-12", 4000, upi)

    body = await run(client, headers, "payment-mode-analysis", **JUNE)
    got = [(r["mode"], r["payments"], float(r["amount"]), float(r["share_pct"]), float(r["average_payment"])) for r in body["rows"]]
    assert got == [("Bank Transfer", 1, 10000, 51.28, 10000), ("UPI", 2, 6000, 30.77, 3000), ("Cash", 1, 3000, 15.38, 3000),
                   ("(Mode not recorded)", 1, 500, 2.56, 500)]
    t = body["totals"]
    assert (t["payments"], float(t["total_amount"]), t["modes"], float(t["not_recorded_pct"])) == (5, 19500, 4, 2.56)

    monthly = await run(client, headers, "payment-mode-analysis", view="by_month", from_date="2026-05-01", to_date="2026-06-30")
    assert [(r["month"], r["mode"], float(r["amount"]), float(r["share_of_month_pct"])) for r in monthly["rows"]][:2] == [
        ("2026-05", "Cash", 2000, 100), ("2026-06", "Bank Transfer", 10000, 51.28)]
    paid = await run(client, headers, "payment-mode-analysis", direction="pay", **JUNE)
    assert [(r["mode"], float(r["amount"])) for r in paid["rows"]] == [("UPI", 4000)]


async def test_bank_reconciliation_ageing_finds_stale_cheques(ctx):
    client, company, headers = ctx
    from sqlalchemy import update

    from app.models.accounts import PaymentEntry

    bank = await bank_account(client, company, headers)
    equity = await coa_account(client, company, headers, "Shareholders Funds")
    asha, bala = await customer(client, headers, "Asha Traders"), await supplier(client, headers, "Bala Metals")
    await je(client, headers, "2026-04-01", bank, equity["id"], 100000)
    stale = await _payment(client, headers, "Pay", bala["id"], bank, "2026-04-02", 5000)        # 120 days old on 31 Jul
    cleared = await _payment(client, headers, "Pay", bala["id"], bank, "2026-04-01", 2000)      # cleared at the bank
    await _payment(client, headers, "Receive", asha["id"], bank, "2026-07-20", 8000)           # deposit, 11 days old
    await je(client, headers, "2026-06-15", bank, equity["id"], 3000)                          # 46 days old
    async with tenant_session(company["id"]) as db:
        await db.execute(update(PaymentEntry).where(PaymentEntry.id == uuid.UUID(cleared["id"])).values(clearance_date=date(2026, 4, 3)))
        await db.commit()

    body = await run(client, headers, "bank-reconciliation-ageing", as_of="2026-07-31")
    got = [(r["voucher_type"], r["kind"], float(r["amount"]), r["age_days"], r["age_band"], r["risk"]) for r in body["rows"]]
    assert got == [
        ("Journal Entry", "Deposit not cleared", 100000, 121, "Over 90 days", None),   # the opening deposit that funded the account
        ("Payment Entry", "Payment not cleared", 5000, 120, "Over 90 days", "Stale cheque risk (over 90 days)"),
        ("Journal Entry", "Deposit not cleared", 3000, 46, "31-60 days", None),
        ("Payment Entry", "Deposit not cleared", 8000, 11, "0-30 days", None),
    ]  # the cleared 2,000 payment is not listed, and only the payment older than 90 days is a stale-cheque risk
    t = body["totals"]
    assert (t["uncleared_items"], float(t["amount_0_30"]), float(t["amount_31_60"]), float(t["amount_61_90"]), float(t["amount_over"])) == (
        4, 8000, 3000, 0, 105000)
    assert (t["stale_payments"], float(t["stale_amount"]), t["oldest_days"]) == (1, 5000, 121)
    assert stale["id"]


async def test_banking_reports_empty_and_validation(ctx):
    client, _company, headers = ctx
    assert (await run(client, headers, "payment-mode-analysis", **JUNE))["rows"] == []
    empty = await run(client, headers, "bank-reconciliation-ageing", as_of="2026-07-31")
    assert empty["rows"] == [] and empty["totals"]["oldest_days"] is None
    for params in ({"direction": "both"}, {"view": "weekly"}, {"from_date": "2026-07-01", "to_date": "2026-06-01"}):
        r = await client.get(f"{API}/analytics/reports/payment-mode-analysis", params=params, headers=headers)
        assert r.status_code == 422, params
