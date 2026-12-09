"""Access management, Phase 2 (docs/USER_AND_ACCESS_MANAGEMENT_PLAN.md §7.4), under real RLS.

``GET /auth/me/access`` is what the launcher, menus, router and buttons read. It must say exactly
what the server will allow: the same roles (re-read per request), the same OR of global and company
rows, and it must follow a change on Team at once.
"""

import pytest

from tests.rls.test_rls_organisations import API, PW, _h, _signup, app_client  # noqa: F401

pytestmark = pytest.mark.asyncio


async def _member(client, owner, email, profile):
    resp = await client.post(f"{API}/organisation/team", headers=owner, json={
        "first_name": email.split("@")[0], "email": email, "password": PW, "profile": profile})
    assert resp.status_code == 201, resp.text
    return resp.json()["user_id"], _h(await client.post(f"{API}/auth/login", json={"email": email, "password": PW}))


async def test_my_access_matches_what_the_server_allows(app_client):  # noqa: F811
    client = app_client
    owner, _ = await _signup(client, "business", "Menu Traders", "owner@menu.in")
    mine = (await client.get(f"{API}/auth/me/access", headers=owner)).json()
    assert mine["is_owner"] is True and mine["doctypes"] == {} and set(mine["modules"].values()) == {"full"}
    assert mine["owners"] == ["Menu"]
    assert mine["masters"]["customer"] == "Customer"

    store_id, store = await _member(client, owner, "store@menu.in", "store_keeper")
    access = (await client.get(f"{API}/auth/me/access", headers=store)).json()
    assert access["is_owner"] is False and access["owners"] == ["Menu"]
    assert access["modules"]["stock"] == "enter" and access["modules"]["selling"] == "lookup"
    assert access["modules"]["accounting"] == "none"
    assert "create" in access["doctypes"]["Delivery Note"] and "cancel" not in access["doctypes"]["Delivery Note"]
    assert "Payment Entry" not in access["doctypes"]
    # Every doctype it lists can really be read, and one it leaves out cannot.
    assert (await client.get(f"{API}/delivery-notes", headers=store)).status_code == 200
    assert (await client.get(f"{API}/payment-entries", headers=store)).status_code == 403

    # A change on Team shows on the next call, without signing in again.
    await client.patch(f"{API}/organisation/team/{store_id}", headers=owner, json={"roles": ["Stock User", "Accounts User"]})
    after = (await client.get(f"{API}/auth/me/access", headers=store)).json()
    assert after["modules"]["accounting"] == "enter" and "create" in after["doctypes"]["Payment Entry"]


async def test_a_viewer_is_told_it_can_change_nothing(app_client):  # noqa: F811
    client = app_client
    owner, _ = await _signup(client, "business", "Look Stores", "owner@look.in")
    _, viewer = await _member(client, owner, "auditor@look.in", "viewer")
    access = (await client.get(f"{API}/auth/me/access", headers=viewer)).json()
    changing = {"create", "write", "submit", "cancel", "amend", "delete"}
    assert not [d for d, actions in access["doctypes"].items() if changing & set(actions)]
    assert all(access["modules"][m] == "view" for m in ("selling", "buying", "stock", "accounting"))
    assert access["modules"]["secretarial"] == "none"
