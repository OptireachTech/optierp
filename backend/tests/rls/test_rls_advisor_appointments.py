"""The business chooses its advisor (docs/CA_CS_ADVISOR_CONSENT_PLAN.md Phase 2), under real RLS.

What has to hold:

* only CA practices can be listed (ICSI bars CS listings). A listed practice appears only
  once a platform admin has verified it, and changing a number clears that. The list never
  ranks, and secretarial work is never a listing filter;
* exact lookup finds a CS by its ICSI number and any practice by its partner's email, and
  nothing else;
* an owner or the accountant sets a request up; only an owner consents, and may narrow but
  never widen; the practice sees nothing until an owner has consented, and no other practice
  ever sees it;
* the practice's accept switches on exactly the consented terms, and the consent record gets
  the engagement once and only once; a decline or an owner's refusal tells the business;
* a practice not on OptiERP signs up from the invitation (even with sign-up closed) or
  claims it with an existing account, and only with the invited address;
* the daily job reminds and expires business-started requests too.
"""
# ruff: noqa: F811 -- pytest fixtures are imported by name

import re
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text

from tests.rls.test_rls_advisor_consent import _app_session, _link, outbox  # noqa: F401
from tests.rls.test_rls_organisations import API, PW, _add_member, _h, _signup, app_client  # noqa: F401

pytestmark = pytest.mark.asyncio

INVITE_LINK = re.compile(r"/practice-invite#t=([A-Za-z0-9_\-]+)")


def _invite_link(outbox, to: str) -> str:
    mails = [m for m in outbox if to in m["to"] and "/practice-invite#t=" in m["text"]]
    assert mails, f"no practice invitation was emailed to {to}"
    return INVITE_LINK.search(mails[-1]["text"]).group(1)


async def _profile(client, headers, **fields):
    body = {"services_offered": ["books", "gst", "tds"], "accepting_clients": True, "listed": False, **fields}
    return await client.put(f"{API}/practice/profile", headers=headers, json=body)


async def _listed_ca(client, admin, name, email, frn, services=("books", "gst", "tds")):
    partner, firm = await _signup(client, "ca", name, email)
    resp = await _profile(client, partner, icai_frn=frn, city="Pune", services_offered=list(services), listed=True)
    assert resp.status_code == 200, resp.text
    resp = await client.post(f"{API}/platform/practices/{firm['company_id']}/verify", headers=admin,
                             json={"verified": True})
    assert resp.status_code == 200, resp.text
    return partner, firm


async def _appoint(client, headers, **body):
    return await client.post(f"{API}/organisation/advisors/appointments", headers=headers, json=body)


async def _consent(client, owner, token, **body):
    base = {"token": token, "decision": "authorise", "declared_authority": True, "agreed_terms": True}
    return await client.post(f"{API}/consent/decide", headers=owner, json={**base, **body})


# --- profiles, the list and the lookup ---------------------------------------------------


