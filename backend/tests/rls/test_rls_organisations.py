"""Organisations, roles and connections end to end, under real RLS and the real role matrix.

docs/CA_CS_CLIENT_ONBOARDING_PLAN.md section 12. Everyone here signs up through
``/auth/signup`` and acts through their own access profile. The platform admin only exists
because the ``ctx`` fixture creates one. The role catalogue and permission matrix are
seeded from ``scripts/seed.py``, so non-admin permissions (accountant, staff, a connected
CA) are exercised for real rather than through System Manager's bypass.
"""

import pytest
import pytest_asyncio

pytestmark = pytest.mark.asyncio

PW = "Str0ng!Pass123"
API = "/api/v1"


@pytest_asyncio.fixture()
async def app_client(ctx):
    from sqlalchemy import select

    from app.core.database import async_session_factory
    from app.models.core import Role
    from scripts.seed import _load, seed_permissions

    async with async_session_factory() as db:
        existing = {r.name: r for r in (await db.scalars(select(Role))).all()}
        for row in _load("roles.json"):
            if row["name"] not in existing:
                db.add(Role(**row))
            else:  # e.g. System Manager, made by the ctx fixture: classify it as the seed does
                for key in ("kind", "module", "level", "assignable"):
                    setattr(existing[row["name"]], key, row[key])
        await db.flush()
        await seed_permissions(db)
        await db.commit()
    client, _company, _admin = ctx
    return client


def _h(resp) -> dict:
    assert resp.status_code in (200, 201), resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


async def _signup(client, org_type, name, email, *, verified=True, **extra):
    resp = await client.post(f"{API}/auth/signup", json={
        "org_type": org_type, "org_name": name, "first_name": name.split()[0], "email": email,
        "password": PW, **extra})
    assert resp.status_code == 201, resp.text
    if verified:
        # Sign-up emails a confirmation link (Phase 4); a practice must have used it before it
        # can email businesses. Suites that are not about that start confirmed.
        await _mark_verified(email)
    return _h(resp), resp.json()


async def _mark_verified(email):
    from sqlalchemy import text as sql

    from app.core.database import async_session_factory

    async with async_session_factory() as db:
        await db.execute(sql("UPDATE users SET email_verified_at = now() WHERE lower(email) = lower(:e)"), {"e": email})
        await db.commit()


async def _login(client, email, password=PW):
    return _h(await client.post(f"{API}/auth/login", json={"email": email, "password": password}))


async def _add_member(client, headers, email, profile):
    resp = await client.post(f"{API}/organisation/team", headers=headers, json={
        "first_name": email.split("@")[0], "email": email, "password": PW, "profile": profile})
    assert resp.status_code == 201, resp.text
    return resp.json()["user_id"], await _login(client, email)


async def _switch(client, headers, company_id):
    return await client.post(f"{API}/auth/switch-company", json={"company_id": company_id}, headers=headers)


# --- business onboarding ------------------------------------------------------------


async def test_a_business_signs_up_and_gets_its_own_onboarding(app_client):
    client = app_client
    owner, token = await _signup(client, "business", "A Traders Pvt Ltd", "owner@atraders.in",
                                 gstin="27AABCA1234K1Z5", services=["books", "gst", "secretarial"])
    org = (await client.get(f"{API}/organisation", headers=owner)).json()
    assert org["org_type"] == "business" and org["my_profile"] == "owner" and org["is_admin"] is True
    assert {p["key"] for p in org["profiles"]} == {
        "owner", "accountant", "data_entry", "accounts_assistant", "sales_executive", "purchase_executive",
        "store_keeper", "production_supervisor", "production_operator", "company_secretary", "viewer"}

    self_row = (await client.get(f"{API}/organisation/getting-started", headers=owner)).json()
    assert self_row["relationship"] == "self" and self_row["books_company_id"] == token["company_id"]
    checklist = (await client.get(f"{API}/practice/clients/{self_row['id']}/checklist", headers=owner)).json()
    items = {i["key"]: i["status"] for i in checklist["items"]}
    assert items["books_company"] == "done" and items["coa_ready"] == "done" and items["gstin_set"] == "done"
    assert items["cs_entity"] == "done"

    # Team: an accountant can keep the books but not manage people; data entry can read journals.
    _, accountant = await _add_member(client, owner, "acct@atraders.in", "accountant")
    me = (await client.get(f"{API}/organisation", headers=accountant)).json()
    assert me["my_profile"] == "accountant" and me["is_admin"] is False
    assert (await client.get(f"{API}/journal-entries", headers=accountant)).status_code == 200
    assert (await client.get(f"{API}/migration/imports", headers=accountant)).status_code == 200
    assert (await client.get(f"{API}/organisation/team", headers=accountant)).status_code == 403
    _, clerk = await _add_member(client, owner, "clerk@atraders.in", "data_entry")
    assert (await client.get(f"{API}/journal-entries", headers=clerk)).status_code == 200
    team = (await client.get(f"{API}/organisation/team", headers=owner)).json()
    assert {m["profile"] for m in team} == {"owner", "accountant", "data_entry"}


