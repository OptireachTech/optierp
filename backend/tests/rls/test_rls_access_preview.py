"""What roles would allow, before saving (docs/USER_AND_ACCESS_MANAGEMENT_PLAN.md §21) under real RLS.

The New User form and the Team dialogs ask as roles are ticked. The answer must be what the
server will enforce once saved: the same levels "What can they do?" shows for someone holding
those roles, this company's own copy of a role included. It warns about a role that adds
nothing and a role meant for the other kind of organisation, saves nothing, and is for owners
and partners only.
"""

import pytest

from tests.rls.test_rls_organisations import API, PW, _h, _signup, app_client  # noqa: F401

pytestmark = pytest.mark.asyncio


async def _preview(client, headers, roles, status=200):
    resp = await client.post(f"{API}/organisation/access-preview", headers=headers, json={"roles": roles})
    assert resp.status_code == status, resp.text
    return resp.json()


async def test_an_owner_sees_what_roles_would_allow(app_client):  # noqa: F811
    client = app_client
    owner, _biz = await _signup(client, "business", "Hari Foods", "owner@hari.in")

    empty = await _preview(client, owner, [])
    assert empty["company_name"] == "Hari Foods" and not empty["owner"]
    assert empty["modules"] == [] and empty["warnings"] == []
    assert "Sales" in empty["no_access"] and "Practice" not in empty["no_access"]  # a business has no Practice

    sales = await _preview(client, owner, ["Sales User"])
    by_module = {m["module"]: m for m in sales["modules"]}
    assert by_module["selling"]["level"] == "enter" and by_module["selling"]["from_roles"] == ["Sales User"]
    rows = {d["doctype"]: d for m in sales["modules"] for d in m["doctypes"]}
    # A Sales User drafts invoices (an Accounts document) but does not submit them, and cancels nothing.
    assert rows["Sales Invoice"]["document"] and "create" in rows["Sales Invoice"]["actions"]
    assert "submit" not in rows["Sales Invoice"]["actions"]
    assert "submit" in rows["Sales Order"]["actions"] and not rows["Customer"]["document"]
    assert not any({"cancel", "amend", "delete"} & set(d["actions"]) for d in rows.values())
    assert "Company" not in rows  # every role reads the company: not worth listing
    assert sales["warnings"] == [] and sales["roles"][0]["summary"]

    # Saved, the same roles give exactly these levels on "What can they do?".
    resp = await client.post(f"{API}/organisation/team", headers=owner, json={
        "first_name": "Rep", "email": "rep@hari.in", "password": PW, "roles": ["Sales User"]})
    assert resp.status_code == 201, resp.text
    shown = (await client.get(f"{API}/organisation/team/{resp.json()['user_id']}/access", headers=owner)).json()
    levels = {m["module"]: m["level"] for m in shown["modules"]}
    assert all(levels[m["module"]] == m["level"] for m in sales["modules"])

    # Accounts User reads a practice record, but a business has no Practice screens.
    books = await _preview(client, owner, ["Accounts User"])
    assert "practice" not in {m["module"] for m in books["modules"]}

    both = await _preview(client, owner, ["Sales Manager", "Sales User"])
    assert both["warnings"] == ["Sales User adds nothing: Sales Manager already allows everything it does."]
    assert [r["adds_nothing"] for r in both["roles"]] == [False, True]
    assert {m["module"]: m["level"] for m in both["modules"]}["selling"] == "manage"

    owner_too = await _preview(client, owner, ["System Manager", "Viewer"])
    assert owner_too["owner"] and owner_too["no_access"] == []
    assert owner_too["warnings"][0].startswith("System Manager already gives everything")
    assert all(m["level"] == "full" for m in owner_too["modules"])

    practice = await _preview(client, owner, ["Practice Staff"])
    assert practice["warnings"] == ["Practice Staff is for a CA or CS practice. In a business it opens no records."]

    assert (await client.post(f"{API}/organisation/access-preview", headers=owner,
                              json={"roles": ["No Such Role"]})).status_code in (400, 422)


async def test_a_customised_role_is_previewed_as_this_company_has_it(app_client):  # noqa: F811
    client = app_client
    owner, _biz = await _signup(client, "business", "Indus Mart", "owner@indus.in")
    other, _ = await _signup(client, "business", "Jade Stores", "owner@jade.in")
    url = f"{API}/organisation/roles/Sales%20User"
    detail = (await client.get(url, headers=owner)).json()
    grants = {r["doctype"]: r["current"] for r in detail["rows"] if r["current"]}
    grants["Quotation"] = [a for a in grants["Quotation"] if a != "create"]
    assert (await client.put(url, headers=owner, json={"grants": grants})).status_code == 200

    def quotation(preview):
        selling = next(m for m in preview["modules"] if m["module"] == "selling")
        return next(d for d in selling["doctypes"] if d["doctype"] == "Quotation")["actions"]

    here = await _preview(client, owner, ["Sales User"])
    assert here["roles"][0]["customised"] and "create" not in quotation(here)
    elsewhere = await _preview(client, other, ["Sales User"])
    assert not elsewhere["roles"][0]["customised"] and "create" in quotation(elsewhere)


async def test_only_an_owner_or_partner_may_ask(app_client):  # noqa: F811
    client = app_client
    owner, _biz = await _signup(client, "business", "Kiran Agro", "owner@kiran.in")
    resp = await client.post(f"{API}/organisation/team", headers=owner, json={
        "first_name": "Rep", "email": "rep@kiran.in", "password": PW, "profile": "sales_executive"})
    assert resp.status_code == 201, resp.text
    rep = _h(await client.post(f"{API}/auth/login", json={"email": "rep@kiran.in", "password": PW}))
    await _preview(client, rep, ["System Manager"], status=403)

    partner, _firm = await _signup(client, "ca", "Lal and Co", "partner@lal.in")
    firm = await _preview(client, partner, ["Practice Article", "Sales User"])
    assert any(w.startswith("Sales User is for a business's own team") for w in firm["warnings"])
    assert {m["module"] for m in firm["modules"]} >= {"practice"}
