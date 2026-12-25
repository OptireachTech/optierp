"""Integration: PUT a draft in place — same id, number and attachments; only while docstatus 0."""

import uuid

import pytest
from sqlalchemy import func, select

from app.models.attachments import Attachment
from tests.integration.analytics_helpers import API, customer, supplier, tenant_session
from tests.integration.test_me_pending import _login, _user

pytestmark = pytest.mark.asyncio

CASES = {
    "sales-invoices": ("Sales Invoice", "customer_id", customer),
    "purchase-invoices": ("Purchase Invoice", "supplier_id", supplier),
}


def _body(party_key, party_id, rate):
    return {party_key: party_id, "posting_date": "2026-06-10",
            "items": [{"item_name": "Widget", "qty": 2, "rate": rate}]}


@pytest.mark.parametrize("path", list(CASES))
async def test_edit_keeps_identity_and_recomputes(ctx, path):
    client, company, admin = ctx
    doctype, key, make_party = CASES[path]
    party = await make_party(client, admin, "Acme Traders")
    draft = (await client.post(f"{API}/{path}", json=_body(key, party["id"], 100), headers=admin)).json()
    async with tenant_session(company["id"]) as db:
        db.add(Attachment(company_id=uuid.UUID(company["id"]), file_name="note.txt", content=b"hi",
                          file_size=2, storage_backend="db", reference_doctype=doctype,
                          reference_id=uuid.UUID(draft["id"])))
        await db.commit()

    r = await client.put(f"{API}/{path}/{draft['id']}", json=_body(key, party["id"], 250), headers=admin)
    assert r.status_code == 200, r.text
    edited = r.json()
    assert edited["id"] == draft["id"] and edited["name"] == draft["name"]
    assert float(edited["net_total"]) == 500 and edited["net_total"] != draft["net_total"]
    assert len(edited["items"]) == 1
    async with tenant_session(company["id"]) as db:
        kept = await db.scalar(select(func.count()).select_from(Attachment).where(
            Attachment.reference_id == uuid.UUID(draft["id"])))
    assert kept == 1


@pytest.mark.parametrize("path", list(CASES))
async def test_submitted_document_is_refused(ctx, path):
    client, company, admin = ctx
    doctype, key, make_party = CASES[path]
    party = await make_party(client, admin, "Acme Traders")
    doc = (await client.post(f"{API}/{path}", json=_body(key, party["id"], 100), headers=admin)).json()
    sub = await client.post(f"{API}/{path}/{doc['id']}/submit", headers=admin)
    assert sub.status_code == 200, sub.text
    r = await client.put(f"{API}/{path}/{doc['id']}", json=_body(key, party["id"], 999), headers=admin)
    assert r.status_code == 409, r.text


@pytest.mark.parametrize("path", list(CASES))
async def test_needs_write_and_own_only_is_narrowed(ctx, path):
    client, company, admin = ctx
    doctype, key, make_party = CASES[path]
    party = await make_party(client, admin, "Acme Traders")
    draft = (await client.post(f"{API}/{path}", json=_body(key, party["id"], 100), headers=admin)).json()
    await _user(company["id"], "reader@test.io", {doctype: {"read"}})
    reader = await _login(client, "reader@test.io", company["id"])
    r = await client.put(f"{API}/{path}/{draft['id']}", json=_body(key, party["id"], 5), headers=reader)
    assert r.status_code == 403, r.text

    # a writer who may only touch their own documents cannot edit the admin's draft
    from app.core.database import async_session_factory
    from app.models.core import RolePermission

    await _user(company["id"], "own@test.io", {doctype: {"read", "write", "create"}})
    own = await _login(client, "own@test.io", company["id"])
    made = await client.post(f"{API}/{path}", json=_body(key, party["id"], 100), headers=own)
    assert made.status_code == 201, made.text
    mine = made.json()
    async with async_session_factory() as db:
        for rp in (await db.scalars(select(RolePermission).where(
                RolePermission.role == "Role own@test.io"))).all():
            rp.if_owner = True
        await db.commit()
    r = await client.put(f"{API}/{path}/{draft['id']}", json=_body(key, party["id"], 5), headers=own)
    assert r.status_code == 403, r.text
    r = await client.put(f"{API}/{path}/{mine['id']}", json=_body(key, party["id"], 7), headers=own)
    assert r.status_code == 200, r.text
