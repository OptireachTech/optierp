"""Integration: Exceptions & Alerts, with a book that trips every check once."""

import uuid
from datetime import date
from decimal import Decimal

import pytest

from tests.integration.analytics_helpers import API, customer, je, run, supplier, tenant_session
from tests.integration.conftest import coa_account

pytestmark = pytest.mark.asyncio

AS_OF = "2026-10-15"


async def _post(client, headers, path, body, submit=True):
    r = await client.post(f"{API}/{path}", json=body, headers=headers)
    assert r.status_code == 201, r.text
    if submit:
        s = await client.post(f"{API}/{path}/{r.json()['id']}/submit", headers=headers)
        assert s.status_code == 200, s.text
    return r.json()


async def _direct_rows(company_id, item_ids, warehouse_id):
    """Bins, batches and a bank statement line have no simple API; insert them directly."""
    from app.models.accounts import Bank, BankAccount, BankTransaction
    from app.models.stock import Batch, Bin

    cid = uuid.UUID(company_id)
    neg, low = (uuid.UUID(i) for i in item_ids)
    async with tenant_session(company_id) as db:
        db.add_all([
            Bin(company_id=cid, item_id=neg, warehouse_id=uuid.UUID(warehouse_id), actual_qty=Decimal("-5")),
            Bin(company_id=cid, item_id=low, warehouse_id=uuid.UUID(warehouse_id), actual_qty=Decimal("4")),
            Batch(company_id=cid, batch_no="B-OLD", item_id=neg, expiry_date=date(2026, 9, 1)),
            Batch(company_id=cid, batch_no="B-SOON", item_id=neg, expiry_date=date(2026, 10, 30)),
            Batch(company_id=cid, batch_no="B-FAR", item_id=neg, expiry_date=date(2027, 6, 30)),
        ])
        bank = Bank(company_id=cid, bank_name="HDFC")
        db.add(bank)
        await db.flush()
        account = BankAccount(company_id=cid, account_name="HDFC Current", bank_id=bank.id)
        db.add(account)
        await db.flush()
        db.add_all([
            BankTransaction(company_id=cid, name="BT-1", bank_account_id=account.id, date=date(2026, 8, 1),
                            deposit=Decimal("700"), withdrawal=Decimal("0"), status="Unreconciled"),
            BankTransaction(company_id=cid, name="BT-2", bank_account_id=account.id, date=date(2026, 10, 10),
                            deposit=Decimal("50"), withdrawal=Decimal("0"), status="Unreconciled"),  # recent: fine
        ])
        await db.commit()


async def _trip_everything(ctx):
    client, company, headers = ctx
    asha = await customer(client, headers, "Asha Traders", credit_limit=800)
    bala = await customer(client, headers, "Bala Stores")
    supp = await supplier(client, headers, "Late Supplier")

    await _post(client, headers, "sales-invoices", {   # unpaid and long overdue; also over Asha's 800 limit
        "customer_id": asha["id"], "posting_date": "2026-06-01", "due_date": "2026-06-15",
        "items": [{"item_name": "Widget", "qty": 1, "rate": 1000}]})
    await _post(client, headers, "purchase-invoices", {   # a bill 14 days late
        "supplier_id": supp["id"], "posting_date": "2026-07-01", "due_date": "2026-10-01",
        "items": [{"item_name": "Material", "qty": 1, "rate": 500}]})
    cash = await coa_account(client, company, headers, "Cash")
    travel = await coa_account(client, company, headers, "Travel Expenses")
    await je(client, headers, "2026-10-01", travel["id"], cash["id"], 300)   # cash drawn to -300
    await _post(client, headers, "sales-orders", {   # promised for 1 Sept, nothing delivered
        "customer_id": bala["id"], "posting_date": "2026-08-20", "delivery_date": "2026-09-01",
        "items": [{"item_name": "Custom job", "qty": 1, "rate": 2000}]})
    await _post(client, headers, "purchase-orders", {   # expected 20 Sept, nothing received
        "supplier_id": supp["id"], "posting_date": "2026-09-01", "schedule_date": "2026-09-20",
        "items": [{"item_name": "Raw material", "qty": 1, "rate": 1200}]})
    await _post(client, headers, "sales-invoices", {   # a draft nobody submitted
        "customer_id": bala["id"], "posting_date": "2026-08-01",
        "items": [{"item_name": "Widget", "qty": 1, "rate": 10}]}, submit=False)

    wh = (await client.post(f"{API}/warehouses", json={"warehouse_name": "Main"}, headers=headers)).json()
    neg = (await client.post(f"{API}/items", json={"item_code": "NEG", "default_warehouse_id": wh["id"]},
                             headers=headers)).json()
    low = (await client.post(f"{API}/items", json={"item_code": "LOW", "reorder_level": 10,
                                                   "default_warehouse_id": wh["id"]}, headers=headers)).json()
    await _direct_rows(company["id"], (neg["id"], low["id"]), wh["id"])


