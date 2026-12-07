"""The onboarding smoothing pass, under real RLS and the real role matrix.

docs/CA_CS_CLIENT_ONBOARDING_PLAN.md section 13. What has to hold:

* one organisation cannot list, read or change another's company record, although every
  owner is a (company-scoped) System Manager. ``companies`` carries no RLS, so the service
  filter is all that stands between them;
* a password someone else chose (added to a team, or reset by the owner) must be replaced
  at first sign-in, and an owner can reset only their own team's accounts;
* a business's whole team works its Getting started list, not only the owner, and the
  list follows how the business is starting (moving from software, or fresh);
* PAN and GSTIN are checked, copied onto the books company, and changed only by an owner.
"""
# ruff: noqa: F811 -- pytest fixtures are imported by name

import pytest

from tests.rls.test_rls_organisations import API, PW, _add_member, _h, _signup, app_client  # noqa: F401

pytestmark = pytest.mark.asyncio


async def test_one_organisation_cannot_see_or_change_anothers_company(app_client, ctx):
    client = app_client
    _, _, platform = ctx
    a, a_tok = await _signup(client, "business", "Alpha Foods Pvt Ltd", "owner@alpha.in")
    b, b_tok = await _signup(client, "ca", "Beta And Co", "partner@beta.in")

    listed = (await client.get(f"{API}/companies", headers=a)).json()
    assert [c["company_name"] for c in listed["items"]] == ["Alpha Foods Pvt Ltd"]
    assert listed["total"] == 1

    other = b_tok["company_id"]
    assert (await client.get(f"{API}/companies/{other}", headers=a)).status_code == 404
    assert (await client.patch(f"{API}/companies/{other}", headers=a,
                               json={"company_name": "Renamed by Alpha"})).status_code == 404
    assert (await client.get(f"{API}/companies/{other}/chart-of-accounts", headers=a)).status_code == 404
    assert (await client.get(f"{API}/companies/{other}", headers=b)).json()["company_name"] == "Beta And Co"

    # Its own record still works, and the platform admin still sees everyone.
    assert (await client.get(f"{API}/companies/{a_tok['company_id']}", headers=a)).status_code == 200
    everyone = (await client.get(f"{API}/companies", headers=platform, params={"page_size": 50})).json()
    assert {"Alpha Foods Pvt Ltd", "Beta And Co"} <= {c["company_name"] for c in everyone["items"]}


async def test_temporary_passwords_are_replaced_and_owners_reset_only_their_team(app_client):
    client = app_client
    owner, _ = await _signup(client, "business", "Gamma Traders Pvt Ltd", "owner@gamma.in")
    other_owner, _ = await _signup(client, "business", "Delta Traders Pvt Ltd", "owner@delta.in")
    member_id, _ = await _add_member(client, owner, "acct@gamma.in", "accountant")

    first = await client.post(f"{API}/auth/login", json={"email": "acct@gamma.in", "password": PW})
    assert first.json()["must_change_password"] is True
    acct = _h(first)

    wrong = await client.post(f"{API}/auth/change-password", headers=acct,
                              json={"current_password": "nope", "new_password": "Mine!Only2026"})
    assert wrong.status_code == 422
    same = await client.post(f"{API}/auth/change-password", headers=acct,
                             json={"current_password": PW, "new_password": PW})
    assert same.status_code == 422
    changed = await client.post(f"{API}/auth/change-password", headers=acct,
                                json={"current_password": PW, "new_password": "Mine!Only2026"})
    assert changed.status_code == 200, changed.text
    assert changed.json()["must_change_password"] is False
    again = await client.post(f"{API}/auth/login", json={"email": "acct@gamma.in", "password": "Mine!Only2026"})
    assert again.json()["must_change_password"] is False

    # The owner resets it: the chosen password stops working, the new one must be replaced.
    reset = await client.post(f"{API}/organisation/team/{member_id}/reset-password", headers=owner)
    assert reset.status_code == 200, reset.text
    temp = reset.json()["temporary_password"]
    assert (await client.post(f"{API}/auth/login",
                              json={"email": "acct@gamma.in", "password": "Mine!Only2026"})).status_code == 401
    after = await client.post(f"{API}/auth/login", json={"email": "acct@gamma.in", "password": temp})
    assert after.json()["must_change_password"] is True

    # Not a non-admin, not yourself, not someone from another organisation.
    acct = _h(after)
    owner_id = (await client.get(f"{API}/auth/me", headers=owner)).json()["id"]
    assert (await client.post(f"{API}/organisation/team/{owner_id}/reset-password", headers=acct)).status_code == 403
    assert (await client.post(f"{API}/organisation/team/{owner_id}/reset-password", headers=owner)).status_code == 422
    assert (await client.post(f"{API}/organisation/team/{member_id}/reset-password",
                              headers=other_owner)).status_code == 422