# --- a CA firm connects to a business that is already on OptiERP ---------------------


async def test_a_ca_firm_connects_to_a_business_and_assigns_staff(app_client):
    client = app_client
    owner, biz = await _signup(client, "business", "B Retail LLP", "owner@bretail.in", constitution="llp")
    partner, firm = await _signup(client, "ca", "Mehta and Co", "partner@mehta.in")
    org = (await client.get(f"{API}/organisation", headers=partner)).json()
    assert org["is_practice"] and org["my_profile"] == "partner"

    code = (await client.post(f"{API}/practice/connections", headers=partner,
                              json={"services": ["books", "gst", "tds"]})).json()["code"]
    preview = (await client.post(f"{API}/organisation/advisors/preview", headers=owner, json={"code": code})).json()
    assert preview["firm_name"] == "Mehta and Co" and preview["scope"] == "accounting"
    advisors = await client.post(f"{API}/organisation/advisors/accept", headers=owner, json={"code": code})
    assert advisors.status_code == 200, advisors.text
    assert advisors.json()[0]["firm_name"] == "Mehta and Co"

    listing = (await client.get(f"{API}/practice/clients", headers=partner)).json()
    connected = next(c for c in listing if c["relationship"] == "connected")
    assert connected["client_name"] == "B Retail LLP" and connected["books_company_id"] == biz["company_id"]

    # The partner works in the business's books with the widened bookkeeping rung.
    inside = _h(await _switch(client, partner, biz["company_id"]))
    assert (await client.get(f"{API}/journal-entries", headers=inside)).status_code == 200
    assert (await client.get(f"{API}/migration/imports", headers=inside)).status_code == 200, \
        "a connected CA must be able to import the client's data"
    assert (await client.get(f"{API}/organisation/team", headers=inside)).status_code == 403
    assert (await client.get(f"{API}/organisation", headers=inside)).json()["acting_as_advisor"] is True

    # Staff: invisible clients until assigned; access follows the assignment both ways.
    staff_id, staff = await _add_member(client, partner, "article@mehta.in", "staff")
    assert (await client.get(f"{API}/practice/clients", headers=staff)).json() == []
    assert (await client.post(f"{API}/practice/clients", headers=staff,
                              json={"client_name": "X", "services": ["books"]})).status_code == 403
    assert (await _switch(client, staff, biz["company_id"])).status_code == 403

    resp = await client.put(f"{API}/practice/clients/{connected['id']}/team", headers=partner,
                            json={"user_ids": [staff_id]})
    assert resp.status_code == 200, resp.text
    assert [c["id"] for c in (await client.get(f"{API}/practice/clients", headers=staff)).json()] == [connected["id"]]
    staff_inside = _h(await _switch(client, staff, biz["company_id"]))
    assert (await client.get(f"{API}/journal-entries", headers=staff_inside)).status_code == 200
    people = (await client.get(f"{API}/organisation/advisors", headers=owner)).json()[0]["people"]
    assert any("article@mehta.in" in p for p in people), "the business must see who works on its books"

    await client.put(f"{API}/practice/clients/{connected['id']}/team", headers=partner, json={"user_ids": []})
    assert (await _switch(client, staff, biz["company_id"])).status_code == 403

    # The business ends the connection: access goes, the client is archived in the practice.
    engagement_id = (await client.get(f"{API}/organisation/advisors", headers=owner)).json()[0]["engagement_id"]
    ended = await client.post(f"{API}/organisation/advisors/{engagement_id}/end", headers=owner, json={})
    assert ended.status_code == 200 and ended.json() == []
    assert (await _switch(client, partner, biz["company_id"])).status_code == 403
    listing = (await client.get(f"{API}/practice/clients", headers=partner)).json()
    assert next(c for c in listing if c["id"] == connected["id"])["status"] == "archived"


# --- staff on managed clients -------------------------------------------------------


