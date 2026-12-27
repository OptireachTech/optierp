"""Integration: PUT a draft quotation / order / delivery note / receipt / payment / journal /
stock entry / material request / stock reconciliation in place."""

import uuid

import pytest
from sqlalchemy import func, select

from app.models.attachments import Attachment
from tests.integration.analytics_flow import stocked_item
from tests.integration.analytics_helpers import API, customer, supplier, tenant_session
from tests.integration.conftest import coa_account
from tests.integration.test_me_pending import _login, _user

pytestmark = pytest.mark.asyncio

DAY = "2026-05-02"


def _qty(doc):
    """Material requests and stock reconciliations carry no money total: their lines' quantity."""
    return sum(float(i["qty"]) for i in doc["items"])


def _total(doc, total):
    return total(doc) if callable(total) else float(doc[total])


async def _setup(kind, client, company, admin):
    """-> (path, doctype, body(n), total) where body(n) scales the amount by n; ``total`` is the
    response field that scales with it, or a function of the response."""
    if kind == "quotations":
        cust = await customer(client, admin, "Acme Traders")
        _wh, item = await stocked_item(client, admin, "PUMP", 50, 600, day="2026-05-01")
        return ("quotations", "Quotation", lambda n: {
            "customer_id": cust["id"], "posting_date": DAY, "valid_till": "2026-05-30",
            "items": [{"item_id": item["id"], "qty": str(n), "rate": "800"}]},
            "grand_total")
    if kind == "stock-entries":
        wh, item = await stocked_item(client, admin, "PUMP", 50, 600, day="2026-05-01")
        return ("stock-entries", "Stock Entry", lambda n: {
            "purpose": "Material Receipt", "posting_date": DAY, "to_warehouse_id": wh["id"],
            "items": [{"item_id": item["id"], "qty": str(n), "basic_rate": "600"}]},
            "total_amount")
    if kind == "material-requests":
        wh, item = await stocked_item(client, admin, "CEMENT", 1, 300, day="2026-05-01")
        return ("material-requests", "Material Request", lambda n: {
            "material_request_type": "Purchase", "posting_date": DAY, "schedule_date": "2026-05-20",
            "items": [{"item_id": item["id"], "qty": str(n), "warehouse_id": wh["id"]}]},
            _qty)
    if kind == "stock-reconciliations":
        wh, item = await stocked_item(client, admin, "PUMP", 50, 600, day="2026-05-01")
        return ("stock-reconciliations", "Stock Reconciliation", lambda n: {
            "purpose": "Stock Reconciliation", "posting_date": DAY,
            "items": [{"item_id": item["id"], "warehouse_id": wh["id"], "qty": str(10 * n), "valuation_rate": "600"}]},
            _qty)
    if kind == "sales-orders":
        cust = await customer(client, admin, "Acme Traders")
        wh, item = await stocked_item(client, admin, "PUMP", 50, 600, day="2026-05-01")
        return ("sales-orders", "Sales Order", lambda n: {
            "customer_id": cust["id"], "posting_date": DAY, "delivery_date": "2026-05-20",
            "items": [{"item_id": item["id"], "qty": str(n), "rate": "800", "warehouse_id": wh["id"]}]},
            "grand_total")
    if kind == "purchase-orders":
        sup = await supplier(client, admin, "Delta Supply")
        wh, item = await stocked_item(client, admin, "CEMENT", 1, 300, day="2026-05-01")
        return ("purchase-orders", "Purchase Order", lambda n: {
            "supplier_id": sup["id"], "posting_date": DAY, "schedule_date": "2026-05-20",
            "items": [{"item_id": item["id"], "qty": str(n), "rate": "500", "warehouse_id": wh["id"]}]},
            "grand_total")
    if kind == "delivery-notes":
        cust = await customer(client, admin, "Acme Traders")
        wh, item = await stocked_item(client, admin, "PUMP", 50, 600, day="2026-05-01")
        return ("delivery-notes", "Delivery Note", lambda n: {
            "customer_id": cust["id"], "posting_date": DAY,
            "items": [{"item_id": item["id"], "qty": str(n), "rate": "800", "warehouse_id": wh["id"]}]},
            "grand_total")
    if kind == "purchase-receipts":
        sup = await supplier(client, admin, "Delta Supply")
        wh, item = await stocked_item(client, admin, "CEMENT", 1, 300, day="2026-05-01")
        return ("purchase-receipts", "Purchase Receipt", lambda n: {
            "supplier_id": sup["id"], "posting_date": DAY,
            "items": [{"item_id": item["id"], "qty": str(n), "rate": "500", "warehouse_id": wh["id"]}]},
            "grand_total")
    if kind == "payment-entries":
        cust = await customer(client, admin, "Acme Traders")
        cash = await coa_account(client, company, admin, "Cash")
        return ("payment-entries", "Payment Entry", lambda n: {
            "posting_date": DAY, "payment_type": "Receive", "party_type": "Customer",
            "party_id": cust["id"], "paid_amount": 100 * n, "paid_to_id": cash["id"]},
            "paid_amount")
    cash = await coa_account(client, company, admin, "Cash")
    other = await coa_account(client, company, admin, "Travel Expenses")
    return ("journal-entries", "Journal Entry", lambda n: {
        "posting_date": DAY,
        "accounts": [{"account_id": cash["id"], "debit": 10 * n}, {"account_id": other["id"], "credit": 10 * n}]},
        "total_debit")


