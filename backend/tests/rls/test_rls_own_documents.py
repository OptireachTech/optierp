"""Own documents only (docs/USER_AND_ACCESS_MANAGEMENT_PLAN.md §20, Phase 6) under real RLS.

An owner limits one sales executive to the documents they raised: lists, the document by its
address and actions on it follow at once, from the database's own policies; a colleague and the
owner still see everything; lifting the limit restores it. Owners cannot be limited, only owners
and partners may set it, a practice may not, and every change is audited.
"""

import csv
import io

import pytest
from sqlalchemy import select

from tests.integration.test_module03_05_supply_chain import make_item, make_warehouse
from tests.rls.test_rls_organisations import API, PW, _h, _signup, app_client  # noqa: F401

pytestmark = pytest.mark.asyncio


async def _member(client, owner, email, profile):
    resp = await client.post(f"{API}/organisation/team", headers=owner, json={
        "first_name": email.split("@")[0].title(), "email": email, "password": PW, "profile": profile})
    assert resp.status_code == 201, resp.text
    return resp.json()["user_id"], _h(await client.post(f"{API}/auth/login", json={"email": email, "password": PW}))


async def _quotation(client, headers, customer_id, item_id):
    resp = await client.post(f"{API}/quotations", headers=headers, json={
        "customer_id": customer_id, "posting_date": "2026-12-01", "items": [{"item_id": item_id, "qty": "2"}]})
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


async def _listed(client, headers):
    resp = await client.get(f"{API}/quotations", headers=headers, params={"page_size": 50})
    assert resp.status_code == 200, resp.text
    return {q["id"] for q in resp.json()["items"]}


async def _scope(client, headers, member_id, areas):
    return await client.put(f"{API}/organisation/team/{member_id}/document-scope", headers=headers,
                            json={"areas": areas})


async def test_a_sales_executive_sees_only_their_own_quotations(app_client):  # noqa: F811
    client = app_client
    owner, biz = await _signup(client, "business", "Kilo Traders", "owner@kilo.in")
    wh = await make_warehouse(client, owner, "Main")
    item = await make_item(client, owner, "KILO-1", wh["id"])
    customer = (await client.post(f"{API}/customers", headers=owner, json={"customer_name": "Lima Stores"})).json()
    rep1_id, rep1 = await _member(client, owner, "rep1@kilo.in", "sales_executive")
    rep2_id, rep2 = await _member(client, owner, "rep2@kilo.in", "sales_executive")
    q1 = await _quotation(client, rep1, customer["id"], item["id"])
    q2 = await _quotation(client, rep2, customer["id"], item["id"])
    q3 = await _quotation(client, owner, customer["id"], item["id"])
    assert await _listed(client, rep1) == {q1, q2, q3}

    set_ = await _scope(client, owner, rep1_id, ["selling"])
    assert set_.status_code == 200, set_.text
    assert set_.json()["areas"] == ["selling"]

    # At once, from the database: rep1's list, the others' quotations by address, and actions on them.
    assert await _listed(client, rep1) == {q1}
    assert (await client.get(f"{API}/quotations/{q1}", headers=rep1)).status_code == 200
    assert (await client.get(f"{API}/quotations/{q2}", headers=rep1)).status_code == 404
    assert (await client.post(f"{API}/quotations/{q3}/submit", headers=rep1)).status_code == 404
    # New work is theirs and stays visible.
    q4 = await _quotation(client, rep1, customer["id"], item["id"])
    assert await _listed(client, rep1) == {q1, q4}
    # A colleague and the owner see everything.
    assert await _listed(client, rep2) == {q1, q2, q3, q4}
    assert await _listed(client, owner) == {q1, q2, q3, q4}

    # Shown where people look.
    me = (await client.get(f"{API}/auth/me/access", headers=rep1)).json()
    assert me["own_documents"] == ["selling"]
    assert (await client.get(f"{API}/auth/me/access", headers=rep2)).json()["own_documents"] == []
    team = {m["email"]: m for m in (await client.get(f"{API}/organisation/team", headers=owner)).json()}
    assert team["rep1@kilo.in"]["own_documents"] == ["selling"] and team["rep2@kilo.in"]["own_documents"] == []
    shown = (await client.get(f"{API}/organisation/team/{rep1_id}/access", headers=owner)).json()
    assert shown["own_documents"] == ["selling"]
    review = (await client.get(f"{API}/organisation/access-review", headers=owner)).text.lstrip("﻿")
    rows = {r["Email"]: r for r in csv.DictReader(io.StringIO(review))}
    assert rows["rep1@kilo.in"]["Own documents only"] == "Sales documents"
    assert rows["rep2@kilo.in"]["Own documents only"] == ""

    # The rules: never an owner; owners and partners only; known areas only.
    owner_id = next(m["user_id"] for m in team.values() if m["email"] == "owner@kilo.in")
    refused = await _scope(client, owner, owner_id, ["selling"])
    assert refused.status_code == 422 and "owner" in refused.text
    assert (await _scope(client, rep2, rep1_id, [])).status_code == 403
    assert (await _scope(client, owner, rep1_id, ["stock"])).status_code == 422

    # Lifting the limit restores everything.
    assert (await _scope(client, owner, rep1_id, [])).json()["areas"] == []
    assert await _listed(client, rep1) == {q1, q2, q3, q4}

    from app.core.database import async_session_factory, set_company_context
    from app.models.core import AuditLog

    async with async_session_factory() as db:
        await set_company_context(db, biz["company_id"])
        changes = (await db.scalars(select(AuditLog).where(
            AuditLog.doctype == "Member Document Scope", AuditLog.company_id == biz["company_id"])
            .order_by(AuditLog.creation))).all()
    assert [c.data_after["own_documents"] for c in changes] == [["selling"], []]


async def test_a_practice_cannot_limit_its_staff_this_way(app_client):  # noqa: F811
    client = app_client
    partner, _ = await _signup(client, "ca", "Mike and Co", "partner@mike.in")
    staff_id, _staff = await _member(client, partner, "staff@mike.in", "staff")
    refused = await _scope(client, partner, staff_id, ["selling"])
    assert refused.status_code == 422 and "business" in refused.text
