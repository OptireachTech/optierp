"""Access management, Phase 1 (docs/USER_AND_ACCESS_MANAGEMENT_PLAN.md §5), under real RLS.

* The Team grid's options come from the roles' classification: each module's Manager / User,
  extras such as Viewer, and presets. A practice gets its profiles, not the grid.
* A business member can hold any mix of grid roles; Team shows the preset they match exactly
  or "custom", and changing them replaces only the roles Team manages.
* Manufacturing User and Viewer (migration 0130) do what they say, and no more.
* "What can they do" reads a member's access module by module.
"""

import pytest

from tests.rls.test_rls_organisations import API, PW, _h, _signup, app_client  # noqa: F401

pytestmark = pytest.mark.asyncio


async def _add(client, owner, email, **access):
    resp = await client.post(f"{API}/organisation/team", headers=owner, json={
        "first_name": email.split("@")[0], "email": email, "password": PW, **access})
    return resp


async def _login(client, email):
    return _h(await client.post(f"{API}/auth/login", json={"email": email, "password": PW}))


async def test_grid_options_come_from_role_classification(app_client):  # noqa: F811
    client = app_client
    owner, _ = await _signup(client, "business", "Grid Traders", "owner@grid.in")
    opts = (await client.get(f"{API}/organisation/access-options", headers=owner)).json()
    assert opts["grid"] is True and opts["owner_role"] == "System Manager"
    rows = {m["key"]: m for m in opts["modules"]}
    assert list(rows) == ["selling", "buying", "stock", "manufacturing", "accounting", "secretarial"]
    assert (rows["manufacturing"]["manager"]["name"], rows["manufacturing"]["user"]["name"]) == (
        "Manufacturing Manager", "Manufacturing User")
    assert rows["secretarial"]["enabled"] is False  # opt-in module, still assignable
    assert {r["name"] for r in opts["extra_roles"]} >= {"Viewer", "CS Trainee", "Compliance Reviewer"}
    presets = {p["key"]: p["roles"] for p in opts["presets"]}
    assert presets["store_keeper"] == ["Stock User"]
    assert presets["production_supervisor"] == ["Manufacturing Manager", "Stock User"]

    partner, _ = await _signup(client, "ca", "Grid and Co", "partner@gridco.in")
    firm = (await client.get(f"{API}/organisation/access-options", headers=partner)).json()
    assert firm["grid"] is False and {p["key"] for p in firm["presets"]} == {"partner", "manager", "staff", "article"}
    resp = await _add(client, partner, "staff@gridco.in", roles=["Sales User"])
    assert resp.status_code == 422 and "partner or staff" in resp.text

    member = (await _add(client, owner, "clerk@grid.in", profile="data_entry")).json()
    assert (await client.get(f"{API}/organisation/access-options", headers=await _login(client, "clerk@grid.in"))
            ).status_code == 403
    assert member["roles"] == sorted(["Accounts User", "Sales User", "Purchase User", "Stock User"])


async def test_a_member_holds_any_mix_and_team_shows_preset_or_custom(app_client):  # noqa: F811
    client = app_client
    owner, _ = await _signup(client, "business", "Mix Retail", "owner@mix.in")
    added = await _add(client, owner, "counter@mix.in", roles=["Sales User", "Stock User"])
    assert added.status_code == 201, added.text
    member = added.json()
    assert member["profile"] == "custom" and member["roles"] == ["Sales User", "Stock User"]
    counter = await _login(client, "counter@mix.in")
    assert (await client.get(f"{API}/delivery-notes", headers=counter)).status_code == 200
    assert (await client.get(f"{API}/payment-entries", headers=counter)).status_code == 403

    # Down to one role: now it is a preset.
    changed = await client.patch(f"{API}/organisation/team/{member['user_id']}", headers=owner,
                                 json={"roles": ["Stock User"]})
    assert changed.status_code == 200 and changed.json()["profile"] == "store_keeper", changed.text
    team = {m["email"]: m for m in (await client.get(f"{API}/organisation/team", headers=owner)).json()}
    assert team["counter@mix.in"]["profile"] == "store_keeper" and team["counter@mix.in"]["roles"] == ["Stock User"]
    assert team["owner@mix.in"]["profile"] == "owner"

    # Owner covers everything, so it is stored alone.
    promoted = await client.patch(f"{API}/organisation/team/{member['user_id']}", headers=owner,
                                  json={"roles": ["System Manager", "Stock User"]})
    assert promoted.json()["roles"] == ["System Manager"] and promoted.json()["profile"] == "owner"