async def test_a_business_team_works_getting_started_and_details_reach_the_books(app_client):
    client = app_client
    owner, tok = await _signup(client, "business", "Epsilon Fresh Pvt Ltd", "owner@epsilon.in",
                               services=["books", "gst"], source_system="none")
    _, acct = await _add_member(client, owner, "acct@epsilon.in", "accountant")
    _, entry = await _add_member(client, owner, "entry@epsilon.in", "data_entry")

    self_row = (await client.get(f"{API}/organisation/getting-started", headers=acct)).json()
    assert self_row["source_system"] == "none"
    cid = self_row["id"]

    # Starting fresh: customers, products and a first invoice, no import or tie-out.
    resp = await client.get(f"{API}/practice/clients/{cid}/checklist", headers=acct)
    assert resp.status_code == 200, resp.text
    keys = {i["key"]: i for i in resp.json()["items"]}
    assert {"details", "bank_account", "parties", "products", "opening_balances", "first_invoice"} <= keys.keys()
    assert not {"import_done", "tie_out", "ledgers_sample"} & keys.keys()
    assert keys["details"]["status"] == "todo" and keys["details"]["detail"] == "Missing: PAN, GSTIN"
    assert keys["parties"]["status"] == "todo"

    # Data entry can read it, but answering is for the accountant and the owner.
    assert (await client.get(f"{API}/practice/clients/{cid}/checklist", headers=entry)).status_code == 200
    assert (await client.put(f"{API}/practice/clients/{cid}/checklist/opening_balances", headers=entry,
                             json={"status": "na"})).status_code == 403
    assert (await client.put(f"{API}/practice/clients/{cid}/checklist/opening_balances", headers=acct,
                             json={"status": "na"})).status_code == 200

    # PAN and GSTIN: checked, owner only, and copied onto the books company.
    assert (await client.patch(f"{API}/practice/clients/{cid}", headers=acct,
                               json={"gstin": "29AABCE1234F1Z5"})).status_code == 403
    bad = await client.patch(f"{API}/practice/clients/{cid}", headers=owner, json={"gstin": "29AABCE1234"})
    assert bad.status_code == 422
    mismatch = await client.patch(f"{API}/practice/clients/{cid}", headers=owner,
                                  json={"gstin": "29AABCE1234F1Z5", "pan": "ZZZZZ9999Z"})
    assert mismatch.status_code == 422
    ok = await client.patch(f"{API}/practice/clients/{cid}", headers=owner, json={"gstin": "29aabce1234f1z5"})
    assert ok.status_code == 200, ok.text
    assert ok.json()["gstin"] == "29AABCE1234F1Z5" and ok.json()["pan"] == "AABCE1234F"
    company = (await client.get(f"{API}/companies/{tok['company_id']}", headers=owner)).json()
    assert company["tax_id"] == "29AABCE1234F1Z5" and company["pan"] == "AABCE1234F"
    items = {i["key"]: i for i in (await client.get(f"{API}/practice/clients/{cid}/checklist",
                                                     headers=acct)).json()["items"]}
    assert items["details"]["status"] == "done" and items["gstin_set"]["status"] == "done"

    # Switching to "moving from Tally" swaps the steps; the accountant may do that.
    moved = await client.patch(f"{API}/practice/clients/{cid}", headers=acct, json={"source_system": "tally"})
    assert moved.status_code == 200, moved.text
    keys = {i["key"] for i in (await client.get(f"{API}/practice/clients/{cid}/checklist",
                                                headers=acct)).json()["items"]}
    assert {"import_done", "tie_out"} <= keys and not {"parties", "first_invoice"} & keys

    # Another business's team sees none of it.
    other, _ = await _signup(client, "business", "Zeta Traders Pvt Ltd", "owner@zeta.in")
    assert (await client.get(f"{API}/practice/clients/{cid}", headers=other)).status_code == 404


async def test_signup_checks_tax_ids_and_reads_the_pan_off_the_gstin(app_client):
    client = app_client
    bad = await client.post(f"{API}/auth/signup", json={
        "org_type": "business", "org_name": "Eta Pvt Ltd", "first_name": "Eta", "email": "o@eta.in",
        "password": PW, "gstin": "27ABC"})
    assert bad.status_code == 422
    owner, _ = await _signup(client, "business", "Theta Pvt Ltd", "o@theta.in", gstin="27AABCT1234K1Z5")
    row = (await client.get(f"{API}/organisation/getting-started", headers=owner)).json()
    assert row["pan"] == "AABCT1234K" and row["gstin"] == "27AABCT1234K1Z5"
    # The owner chose their own password at sign-up: no forced change.
    first = await client.post(f"{API}/auth/login", json={"email": "o@theta.in", "password": PW})
    assert first.json()["must_change_password"] is False