async def test_listing_rules_verification_and_exact_lookup(app_client, ctx):
    client = app_client
    _, _, admin = ctx
    mehta, mehta_tok = await _signup(client, "ca", "Mehta and Co", "partner@mehta.in")
    iyer, iyer_tok = await _signup(client, "cs", "Iyer Associates", "partner@iyer.in")
    shah, shah_tok = await _signup(client, "ca_cs", "Shah Partners", "partner@shah.in")
    owner, _ = await _signup(client, "business", "B Retail Pvt Ltd", "owner@bretail.in")

    defaults = (await client.get(f"{API}/practice/profile", headers=iyer)).json()
    assert defaults["kind"] == "cs" and defaults["services_offered"] == ["secretarial"]
    assert defaults["can_be_listed"] is False and defaults["listed"] is False

    saved = await _profile(client, mehta, icai_frn=" 012345w ", icai_membership_no="123456", city="Pune",
                           listed=True)
    assert saved.status_code == 200, saved.text
    assert saved.json()["icai_frn"] == "012345W" and saved.json()["verified"] is False
    cs_listed = await _profile(client, iyer, icsi_membership_no="a12345", services_offered=["secretarial"],
                               listed=True)
    assert cs_listed.status_code == 422 and cs_listed.json()["field"] == "listed"
    assert (await _profile(client, iyer, icsi_membership_no="a12345", icsi_cop_no="9876",
                           services_offered=["secretarial"])).status_code == 200
    no_numbers = await _profile(client, shah, listed=True)
    assert no_numbers.status_code == 422 and no_numbers.json()["field"] == "icai_frn"
    assert (await _profile(client, shah, icai_frn="054321N", city="Mumbai", listed=True,
                           services_offered=["books", "gst", "secretarial"])).status_code == 200
    assert (await client.get(f"{API}/practice/profile", headers=owner)).status_code == 403

    directory = f"{API}/organisation/advisors/directory"
    assert (await client.get(directory, headers=owner, params={"services": ["books"]})).json() == []
    assert (await client.get(f"{API}/platform/practices", headers=mehta)).status_code == 403
    listing = (await client.get(f"{API}/platform/practices", headers=admin)).json()
    assert {p["display_name"] for p in listing} == {"Mehta and Co", "Iyer Associates", "Shah Partners"}
    assert "partner@mehta.in" in next(p for p in listing if p["display_name"] == "Mehta and Co")["partners"]

    for tok in (mehta_tok, shah_tok):
        assert (await client.post(f"{API}/platform/practices/{tok['company_id']}/verify", headers=admin,
                                  json={"verified": True})).status_code == 200
    found = (await client.get(directory, headers=owner, params={"services": ["books"]})).json()
    assert [p["display_name"] for p in found] == ["Mehta and Co", "Shah Partners"]
    shah_entry = found[1]
    assert shah_entry["verified"] and "secretarial" not in shah_entry["services_offered"]
    assert set(shah_entry) >= {"icai_frn", "city", "services_offered"}
    assert not {"rating", "fees", "rank"} & set(shah_entry)
    # Secretarial is not a listing filter; a service nobody listed offers finds nobody.
    assert len((await client.get(directory, headers=owner, params={"services": ["secretarial"]})).json()) == 2
    assert (await client.get(directory, headers=owner, params={"services": ["itr"]})).json() == []
    assert [p["display_name"] for p in (await client.get(directory, headers=owner,
                                                         params={"city": "mum"})).json()] == ["Shah Partners"]

    # Changing a number clears the verification.
    assert (await _profile(client, mehta, icai_frn="012399W", city="Pune", listed=True)).json()["verified"] is False
    assert [p["display_name"] for p in (await client.get(directory, headers=owner)).json()] == ["Shah Partners"]

    lookup = f"{API}/organisation/advisors/lookup"
    assert (await client.post(lookup, headers=owner, json={"identifier": "a 12345"})).json()["display_name"] == \
        "Iyer Associates"
    assert (await client.post(lookup, headers=owner, json={"identifier": "Partner@Shah.in"})).json()["display_name"] \
        == "Shah Partners"
    assert (await client.post(lookup, headers=owner, json={"identifier": "999999"})).json() is None
    assert (await client.post(lookup, headers=owner, json={"identifier": "owner@bretail.in"})).json() is None

    # Who may look: the owner and the accountant, not data entry, not a practice.
    _, accountant = await _add_member(client, owner, "acct@bretail.in", "accountant")
    _, clerk = await _add_member(client, owner, "clerk@bretail.in", "data_entry")
    assert (await client.get(directory, headers=accountant)).status_code == 200
    assert (await client.get(directory, headers=clerk)).status_code == 403
    assert (await client.get(directory, headers=mehta)).status_code == 403


# --- a business appoints a practice on OptiERP -----------------------------------------------


