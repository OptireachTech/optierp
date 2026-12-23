"""Integration: DELETE a draft transaction — only while docstatus 0, with the delete permission."""

import pytest

from tests.integration.analytics_helpers import API, customer
from tests.integration.conftest import coa_account
from tests.integration.test_me_pending import _login, _user

pytestmark = pytest.mark.asyncio


async def _draft_invoice(client, headers, customer_id, rate=1000):
    r = await client.post(f"{API}/sales-invoices", json={
        "customer_id": customer_id, "posting_date": "2026-06-10",
        "items": [{"item_name": "Widget", "qty": 1, "rate": rate}]}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


async def test_a_draft_can_be_deleted_and_a_submitted_document_cannot(ctx):
    client, company, admin = ctx
    cust = await customer(client, admin, "Acme Traders")
    draft = await _draft_invoice(client, admin, cust["id"])
    posted = await _draft_invoice(client, admin, cust["id"], 500)
    assert (await client.post(f"{API}/sales-invoices/{posted['id']}/submit", headers=admin)).status_code == 200

    # a note attached to the draft goes with it
    import uuid

    from sqlalchemy import func, select

    from app.models.attachments import Attachment
    from tests.integration.analytics_helpers import tenant_session

    async with tenant_session(company["id"]) as db:
        db.add(Attachment(company_id=uuid.UUID(company["id"]), file_name="note.txt", content=b"hi",
                          file_size=2, storage_backend="db", reference_doctype="Sales Invoice",
                          reference_id=uuid.UUID(draft["id"])))
        await db.commit()

    r = await client.delete(f"{API}/sales-invoices/{draft['id']}", headers=admin)
    assert r.status_code == 204, r.text
    assert (await client.get(f"{API}/sales-invoices/{draft['id']}", headers=admin)).status_code == 404
    assert (await client.delete(f"{API}/sales-invoices/{draft['id']}", headers=admin)).status_code == 404
    async with tenant_session(company["id"]) as db:
        left = await db.scalar(select(func.count()).select_from(Attachment).where(
            Attachment.reference_id == uuid.UUID(draft["id"])))
    assert left == 0

    r = await client.delete(f"{API}/sales-invoices/{posted['id']}", headers=admin)
    assert r.status_code == 409, r.text
    assert (await client.get(f"{API}/sales-invoices/{posted['id']}", headers=admin)).status_code == 200

    # journal entries too
    cash = await coa_account(client, company, admin, "Cash")
    other = await coa_account(client, company, admin, "Travel Expenses")
    je = await client.post(f"{API}/journal-entries", json={
        "posting_date": "2026-06-10",
        "accounts": [{"account_id": cash["id"], "debit": 5}, {"account_id": other["id"], "credit": 5}]},
        headers=admin)
    assert (await client.delete(f"{API}/journal-entries/{je.json()['id']}", headers=admin)).status_code == 204


async def test_delete_needs_the_delete_permission(ctx):
    client, company, admin = ctx
    cust = await customer(client, admin, "Acme Traders")
    draft = await _draft_invoice(client, admin, cust["id"])
    await _user(company["id"], "reader@test.io", {"Sales Invoice": {"read", "create"}})
    await _user(company["id"], "deleter@test.io", {"Sales Invoice": {"read", "delete"}})
    reader = await _login(client, "reader@test.io", company["id"])
    assert (await client.delete(f"{API}/sales-invoices/{draft['id']}", headers=reader)).status_code == 403
    deleter = await _login(client, "deleter@test.io", company["id"])
    assert (await client.delete(f"{API}/sales-invoices/{draft['id']}", headers=deleter)).status_code == 204