async def test_the_grid_refuses_roles_it_does_not_give_and_keeps_an_owner(app_client):  # noqa: F811
    client = app_client
    owner, token = await _signup(client, "business", "Safe Foods", "owner@safe.in")
    for refused in ("Practice Staff", "Delegated CA Bookkeeping", "Practice Accountant", "Employee", "No Such Role"):
        resp = await _add(client, owner, f"x{len(refused)}@safe.in", roles=["Stock User", refused])
        assert resp.status_code == 422, (refused, resp.text)
    resp = await client.patch(f"{API}/organisation/team/{token['user_id']}", headers=owner,
                              json={"roles": ["Sales Manager"]})
    assert resp.status_code == 422 and "at least one owner" in resp.text
    assert (await _add(client, owner, "both@safe.in", profile="viewer", roles=["Viewer"])).status_code == 422


async def test_manufacturing_user_and_viewer_do_what_they_say(app_client):  # noqa: F811
    client = app_client
    owner, _ = await _signup(client, "business", "Forge Works", "owner@forge.in")
    assert (await _add(client, owner, "floor@forge.in", profile="production_operator")).status_code == 201
    assert (await _add(client, owner, "auditor@forge.in", profile="viewer")).status_code == 201
    floor = await _login(client, "floor@forge.in")
    viewer = await _login(client, "auditor@forge.in")

    for path in ("work-orders", "job-cards", "boms", "items", "warehouses"):
        assert (await client.get(f"{API}/{path}", headers=floor)).status_code == 200, path
    assert (await client.get(f"{API}/customers", headers=floor)).status_code == 403
    assert (await client.post(f"{API}/boms", headers=floor, json={})).status_code == 403  # reads BOMs only

    for path in ("sales-invoices", "purchase-orders", "delivery-notes", "work-orders", "customers", "journal-entries"):
        assert (await client.get(f"{API}/{path}", headers=viewer)).status_code == 200, path
    assert (await client.post(f"{API}/sales-invoices", headers=viewer, json={})).status_code == 403
    assert (await client.get(f"{API}/organisation/team", headers=viewer)).status_code == 403


async def test_what_can_they_do(app_client):  # noqa: F811
    client = app_client
    owner, token = await _signup(client, "business", "Ask Stores", "owner@ask.in")
    store = (await _add(client, owner, "store@ask.in", profile="store_keeper")).json()
    clerk = (await _add(client, owner, "clerk@ask.in", profile="accounts_assistant")).json()

    access = (await client.get(f"{API}/organisation/team/{store['user_id']}/access", headers=owner)).json()
    levels = {m["module"]: m["level"] for m in access["modules"]}
    assert levels["stock"] == "enter" and levels["selling"] == "lookup" and levels["accounting"] == "none"
    assert access["owner"] is False and access["roles"] == ["Stock User"]
    stock = {d["doctype"]: d["actions"] for m in access["modules"] if m["module"] == "stock" for d in m["doctypes"]}
    assert "submit" in stock["Delivery Note"] and "cancel" not in stock["Delivery Note"]

    me = await _login(client, "store@ask.in")
    assert (await client.get(f"{API}/organisation/team/{store['user_id']}/access", headers=me)).status_code == 200
    assert (await client.get(f"{API}/organisation/team/{clerk['user_id']}/access", headers=me)).status_code == 403
    mine = (await client.get(f"{API}/organisation/team/{token['user_id']}/access", headers=owner)).json()
    assert mine["owner"] is True and {m["level"] for m in mine["modules"]} == {"full"}