def _find(body, fragment):
    matches = [r for r in body["rows"] if fragment in r["alert"]]
    assert len(matches) == 1, (fragment, [r["alert"] for r in body["rows"]])
    return matches[0]


async def test_alerts_trip_each_check_with_the_right_severity_and_amount(ctx):
    client, _company, headers = ctx
    await _trip_everything(ctx)
    body = await run(client, headers, "exceptions-alerts", as_of=AS_OF)

    inv = _find(body, "customer invoice overdue")
    assert inv["severity"] == "high" and inv["count"] == 1 and float(inv["amount"]) == 1000
    assert "122 days" in inv["alert"] and inv["report"] == "Accounts Receivable"
    bill = _find(body, "supplier invoice overdue")
    assert bill["severity"] == "medium" and float(bill["amount"]) == 500 and "14 days" in bill["alert"]

    credit = _find(body, "over the credit limit")
    assert credit["severity"] == "high" and float(credit["amount"]) == 200  # 1,000 owed against an 800 limit
    cash = _find(body, "overdrawn")
    assert cash["severity"] == "high" and float(cash["amount"]) == 300

    assert _find(body, "below zero")["severity"] == "high"
    low = _find(body, "reorder level")
    assert low["severity"] == "medium" and low["count"] == 1
    assert _find(body, "already expired")["severity"] == "high"
    soon = _find(body, "expiring within 30 days")
    assert soon["severity"] == "medium" and soon["count"] == 1  # B-SOON only; B-FAR is outside the window

    so = _find(body, "sales order")
    assert so["severity"] == "medium" and float(so["amount"]) == 2000
    po = _find(body, "purchase order")
    assert po["severity"] == "medium" and float(po["amount"]) == 1200
    bank = _find(body, "bank statement line")
    assert bank["severity"] == "medium" and bank["count"] == 1 and float(bank["amount"]) == 700  # not the recent 50
    drafts = _find(body, "Drafts left unsubmitted")
    assert drafts["severity"] == "low" and "1 sales invoice" in drafts["alert"]

    assert body["totals"] == {"alerts": 12, "high_severity": 5, "medium_severity": 6, "low_severity": 1}
    order = [r["severity"] for r in body["rows"]]
    assert order == sorted(order, key=["high", "medium", "low"].index)  # most severe first
    assert body["rows"][0]["alert"].startswith("1 customer invoice")  # biggest high-severity amount first


async def test_alerts_are_empty_when_nothing_is_wrong(ctx):
    client, _company, headers = ctx
    body = await run(client, headers, "exceptions-alerts", as_of=AS_OF)
    assert body["rows"] == [] and body["totals"]["alerts"] == 0


async def test_alerts_respect_the_stale_days_setting_and_reject_bad_values(ctx):
    client, _company, headers = ctx
    await _trip_everything(ctx)
    body = await run(client, headers, "exceptions-alerts", as_of=AS_OF, stale_days=90)
    # the 1 Aug draft and bank line are only 75 days old: not stale at 90 days
    assert not [r for r in body["rows"] if "Drafts left" in r["alert"] or "bank statement line" in r["alert"]]
    for params in ({"stale_days": "0"}, {"expiry_days": "0"}):
        r = await client.get(f"{API}/analytics/reports/exceptions-alerts", params=params, headers=headers)
        assert r.status_code == 422, (params, r.text)