async def test_accountant_asks_owner_consents_practice_accepts(app_client, ctx, outbox):
    client = app_client
    _, _, admin = ctx
    mehta, mehta_tok = await _listed_ca(client, admin, "Mehta and Co", "partner@mehta.in", "012345W")
    shah, shah_tok = await _listed_ca(client, admin, "Shah Partners", "partner@shah.in", "054321N",
                                      services=("books", "gst", "itr"))
    owner, biz = await _signup(client, "business", "B Retail Pvt Ltd", "owner@bretail.in",
                               services=["books", "gst", "secretarial"])
    _, owner2 = await _add_member(client, owner, "owner2@bretail.in", "owner")
    _, accountant = await _add_member(client, owner, "acct@bretail.in", "accountant")

    not_offered = await _appoint(client, accountant, services=["books", "secretarial"],
                                 practice_company_id=mehta_tok["company_id"])
    assert not_offered.status_code == 422 and not_offered.json()["field"] == "services"
    made = await _appoint(client, accountant, services=["books", "gst"], include_banking=True,
                          practice_company_id=mehta_tok["company_id"], message="From April, please.")
    assert made.status_code == 201, made.text
    req = made.json()
    assert req["flow"] == "business_request" and req["stage"] == "awaiting_consent"
    assert req["firm_name"] == "Mehta and Co" and req["requested_by"] == "acct"
    again = await _appoint(client, accountant, services=["books"], practice_company_id=mehta_tok["company_id"])
    assert again.status_code == 422

    letters = [m for m in outbox if m["subject"].startswith("Action required: confirm the appointment")]
    assert sorted(m["to"][0] for m in letters) == ["owner2@bretail.in", "owner@bretail.in"]
    assert "acct has set up the appointment" in letters[0]["text"]
    assert (await client.get(f"{API}/practice/requests", headers=mehta)).json() == [], "nothing before consent"

    token1, token2 = _link(outbox, "owner@bretail.in"), _link(outbox, "owner2@bretail.in")
    wrong = await client.post(f"{API}/consent/details", headers=accountant, json={"token": token1})
    assert wrong.status_code == 403 and wrong.json()["code"] == "ERR_CONSENT_WRONG_ACCOUNT"
    details = (await client.post(f"{API}/consent/details", headers=owner2, json={"token": token2})).json()
    assert details["flow"] == "business_request" and details["requested_by"] == "acct"
    assert [b["company_id"] for b in details["businesses"]] == [biz["company_id"]]
    assert "practice accepts" in details["period"] and details["firm_invited"] is False

    widened = await _consent(client, owner, token1, services=["books", "gst", "tds"])
    assert widened.status_code == 422
    done = await _consent(client, owner, token1, services=["books"], include_banking=False)
    assert done.status_code == 200, done.text
    assert done.json()["state"] == "awaiting_firm" and done.json()["reference"].startswith("ADV-")
    assert (await client.post(f"{API}/consent/resolve", json={"token": token2})).json()["state"] == "awaiting_firm"
    late = await _consent(client, owner2, token2, services=["books"])
    assert late.status_code == 422 and late.json()["code"] == "ERR_CONSENT_CLOSED"

    assert any(m["subject"].startswith("New client request") and m["to"] == ["partner@mehta.in"] for m in outbox)
    inbox = (await client.get(f"{API}/practice/requests", headers=mehta)).json()
    assert len(inbox) == 1 and inbox[0]["services"] == ["books"] and inbox[0]["include_banking"] is False
    assert inbox[0]["consented_by"] == "B" and inbox[0]["message"] == "From April, please."
    assert (await client.get(f"{API}/practice/requests", headers=shah)).json() == []
    assert (await client.post(f"{API}/practice/requests/{req['id']}/accept", headers=shah)).status_code == 404
    mine = (await client.get(f"{API}/organisation/advisors/appointments", headers=accountant)).json()
    assert mine[0]["stage"] == "awaiting_firm"

    accepted = await client.post(f"{API}/practice/requests/{req['id']}/accept", headers=mehta)
    assert accepted.status_code == 200, accepted.text
    advisors = (await client.get(f"{API}/organisation/advisors", headers=accountant)).json()
    assert advisors[0]["firm_name"] == "Mehta and Co" and advisors[0]["services"] == ["books"]
    assert advisors[0]["consent_reference"] == done.json()["reference"]
    assert (await client.post(f"{API}/organisation/advisors/{advisors[0]['engagement_id']}/end", headers=accountant,
                              json={"reason": "x"})).status_code == 403, "only an owner ends access"
    clients = (await client.get(f"{API}/practice/clients", headers=mehta)).json()
    assert [c["client_name"] for c in clients if c["relationship"] == "connected"] == ["B Retail Pvt Ltd"]
    assert [c["services"] for c in clients if c["relationship"] == "connected"] == [["books"]], \
        "the client row shows what the owner consented to, not the whole scope"
    inside = _h(await client.post(f"{API}/auth/switch-company", headers=mehta, json={"company_id": biz["company_id"]}))
    assert (await client.get(f"{API}/journal-entries", headers=inside)).status_code == 200
    live = sorted(m["to"][0] for m in outbox if m["subject"].startswith("Access is live"))
    assert live == ["acct@bretail.in", "owner2@bretail.in", "owner@bretail.in", "partner@mehta.in"]

    from sqlalchemy.exc import DBAPIError

    db = await _app_session(biz["company_id"])
    try:
        row = (await db.execute(text("SELECT id, engagement_id, firm_company_id FROM advisor_consents"))).one()
        assert str(row.engagement_id) == advisors[0]["engagement_id"]
        with pytest.raises(DBAPIError, match="already set"):
            await db.execute(text("UPDATE advisor_consents SET engagement_id = gen_random_uuid()"))
        await db.rollback()
    finally:
        await db.close()

    # An owner refuses the accountant's next request; the accountant is told.
    refused_req = (await _appoint(client, accountant, services=["gst"],
                                  practice_company_id=shah_tok["company_id"])).json()
    token = _link(outbox, "owner@bretail.in")
    no = await client.post(f"{API}/consent/decide", headers=owner,
                           json={"token": token, "decision": "decline", "reason": "Not now"})
    assert no.status_code == 200 and no.json()["state"] == "refused"
    assert any(m["to"] == ["acct@bretail.in"] and "not approved" in m["subject"] and "Not now" in m["text"]
               for m in outbox)
    assert (await client.get(f"{API}/practice/requests", headers=shah)).json() == []

    # The practice declines; the business is told and the consent is stamped.
    second = (await _appoint(client, owner, services=["itr"], practice_company_id=shah_tok["company_id"])).json()
    assert second["id"] != refused_req["id"]
    assert (await _consent(client, owner, _link(outbox, "owner@bretail.in"), services=["itr"])).status_code == 200
    declined = await client.post(f"{API}/practice/requests/{second['id']}/decline", headers=shah,
                                 json={"reason": "No capacity this quarter"})
    assert declined.status_code == 204, declined.text
    assert any(m["subject"].startswith("Shah Partners declined") and "No capacity" in m["text"]
               and m["to"] == ["owner@bretail.in"] for m in outbox)
    statuses = {r["id"]: r["status"] for r in (await client.get(f"{API}/organisation/advisors/appointments",
                                                                 headers=owner)).json()}
    assert statuses == {req["id"]: "redeemed", refused_req["id"]: "refused", second["id"]: "declined"}
    db = await _app_session(biz["company_id"])
    try:
        stamped = (await db.execute(text("SELECT withdrawn_reason FROM advisor_consents "
                                         "WHERE withdrawn_at IS NOT NULL"))).scalars().all()
        assert stamped == ["The practice declined the request"]
    finally:
        await db.close()


