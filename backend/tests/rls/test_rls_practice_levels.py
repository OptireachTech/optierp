"""CA/CS firm roles and per-client levels under real RLS (docs/USER_AND_ACCESS_MANAGEMENT_PLAN.md §8, Phase 4).

* A practice manager sees every client and decides who works on which, but has no Team or
  firm settings, and opens a client's records only once on its team.
* View / Prepare / Full on a managed client project Practice Viewer / Practice Preparer /
  Practice Accountant into its books, and CS Trainee / CS Associate for its secretarial record.
* On a connected business a level never exceeds the grant; at Prepare the bookkeeping rung is
  Delegated CA Preparer; the business sees every name with its level.
* An article is held to View or Prepare.

What each person may do is read from ``GET /auth/me/access`` in the client's books, which is
computed from the same rows the server checks.
"""

import pytest
from sqlalchemy import select

from tests.rls.test_rls_organisations import API, _add_member, _h, _login, _signup, _switch, app_client  # noqa: F401

pytestmark = pytest.mark.asyncio


async def _actions(client, headers, company_id, doctype):
    inside = _h(await _switch(client, headers, company_id))
    access = (await client.get(f"{API}/auth/me/access", headers=inside)).json()
    return set(access["doctypes"].get(doctype, [])), inside


async def _roles_in(user_id, company_id):
    from app.core.database import async_session_factory, set_company_context
    from app.models.core import UserRole

    async with async_session_factory() as db:
        await set_company_context(db, company_id)
        return set((await db.scalars(select(UserRole.role).where(
            UserRole.user_id == user_id, UserRole.company_id == company_id))).all())


async def _team(client, headers, client_id, members):
    return await client.put(f"{API}/practice/clients/{client_id}/team", headers=headers, json={
        "members": [{"user_id": u, "access_level": lv} for u, lv in members]})


async def test_levels_on_a_managed_client(app_client):  # noqa: F811
    client = app_client
    partner, _firm = await _signup(client, "ca_cs", "Iyer and Co", "partner@iyer.in")
    x = (await client.post(f"{API}/practice/clients", headers=partner, json={
        "client_name": "X Pvt Ltd", "services": ["books", "secretarial"], "cin": "U12345MH2020PTC333333"})).json()
    staff_id, _ = await _add_member(client, partner, "staff@iyer.in", "staff")
    article_id, _ = await _add_member(client, partner, "article@iyer.in", "article")

    refused = await _team(client, partner, x["id"], [(article_id, "full")])
    assert refused.status_code == 422 and "View or Prepare" in refused.text

    team = await _team(client, partner, x["id"], [(staff_id, "view"), (article_id, "prepare")])
    assert team.status_code == 200, team.text
    shown = {m["email"]: (m["assigned"], m["access_level"], m["max_level"]) for m in team.json()}
    assert shown["staff@iyer.in"] == (True, "view", "full")
    assert shown["article@iyer.in"] == (True, "prepare", "prepare")

    books = x["books_company_id"]
    assert await _roles_in(staff_id, books) == {"Practice Viewer"}
    assert await _roles_in(article_id, books) == {"Practice Preparer"}

    staff = await _login(client, "staff@iyer.in")
    viewing, inside = await _actions(client, staff, books, "Journal Entry")
    assert "read" in viewing and not viewing & {"create", "write", "submit", "cancel"}
    assert (await client.get(f"{API}/journal-entries", headers=inside)).status_code == 200
    assert (await client.post(f"{API}/journal-entries", headers=inside, json={})).status_code == 403

    article = await _login(client, "article@iyer.in")
    preparing, inside = await _actions(client, article, books, "Sales Invoice")
    assert {"read", "create", "write"} <= preparing and not preparing & {"submit", "cancel", "amend", "delete"}
    # Past the permission check (the empty body is then refused as incomplete).
    assert (await client.post(f"{API}/journal-entries", headers=inside, json={})).status_code == 422

    # The secretarial record lives in the practice: View is CS Trainee, Prepare is CS Associate.
    assert "CS Trainee" in await _roles_in(staff_id, _firm["company_id"])
    assert "CS Associate" in await _roles_in(article_id, _firm["company_id"])

    # Raising the staff member to Full gives the full accountant role, and only that.
    assert (await _team(client, partner, x["id"], [(staff_id, "full"), (article_id, "prepare")])).status_code == 200
    assert await _roles_in(staff_id, books) == {"Practice Accountant"}
    full, _ = await _actions(client, await _login(client, "staff@iyer.in"), books, "Sales Invoice")
    assert {"submit", "cancel"} <= full
    assert "CS Associate" in await _roles_in(staff_id, _firm["company_id"])

    # The older form keeps each person's level.
    assert (await client.put(f"{API}/practice/clients/{x['id']}/team", headers=partner,
                             json={"user_ids": [staff_id, article_id]})).status_code == 200
    assert await _roles_in(article_id, books) == {"Practice Preparer"}

    # Off the team: every projected role goes.
    assert (await _team(client, partner, x["id"], [])).status_code == 200
    assert await _roles_in(staff_id, books) == set() and await _roles_in(article_id, books) == set()


