"""Access management, Phase 0 (docs/USER_AND_ACCESS_MANAGEMENT_PLAN.md), under real RLS.

* Roles carry their classification, and the ones engagement / assignment code writes
  (delegated, projected) or that have no module yet (inactive) cannot be given by hand.
* Built-in roles can read what their documents' forms pick from (migration 0129): a Stock
  User lists customers for a Delivery Note, and still cannot see payments.
* The scan-to-rows OCR endpoint needs create on a document it fills.
* Removing someone ends their access here at once; an account left with no organisation is
  closed and its sessions revoked.
"""

import pytest

from app.core.config import get_settings
from tests.rls.test_rls_organisations import API, PW, _add_member, _h, _signup, app_client  # noqa: F401

pytestmark = pytest.mark.asyncio


async def _user(client, owner, email, roles):
    resp = await client.post(f"{API}/users", headers=owner, json={
        "email": email, "first_name": email.split("@")[0], "password": PW, "roles": roles})
    return resp


async def test_roles_are_classified_and_only_assignable_ones_can_be_given(app_client):  # noqa: F811
    client = app_client
    owner, _ = await _signup(client, "business", "Kiran Traders", "owner@kiran.in")

    roles = {r["name"]: r for r in (await client.get(f"{API}/roles", headers=owner)).json()}
    stock = roles["Stock User"]
    assert (stock["kind"], stock["module"], stock["level"], stock["assignable"]) == ("module", "stock", "user", True)
    assert roles["Delegated CA Bookkeeping"]["kind"] == "delegated" and not roles["Delegated CA Bookkeeping"]["assignable"]
    assert roles["Practice Accountant"]["kind"] == "projected" and not roles["Practice Accountant"]["assignable"]
    assert roles["Employee"]["kind"] == "inactive" and not roles["Employee"]["assignable"]

    for refused in ("Delegated CA Bookkeeping", "Practice Accountant", "Employee"):
        resp = await _user(client, owner, f"x-{refused.split()[0].lower()}@kiran.in", ["Stock User", refused])
        assert resp.status_code == 422, (refused, resp.text)
        assert "cannot be given by hand" in resp.text

    assert (await _user(client, owner, "store@kiran.in", ["Stock User"])).status_code == 201


async def test_stock_user_reads_customers_for_a_delivery_note_but_not_payments(app_client):  # noqa: F811
    client = app_client
    owner, _ = await _signup(client, "business", "Mehta Steel", "owner@mehta.in")
    assert (await _user(client, owner, "store@mehta.in", ["Stock User"])).status_code == 201
    store = _h(await client.post(f"{API}/auth/login", json={"email": "store@mehta.in", "password": PW}))

    assert (await client.get(f"{API}/customers", headers=store)).status_code == 200, "prerequisite read (0129)"
    assert (await client.get(f"{API}/payment-entries", headers=store)).status_code == 403


async def test_ocr_extract_needs_create_on_a_document_it_fills(app_client):  # noqa: F811
    client = app_client
    owner, _ = await _signup(client, "business", "Desai Foods", "owner@desai.in")
    assert (await _user(client, owner, "review@desai.in", ["Compliance Reviewer"])).status_code == 201
    reviewer = _h(await client.post(f"{API}/auth/login", json={"email": "review@desai.in", "password": PW}))
    body = {"content_base64": "aGVsbG8=", "file_name": "bill.png", "mime_type": "image/png"}

    assert (await client.post(f"{API}/ocr/extract", headers=reviewer, json=body)).status_code == 403
    # The owner may create invoices, so passes the gate (and then meets the unconfigured provider).
    assert (await client.post(f"{API}/ocr/extract", headers=owner, json=body)).status_code != 403


async def test_removing_the_last_organisation_closes_the_account_and_its_sessions(app_client):  # noqa: F811
    client = app_client
    owner, _ = await _signup(client, "business", "Rao Electricals", "owner@rao.in")
    member_id, _ = await _add_member(client, owner, "clerk@rao.in", "data_entry")
    login = await client.post(f"{API}/auth/login", json={"email": "clerk@rao.in", "password": PW})
    clerk = _h(login)
    cookie = get_settings().refresh_cookie_name
    refresh_token = login.cookies.get(cookie)
    assert refresh_token, "login sets a refresh cookie"
    assert (await client.get(f"{API}/customers", headers=clerk)).status_code == 200

    assert (await client.delete(f"{API}/organisation/team/{member_id}", headers=owner)).status_code == 204

    after = await client.get(f"{API}/customers", headers=clerk)
    assert after.status_code == 401 and "ERR_COMPANY_ACCESS_ENDED" in after.text, "ends on the next request"
    client.cookies.clear()
    client.cookies.set(cookie, refresh_token)
    refreshed = await client.post(f"{API}/auth/refresh")
    client.cookies.clear()
    assert refreshed.status_code == 401, refreshed.text