async def test_staff_see_and_open_only_their_assigned_managed_clients(app_client):
    client = app_client
    partner, firm = await _signup(client, "ca_cs", "Shah Associates", "partner@shah.in")
    x = (await client.post(f"{API}/practice/clients", headers=partner, json={
        "client_name": "X Pvt Ltd", "services": ["books", "secretarial"], "cin": "U12345MH2020PTC111111"})).json()
    y = (await client.post(f"{API}/practice/clients", headers=partner, json={
        "client_name": "Y Pvt Ltd", "services": ["books", "secretarial"], "cin": "U12345MH2020PTC222222"})).json()
    staff_id, staff = await _add_member(client, partner, "staff@shah.in", "staff")

    # Before assignment the staff member holds no secretarial role at all: never unrestricted.
    assert (await client.get(f"{API}/secretarial/entities", headers=staff)).status_code == 403

    await client.put(f"{API}/practice/clients/{x['id']}/team", headers=partner, json={"user_ids": [staff_id]})
    assert [c["id"] for c in (await client.get(f"{API}/practice/clients", headers=staff)).json()] == [x["id"]]
    assert (await client.get(f"{API}/practice/clients/{y['id']}", headers=staff)).status_code == 404
    staff = await _login(client, "staff@shah.in")  # pick up the projected role
    entities = (await client.get(f"{API}/secretarial/entities", headers=staff)).json()["items"]
    assert [e["id"] for e in entities] == [x["secretarial_entity_id"]], "confined to the assigned entity"
    assert len((await client.get(f"{API}/secretarial/entities", headers=partner)).json()["items"]) >= 2

    books = _h(await _switch(client, staff, x["books_company_id"]))
    assert (await client.get(f"{API}/journal-entries", headers=books)).status_code == 200
    assert (await _switch(client, staff, y["books_company_id"])).status_code == 403

    # Staff can work the checklist of an assigned client but not change its team.
    item = await client.put(f"{API}/practice/clients/{x['id']}/checklist/print_settings", headers=staff,
                            json={"status": "pass"})
    assert item.status_code == 200, item.text
    assert (await client.put(f"{API}/practice/clients/{x['id']}/team", headers=staff,
                             json={"user_ids": []})).status_code in (403,)

    # A second partner can open books the first one created.
    _, partner2 = await _add_member(client, partner, "partner2@shah.in", "partner")
    assert (await _switch(client, partner2, x["books_company_id"])).status_code == 403
    opened = await client.post(f"{API}/practice/clients/{x['id']}/open", headers=partner2)
    assert opened.status_code == 200, opened.text
    assert (await _switch(client, partner2, x["books_company_id"])).status_code == 200

    # Removing the staff member takes every access away.
    assert (await client.delete(f"{API}/organisation/team/{staff_id}", headers=partner)).status_code == 204
    assert (await _switch(client, staff, x["books_company_id"])).status_code in (401, 403)


# --- sign-up rules ------------------------------------------------------------------


async def test_signup_rules(app_client, monkeypatch):
    from app.core.config import get_settings

    client = app_client
    await _signup(client, "cs", "Iyer CS Practice", "cs@iyer.in")
    dup = await client.post(f"{API}/auth/signup", json={
        "org_type": "business", "org_name": "Another One", "first_name": "A", "email": "CS@iyer.in",
        "password": PW})
    assert dup.status_code == 409, dup.text
    bad = await client.post(f"{API}/auth/signup", json={
        "org_type": "business", "org_name": "Prop Shop", "first_name": "P", "email": "p@prop.in",
        "password": PW, "constitution": "proprietorship", "services": ["books", "itr"]})
    assert bad.status_code == 422 and "ITR-6" in bad.text

    monkeypatch.setenv("SIGNUP_CODE", "PILOT-2026")
    get_settings.cache_clear()
    try:
        assert (await client.get(f"{API}/auth/signup-options")).json() == {"open": True, "code_required": True}
        body = {"org_type": "ca", "org_name": "Gated CA", "first_name": "G", "email": "g@gated.in", "password": PW}
        assert (await client.post(f"{API}/auth/signup", json=body)).status_code == 422
        ok = await client.post(f"{API}/auth/signup", json={**body, "signup_code": "PILOT-2026"})
        assert ok.status_code == 201, ok.text
        monkeypatch.setenv("SIGNUP_ENABLED", "false")
        get_settings.cache_clear()
        closed = await client.post(f"{API}/auth/signup", json={**body, "email": "h@gated.in",
                                                               "org_name": "Gated Two", "signup_code": "PILOT-2026"})
        assert closed.status_code == 403
    finally:
        get_settings.cache_clear()