KINDS = ["quotations", "sales-orders", "purchase-orders", "delivery-notes", "purchase-receipts",
         "payment-entries", "journal-entries", "stock-entries", "material-requests", "stock-reconciliations"]


async def _make(client, admin, path, body):
    r = await client.post(f"{API}/{path}", json=body, headers=admin)
    assert r.status_code == 201, r.text
    return r.json()


@pytest.mark.parametrize("kind", KINDS)
async def test_edit_keeps_identity_and_recomputes(ctx, kind):
    client, company, admin = ctx
    path, doctype, body, total = await _setup(kind, client, company, admin)
    draft = await _make(client, admin, path, body(2))
    async with tenant_session(company["id"]) as db:
        db.add(Attachment(company_id=uuid.UUID(company["id"]), file_name="note.txt", content=b"hi",
                          file_size=2, storage_backend="db", reference_doctype=doctype,
                          reference_id=uuid.UUID(draft["id"])))
        await db.commit()

    r = await client.put(f"{API}/{path}/{draft['id']}", json=body(5), headers=admin)
    assert r.status_code == 200, r.text
    edited = r.json()
    assert edited["id"] == draft["id"] and edited["name"] == draft["name"]
    assert _total(edited, total) == pytest.approx(_total(draft, total) * 5 / 2)
    assert edited["docstatus"] == 0
    got = await client.get(f"{API}/{path}/{draft['id']}", headers=admin)
    assert _total(got.json(), total) == _total(edited, total)
    async with tenant_session(company["id"]) as db:
        kept = await db.scalar(select(func.count()).select_from(Attachment).where(
            Attachment.reference_id == uuid.UUID(draft["id"])))
    assert kept == 1


@pytest.mark.parametrize("kind", KINDS)
async def test_submitted_document_is_refused(ctx, kind):
    client, company, admin = ctx
    path, doctype, body, total = await _setup(kind, client, company, admin)
    doc = await _make(client, admin, path, body(2))
    sub = await client.post(f"{API}/{path}/{doc['id']}/submit", headers=admin)
    assert sub.status_code == 200, sub.text
    r = await client.put(f"{API}/{path}/{doc['id']}", json=body(9), headers=admin)
    assert r.status_code == 409, r.text


@pytest.mark.parametrize("kind", KINDS)
async def test_needs_write_and_own_only_is_narrowed(ctx, kind):
    client, company, admin = ctx
    path, doctype, body, total = await _setup(kind, client, company, admin)
    draft = await _make(client, admin, path, body(2))
    await _user(company["id"], "reader@test.io", {doctype: {"read"}})
    reader = await _login(client, "reader@test.io", company["id"])
    r = await client.put(f"{API}/{path}/{draft['id']}", json=body(3), headers=reader)
    assert r.status_code == 403, r.text

    from app.core.database import async_session_factory
    from app.models.core import RolePermission

    await _user(company["id"], "own@test.io", {doctype: {"read", "write", "create"}})
    own = await _login(client, "own@test.io", company["id"])
    mine = await _make(client, own, path, body(2))
    async with async_session_factory() as db:
        for rp in (await db.scalars(select(RolePermission).where(
                RolePermission.role == "Role own@test.io"))).all():
            rp.if_owner = True
        await db.commit()
    r = await client.put(f"{API}/{path}/{draft['id']}", json=body(3), headers=own)
    assert r.status_code == 403, r.text
    r = await client.put(f"{API}/{path}/{mine['id']}", json=body(3), headers=own)
    assert r.status_code == 200, r.text


async def test_editing_a_sales_order_does_not_use_up_a_coupon_twice(ctx):
    client, company, admin = ctx
    path, doctype, body, total = await _setup("sales-orders", client, company, admin)
    from app.models.selling import CouponCode

    async with tenant_session(company["id"]) as db:
        db.add(CouponCode(company_id=uuid.UUID(company["id"]), coupon_code="SAVE10",
                          discount_percentage=10, maximum_use=5))
        await db.commit()
    draft = await _make(client, admin, path, {**body(2), "coupon_code": "SAVE10"})
    r = await client.put(f"{API}/{path}/{draft['id']}", json={**body(3), "coupon_code": "SAVE10"}, headers=admin)
    assert r.status_code == 200, r.text
    async with tenant_session(company["id"]) as db:
        used = await db.scalar(select(CouponCode.used).where(CouponCode.coupon_code == "SAVE10"))
    assert used == 1


async def test_editing_a_quotation_does_not_use_up_a_coupon_twice(ctx):
    client, company, admin = ctx
    path, doctype, body, total = await _setup("quotations", client, company, admin)
    from app.models.selling import CouponCode

    async with tenant_session(company["id"]) as db:
        db.add(CouponCode(company_id=uuid.UUID(company["id"]), coupon_code="QUOTE10",
                          discount_percentage=10, maximum_use=5))
        await db.commit()
    draft = await _make(client, admin, path, {**body(2), "coupon_code": "QUOTE10"})
    r = await client.put(f"{API}/{path}/{draft['id']}", json={**body(3), "coupon_code": "QUOTE10"}, headers=admin)
    assert r.status_code == 200, r.text
    assert float(r.json()["discount_amount"]) > 0  # the coupon still applies after the edit
    async with tenant_session(company["id"]) as db:
        used = await db.scalar(select(CouponCode.used).where(CouponCode.coupon_code == "QUOTE10"))
    assert used == 1