# --- a practice not on OptiERP ---------------------------------------------------------------


async def test_invited_practice_signs_up_or_claims_with_the_invited_address(app_client, ctx, outbox, monkeypatch):
    client = app_client
    owner, biz = await _signup(client, "business", "C Stores Pvt Ltd", "owner@cstores.in",
                               services=["books", "secretarial"])
    iyer, iyer_tok = await _signup(client, "cs", "Iyer Associates", "partner@iyer.in")

    made = await _appoint(client, owner, services=["secretarial"],
                          invite={"name": "Kapoor Associates", "email": "ca@kapoor.in", "kind": "cs"})
    assert made.status_code == 201, made.text
    req = made.json()
    assert req["flow"] == "email_invite" and req["firm_invited"] and req["firm_kind"] == "Company Secretaries"
    details = (await client.post(f"{API}/consent/details", headers=owner,
                                 json={"token": _link(outbox, "owner@cstores.in")})).json()
    assert details["firm_invited"] is True and details["firm_name"] == "Kapoor Associates"
    assert (await _consent(client, owner, _link(outbox, "owner@cstores.in"),
                           services=["secretarial"])).json()["state"] == "awaiting_firm"
    invite = _invite_link(outbox, "ca@kapoor.in")
    preview = (await client.post(f"{API}/practice-invites/resolve", json={"token": invite})).json()
    assert preview == {"state": "open", "business_name": "C Stores Pvt Ltd", "services": ["Secretarial compliance"],
                       "invited_email": "c•••@kapoor.in", "invited_kind": "cs"}

    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "signup_enabled", False)
    body = {"org_type": "cs", "org_name": "Kapoor Associates", "first_name": "Neha", "email": "ca@kapoor.in",
            "password": PW, "practice_invite_token": invite}
    assert (await client.post(f"{API}/auth/signup", json={**body, "org_type": "business"})).status_code == 422
    assert (await client.post(f"{API}/auth/signup", json={**body, "email": "x@kapoor.in"})).status_code == 403
    created = await client.post(f"{API}/auth/signup", json=body)
    assert created.status_code == 201, created.text
    monkeypatch.setattr(get_settings(), "signup_enabled", True)
    kapoor = _h(created)
    assert (await client.post(f"{API}/practice-invites/resolve", json={"token": invite})).json()["state"] == "claimed"
    inbox = (await client.get(f"{API}/practice/requests", headers=kapoor)).json()
    assert [r["business_name"] for r in inbox] == ["C Stores Pvt Ltd"]
    assert (await client.post(f"{API}/practice/requests/{req['id']}/accept", headers=kapoor)).status_code == 200
    advisors = (await client.get(f"{API}/organisation/advisors", headers=owner)).json()
    assert advisors[0]["firm_name"] == "Kapoor Associates" and advisors[0]["scope"] == "secretarial"

    # A practice already on OptiERP claims with its existing account, and only that account.
    second = (await _appoint(client, owner, services=["books"],
                             invite={"name": "Iyer Associates", "email": "partner@iyer.in", "kind": "ca_cs"})).json()
    await _consent(client, owner, _link(outbox, "owner@cstores.in"), services=["books"])
    invite = _invite_link(outbox, "partner@iyer.in")
    wrong = await client.post(f"{API}/practice-invites/claim", headers=kapoor, json={"token": invite})
    assert wrong.status_code == 403 and wrong.json()["code"] == "ERR_INVITE_WRONG_ACCOUNT"
    assert (await client.post(f"{API}/practice-invites/claim", headers=owner, json={"token": invite})).status_code == 403
    claimed = await client.post(f"{API}/practice-invites/claim", headers=iyer, json={"token": invite})
    assert claimed.status_code == 200, claimed.text
    assert [r["id"] for r in (await client.get(f"{API}/practice/requests", headers=iyer)).json()] == [second["id"]]
    assert iyer_tok["company_id"]

    # Withdrawn before anyone answered: the owners' link says so.
    third = (await _appoint(client, owner, services=["books"],
                            invite={"name": "Late Co", "email": "late@co.in", "kind": "ca"})).json()
    token = _link(outbox, "owner@cstores.in")
    assert (await client.post(f"{API}/organisation/advisors/appointments/{third['id']}/withdraw",
                              headers=owner)).json()["status"] == "withdrawn"
    assert (await client.post(f"{API}/consent/resolve", json={"token": token})).json()["state"] == "withdrawn"


