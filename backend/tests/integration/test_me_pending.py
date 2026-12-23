"""Integration: GET /me/pending — drafts the person may submit, across document types."""

import pytest

from tests.integration.analytics_helpers import API, customer
from tests.integration.conftest import PW, coa_account

pytestmark = pytest.mark.asyncio


async def _user(company_id, email, grants):
    """A user whose one role holds ``grants``: {doctype: {"submit"}} and so on."""
    from app.core.database import async_session_factory
    from app.core.security import hash_password
    from app.models.core import Role, RolePermission, User, UserRole

    role = f"Role {email}"
    async with async_session_factory() as db:
        db.add(Role(name=role, is_system=False))
        for doctype, actions in grants.items():
            db.add(RolePermission(role=role, doctype=doctype, company_id=None,
                                  **{f"can_{a}": True for a in actions}))
        user = User(email=email, first_name="Sam", last_name="Tester", hashed_password=hash_password(PW))
        db.add(user)
        await db.flush()
        db.add(UserRole(user_id=user.id, role=role, company_id=company_id))
        await db.commit()


async def _login(client, email, company_id):
    r = await client.post(f"{API}/auth/login", json={"email": email, "password": PW, "company_id": str(company_id)})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


async def test_pending_lists_only_drafts_the_caller_can_submit(ctx):
    client, company, admin = ctx
    cust = await customer(client, admin, "Acme Traders")
    cash = await coa_account(client, company, admin, "Cash")
    other = await coa_account(client, company, admin, "Travel Expenses")

    async def draft_invoice(rate):
        r = await client.post(f"{API}/sales-invoices", json={
            "customer_id": cust["id"], "posting_date": "2026-06-10",
            "items": [{"item_name": "Widget", "qty": 1, "rate": rate}]}, headers=admin)
        assert r.status_code == 201, r.text
        return r.json()

    d1, d2 = await draft_invoice(1000), await draft_invoice(2000)
    done = await draft_invoice(500)
    assert (await client.post(f"{API}/sales-invoices/{done['id']}/submit", headers=admin)).status_code == 200
    je = await client.post(f"{API}/journal-entries", json={
        "posting_date": "2026-06-10",
        "accounts": [{"account_id": cash["id"], "debit": 700}, {"account_id": other["id"], "credit": 700}]},
        headers=admin)
    assert je.status_code == 201, je.text

    r = await client.get(f"{API}/me/pending", headers=admin)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] == 3                       # two invoices + the journal entry; not the submitted one
    assert body["by_doctype"] == {"Sales Invoice": 2, "Journal Entry": 1}
    inv = next(i for i in body["items"] if i["id"] == d2["id"])
    assert inv["doctype"] == "Sales Invoice" and inv["party_name"] == "Acme Traders"
    assert float(inv["amount"]) >= 2000 and inv["number"] and inv["created_by_name"]
    assert inv["path"] == f"/sales-invoices/{d2['id']}"
    assert done["id"] not in {i["id"] for i in body["items"]}

    # paging and the cheap count for the Home badge
    page = (await client.get(f"{API}/me/pending", params={"page": 2, "page_size": 2}, headers=admin)).json()
    assert page["total"] == 3 and len(page["items"]) == 1
    assert (await client.get(f"{API}/me/pending/count", headers=admin)).json()["total"] == 3
    only = (await client.get(f"{API}/me/pending", params={"doctype": "Journal Entry"}, headers=admin)).json()
    assert only["total"] == 1 and only["items"][0]["doctype"] == "Journal Entry"

    # a person who may submit invoices but not journals sees just the invoices; one who may not submit sees none
    await _user(company["id"], "acct@test.io", {"Sales Invoice": {"read", "submit"}, "Journal Entry": {"read"}})
    await _user(company["id"], "clerk@test.io", {"Sales Invoice": {"read", "create"}})
    acct = await _login(client, "acct@test.io", company["id"])
    got = (await client.get(f"{API}/me/pending", headers=acct)).json()
    assert got["total"] == 2 and set(got["by_doctype"]) == {"Sales Invoice"}
    clerk = await _login(client, "clerk@test.io", company["id"])
    assert (await client.get(f"{API}/me/pending", headers=clerk)).json() == {
        "items": [], "total": 0, "page": 1, "page_size": 20, "by_doctype": {}}