async def test_a_practice_manager_sees_every_client_and_assigns_but_has_no_team(app_client):  # noqa: F811
    client = app_client
    partner, _firm = await _signup(client, "ca", "Rao and Co", "partner@rao.in")
    x = (await client.post(f"{API}/practice/clients", headers=partner, json={
        "client_name": "X Traders", "services": ["books"]})).json()
    y = (await client.post(f"{API}/practice/clients", headers=partner, json={
        "client_name": "Y Traders", "services": ["books"]})).json()
    manager_id, manager = await _add_member(client, partner, "manager@rao.in", "manager")
    staff_id, staff = await _add_member(client, partner, "staff@rao.in", "staff")

    me = (await client.get(f"{API}/organisation", headers=manager)).json()
    assert me["my_profile"] == "manager" and me["is_admin"] is False
    assert {c["id"] for c in (await client.get(f"{API}/practice/clients", headers=manager)).json()} == {x["id"], y["id"]}
    assert (await client.get(f"{API}/practice/clients", headers=staff)).json() == []

    # Assigns staff; cannot manage the firm's people or add clients.
    assert (await _team(client, manager, x["id"], [(staff_id, "prepare")])).status_code == 200
    assert [c["id"] for c in (await client.get(f"{API}/practice/clients", headers=staff)).json()] == [x["id"]]
    assert (await client.get(f"{API}/organisation/team", headers=manager)).status_code == 403
    assert (await client.post(f"{API}/practice/clients", headers=manager,
                              json={"client_name": "Z", "services": ["books"]})).status_code == 403
    # Staff cannot change a team.
    assert (await _team(client, staff, x["id"], [])).status_code == 403

    # Sees Y, but opens it only once on its team.
    closed = await client.post(f"{API}/practice/clients/{y['id']}/open", headers=manager)
    assert closed.status_code == 422 and "team" in closed.text
    assert (await _switch(client, manager, y["books_company_id"])).status_code == 403
    assert (await _team(client, manager, y["id"], [(manager_id, "full")])).status_code == 200
    assert (await client.post(f"{API}/practice/clients/{y['id']}/open", headers=manager)).status_code == 200
    assert (await _switch(client, manager, y["books_company_id"])).status_code == 200


async def test_levels_on_a_connected_business_stay_within_the_grant(app_client):  # noqa: F811
    client = app_client
    owner, biz = await _signup(client, "business", "C Foods LLP", "owner@cfoods.in", constitution="llp")
    partner, _firm = await _signup(client, "ca", "Nair and Co", "partner@nair.in")
    code = (await client.post(f"{API}/practice/connections", headers=partner,
                              json={"services": ["books", "gst"]})).json()["code"]
    assert (await client.post(f"{API}/organisation/advisors/accept", headers=owner, json={"code": code})).status_code == 200
    connected = next(c for c in (await client.get(f"{API}/practice/clients", headers=partner)).json()
                     if c["relationship"] == "connected")
    staff_id, _ = await _add_member(client, partner, "staff@nair.in", "staff")
    article_id, _ = await _add_member(client, partner, "article@nair.in", "article")

    assert (await _team(client, partner, connected["id"], [(staff_id, "view"), (article_id, "prepare")])).status_code == 200
    company = biz["company_id"]
    # A connection code grants bookkeeping with bank data (read-only); it records no services.
    reads = {"Delegated CS Facts", "Delegated CS Reports", "Delegated CS Ledger", "Delegated CS Banking"}
    assert await _roles_in(staff_id, company) == reads
    assert await _roles_in(article_id, company) == reads | {"Delegated CA Preparer"}
    assert "Delegated CA Bookkeeping" in await _roles_in(await _user_id("partner@nair.in"), company)

    preparing, _ = await _actions(client, await _login(client, "article@nair.in"), company, "Journal Entry")
    assert {"create", "write"} <= preparing and not preparing & {"submit", "cancel", "amend"}
    viewing, _ = await _actions(client, await _login(client, "staff@nair.in"), company, "Journal Entry")
    assert "read" in viewing and not viewing & {"create", "write", "submit"}

    # The business sees each person with their level.
    team = (await client.get(f"{API}/organisation/advisors", headers=owner)).json()[0]["team"]
    levels = {p["email"]: p["access_level"] for p in team}
    assert levels == {"partner@nair.in": "full", "staff@nair.in": "view", "article@nair.in": "prepare"}

    # Full gives the grant as it stands; an article never gets it.
    assert (await _team(client, partner, connected["id"], [(staff_id, "full"), (article_id, "full")])).status_code == 422
    assert (await _team(client, partner, connected["id"], [(staff_id, "full"), (article_id, "prepare")])).status_code == 200
    assert "Delegated CA Bookkeeping" in await _roles_in(staff_id, company)
    levels = {p["email"]: p["access_level"]
              for p in (await client.get(f"{API}/organisation/advisors", headers=owner)).json()[0]["team"]}
    assert levels["staff@nair.in"] == "full"


async def _user_id(email):
    from app.core.database import async_session_factory
    from app.models.core import User

    async with async_session_factory() as db:
        return await db.scalar(select(User.id).where(User.email == email))