async def test_daily_job_reminds_and_expires_business_requests(app_client, ctx, outbox):
    client = app_client
    _, _, admin = ctx
    _, firm = await _listed_ca(client, admin, "Mehta and Co", "partner@mehta.in", "012345W")
    owner, biz = await _signup(client, "business", "D Foods Pvt Ltd", "owner@dfoods.in")
    req = (await _appoint(client, owner, services=["gst"], practice_company_id=firm["company_id"])).json()

    from app.core.database import async_session_factory
    from app.jobs.advisor_requests import run_daily

    async with async_session_factory() as db:
        await db.execute(text("UPDATE engagement_invitations SET creation = now() - interval '4 days' WHERE id = :id"),
                         {"id": req["id"]})
        await db.commit()
    assert await run_daily() == {"expired": 0, "reminded": 1}
    assert any(m["subject"].startswith("Reminder: confirm the appointment") for m in outbox)

    assert (await _consent(client, owner, _link(outbox, "owner@dfoods.in"), services=["gst"])).status_code == 200
    async with async_session_factory() as db:
        await db.execute(text("UPDATE engagement_invitations SET expires_at = :at WHERE id = :id"),
                         {"id": req["id"], "at": datetime.now(UTC) + timedelta(days=10)})
        await db.commit()
    assert await run_daily() == {"expired": 0, "reminded": 1}
    assert any(m["subject"].startswith("Reminder: New client request") for m in outbox)
    async with async_session_factory() as db:
        await db.execute(text("UPDATE engagement_invitations SET expires_at = :at WHERE id = :id"),
                         {"id": req["id"], "at": datetime.now(UTC) - timedelta(minutes=1)})
        await db.commit()
    assert await run_daily() == {"expired": 1, "reminded": 0}
    assert any(m["subject"].startswith("Request to appoint Mehta and Co expired") and m["to"] == ["owner@dfoods.in"]
               for m in outbox)
    db = await _app_session(biz["company_id"])
    try:
        assert (await db.execute(text("SELECT withdrawn_reason FROM advisor_consents"))).scalar_one().startswith(
            "Expired")
    finally:
        await db.close()
