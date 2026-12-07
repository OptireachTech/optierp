"""Services that mean something (docs/CA_CS_ADVISOR_CONSENT_PLAN.md Phase 3), under real RLS.

What has to hold:

* each service reaches its own work and nothing else: GST returns, TDS returns and income tax
  read the books and open their own screens, but cannot post; only Bookkeeping posts, and
  Bookkeeping alone opens no return screen;
* the business's own team keeps every return screen it had (the permission moved, the access
  did not);
* the owner narrows access and it applies at once; adding a service needs consent and the
  practice's acceptance, and replaces the consent record; an end date ends access the day
  after, with one notice 30 days before;
* the practice can resign; the business is told, and is told when the practice adds people.
"""
# ruff: noqa: F811 -- pytest fixtures are imported by name

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text

from tests.rls.test_rls_advisor_consent import _app_session, _link, _request, outbox  # noqa: F401
from tests.rls.test_rls_organisations import API, _add_member, _h, _signup, app_client  # noqa: F401

pytestmark = pytest.mark.asyncio

PERIOD = {"from_date": "2026-04-01", "to_date": "2026-06-30"}


async def _connect(client, outbox, owner, owner_email, partner, services, *, banking=False):
    """A practice asks; the owner consents to exactly ``services``."""
    req = await _request(client, partner, owner_email, services, include_banking=banking)
    details = (await client.post(f"{API}/consent/details", headers=owner,
                                 json={"token": _link(outbox, owner_email)})).json()
    company_id = details["businesses"][0]["company_id"]
    done = await client.post(f"{API}/consent/decide", headers=owner, json={
        "token": _link(outbox, owner_email), "decision": "authorise", "company_id": company_id,
        "services": services, "include_banking": banking, "declared_authority": True, "agreed_terms": True})
    assert done.status_code == 200, done.text
    return req, done.json()


async def _inside(client, partner, company_id):
    resp = await client.post(f"{API}/auth/switch-company", headers=partner, json={"company_id": company_id})
    assert resp.status_code == 200, resp.text
    return _h(resp)


async def _reach(client, headers) -> dict[str, int]:
    """What a session can open: each return screen, income tax, posting, reading the books."""
    return {
        "gst": (await client.get(f"{API}/gst-returns/gstr-3b", headers=headers, params=PERIOD)).status_code,
        "gst_settings": (await client.get(f"{API}/gst-settings", headers=headers)).status_code,
        "tds": (await client.get(f"{API}/tds-returns/26q", headers=headers, params=PERIOD)).status_code,
        "itr": (await client.get(f"{API}/tax/computations", headers=headers)).status_code,
        # 404 means the permission check passed and the (made-up) entry was not found.
        "post": (await client.post(f"{API}/journal-entries/{uuid.uuid4()}/submit", headers=headers)).status_code,
        "read": (await client.get(f"{API}/journal-entries", headers=headers)).status_code,
    }


async def test_each_service_reaches_its_own_work_only(app_client, outbox):
    client = app_client
    owner, biz = await _signup(client, "business", "E Mart Pvt Ltd", "owner@emart.in",
                               gstin="27AABCE1234K1Z5", services=["books", "gst", "tds"])
    firms = {}
    for key, services in (("gst", ["gst"]), ("tds", ["tds"]), ("itr", ["itr"]), ("books", ["books"])):
        partner, _ = await _signup(client, "ca", f"{key.upper()} Associates", f"partner@{key}.in")
        await _connect(client, outbox, owner, "owner@emart.in", partner, services)
        firms[key] = await _inside(client, partner, biz["company_id"])

    reach = {k: await _reach(client, h) for k, h in firms.items()}
    assert reach["gst"] == {"gst": 200, "gst_settings": 200, "tds": 403, "itr": 403, "post": 403, "read": 200}
    assert reach["tds"] == {"gst": 403, "gst_settings": 403, "tds": 200, "itr": 403, "post": 403, "read": 200}
    assert reach["itr"] == {"gst": 403, "gst_settings": 403, "tds": 403, "itr": 200, "post": 403, "read": 200}
    assert reach["books"] == {"gst": 403, "gst_settings": 403, "tds": 403, "itr": 403, "post": 404, "read": 200}

    # What each engagement projected, and what the owner was told it would be.
    db = await _app_session(biz["company_id"])
    try:
        rows = (await db.execute(text(
            "SELECT firm_name, financial_access, projected_roles FROM engagements ORDER BY firm_name"))).all()
    finally:
        await db.close()
    projected = {r.firm_name: (r.financial_access, set(r.projected_roles)) for r in rows}
    assert projected["GST Associates"] == ("ledger_read", {"Delegated CS Facts", "Delegated CS Reports",
                                                           "Delegated CS Ledger", "Delegated GST Returns"})
    assert projected["BOOKS Associates"][0] == "ledger_write"
    assert "Delegated GST Returns" not in projected["BOOKS Associates"][1]
    advisors = {a["firm_name"]: a for a in (await client.get(f"{API}/organisation/advisors", headers=owner)).json()}
    assert advisors["GST Associates"]["services"] == ["gst"]
    assert any("change nothing" in line for line in advisors["GST Associates"]["summary"])

    # The business's own accountant keeps every return screen it had.
    _, accountant = await _add_member(client, owner, "acct@emart.in", "accountant")
    mine = await _reach(client, accountant)
    assert mine["gst"] == mine["tds"] == mine["itr"] == mine["read"] == 200 and mine["post"] == 404
    _, clerk = await _add_member(client, owner, "clerk@emart.in", "data_entry")
    assert (await _reach(client, clerk))["gst"] == 200


async def test_owner_narrows_adds_and_sets_an_end_date(app_client, outbox):
    client = app_client
    owner, biz = await _signup(client, "business", "F Traders Pvt Ltd", "owner@ftraders.in",
                               services=["books", "gst"])
    partner, firm = await _signup(client, "ca", "Rao and Co", "partner@rao.in")
    await _connect(client, outbox, owner, "owner@ftraders.in", partner, ["books", "gst"], banking=True)
    advisor = (await client.get(f"{API}/organisation/advisors", headers=owner)).json()[0]
    first_consent = advisor["consent_reference"]
    eid = advisor["engagement_id"]
    inside = await _inside(client, partner, biz["company_id"])
    assert (await _reach(client, inside))["post"] == 404

    # Narrow: GST only, no bank statements. At once, and the practice is told.
    change = f"{API}/organisation/advisors/{eid}"
    widen = await client.patch(change, headers=owner, json={"services": ["books", "gst", "tds"]})
    assert widen.status_code == 422 and widen.json()["field"] == "services"
    narrowed = await client.patch(change, headers=owner, json={"services": ["gst"], "include_banking": False})
    assert narrowed.status_code == 200, narrowed.text
    assert narrowed.json()[0]["services"] == ["gst"] and narrowed.json()[0]["include_banking"] is False
    inside = await _inside(client, partner, biz["company_id"])
    reach = await _reach(client, inside)
    assert reach["post"] == 403 and reach["gst"] == 200
    assert any(m["subject"].startswith("F Traders Pvt Ltd changed your access") and m["to"] == ["partner@rao.in"]
               for m in outbox)
    clients = (await client.get(f"{API}/practice/clients", headers=partner)).json()
    assert [c["services"] for c in clients if c["relationship"] == "connected"] == [["gst"]]
    _, accountant = await _add_member(client, owner, "acct@ftraders.in", "accountant")
    assert (await client.patch(change, headers=accountant, json={"services": ["gst"]})).status_code == 403

    # Add TDS: an owner consents, the practice accepts, and the grant takes the new terms.
    added = await client.post(f"{API}/organisation/advisors/appointments", headers=owner,
                              json={"services": ["gst", "tds"], "amends_engagement_id": eid})
    assert added.status_code == 201, added.text
    assert added.json()["amends"] is True and added.json()["firm_name"] == "Rao and Co"
    letter = next(m for m in reversed(outbox) if m["to"] == ["owner@ftraders.in"] and "/consent#t=" in m["text"])
    assert letter["subject"].startswith("Action required: confirm new services for M/s Rao and Co")
    assert (await client.post(f"{API}/consent/decide", headers=owner, json={
        "token": _link(outbox, "owner@ftraders.in"), "decision": "authorise", "services": ["gst", "tds"],
        "declared_authority": True, "agreed_terms": True})).json()["state"] == "awaiting_firm"
    inbox = (await client.get(f"{API}/practice/requests", headers=partner)).json()
    assert inbox[0]["amends"] is True and inbox[0]["services"] == ["gst", "tds"]
    accepted = await client.post(f"{API}/practice/requests/{inbox[0]['id']}/accept", headers=partner)
    assert accepted.status_code == 200 and accepted.json()["engagement_id"] == eid
    advisor = (await client.get(f"{API}/organisation/advisors", headers=owner)).json()[0]
    assert advisor["services"] == ["gst", "tds"] and advisor["consent_reference"] != first_consent
    inside = await _inside(client, partner, biz["company_id"])
    assert (await _reach(client, inside))["tds"] == 200
    db = await _app_session(biz["company_id"])
    try:
        consents = (await db.execute(text(
            "SELECT reference, superseded_by IS NOT NULL AS superseded, engagement_id FROM advisor_consents "
            "ORDER BY consented_at"))).all()
    finally:
        await db.close()
    assert [c.superseded for c in consents] == [True, False]
    assert {str(c.engagement_id) for c in consents} == {eid}

    # An end date: one notice inside 30 days, then access ends the day after the date.
    from app.services.practice.engagement_changes import run_terms

    soon = (datetime.now(UTC).date() + timedelta(days=10)).isoformat()
    assert (await client.patch(change, headers=owner, json={"services": ["gst"], "ends_on": "2020-01-01"})
            ).status_code == 422
    dated = await client.patch(change, headers=owner, json={"services": ["gst", "tds"], "ends_on": soon})
    assert dated.status_code == 200 and dated.json()[0]["ends_on"] == soon
    assert await run_terms() == {"ended": 0, "notified": 1}
    assert await run_terms() == {"ended": 0, "notified": 0}
    assert any(m["subject"].startswith("Rao and Co's access to F Traders Pvt Ltd ends on") for m in outbox)
    db = await _app_session(biz["company_id"])
    try:
        await db.execute(text("UPDATE engagements SET ends_on = current_date - 1 WHERE id = :id"), {"id": eid})
        await db.commit()
    finally:
        await db.close()
    assert await run_terms() == {"ended": 1, "notified": 0}
    assert (await client.post(f"{API}/auth/switch-company", headers=partner,
                              json={"company_id": biz["company_id"]})).status_code == 403
    assert sorted(m["to"][0] for m in outbox if m["subject"].startswith("Access ended: Rao and Co")) == \
        ["owner@ftraders.in", "partner@rao.in"]
    assert firm["company_id"]


async def test_practice_resigns_and_the_business_hears_about_new_people(app_client, outbox):
    client = app_client
    owner, biz = await _signup(client, "business", "G Exports Pvt Ltd", "owner@gexports.in")
    partner, _ = await _signup(client, "ca", "Nair Associates", "partner@nair.in")
    await _connect(client, outbox, owner, "owner@gexports.in", partner, ["books"])
    connected = next(c for c in (await client.get(f"{API}/practice/clients", headers=partner)).json()
                     if c["relationship"] == "connected")

    staff_id, _ = await _add_member(client, partner, "article@nair.in", "staff")
    resp = await client.put(f"{API}/practice/clients/{connected['id']}/team", headers=partner,
                            json={"user_ids": [staff_id]})
    assert resp.status_code == 200, resp.text
    notice = next(m for m in outbox if m["subject"].startswith("Nair Associates added people"))
    assert notice["to"] == ["owner@gexports.in"] and "article" in notice["text"]

    assert (await client.post(f"{API}/practice/clients/{connected['id']}/resign", headers=partner,
                              json={"reason": "x"})).status_code == 422
    resigned = await client.post(f"{API}/practice/clients/{connected['id']}/resign", headers=partner,
                                 json={"reason": "Closing our Mumbai office"})
    assert resigned.status_code == 204, resigned.text
    assert (await client.post(f"{API}/auth/switch-company", headers=partner,
                              json={"company_id": biz["company_id"]})).status_code == 403
    assert (await client.get(f"{API}/organisation/advisors", headers=owner)).json() == []
    told = next(m for m in outbox if m["subject"] == "Nair Associates has stopped acting as your advisor")
    assert told["to"] == ["owner@gexports.in"] and "Closing our Mumbai office" in told["text"]
    rows = (await client.get(f"{API}/practice/clients", headers=partner)).json()
    assert [c["status"] for c in rows if c["id"] == connected["id"]] == ["archived"]
    db = await _app_session(biz["company_id"])
    try:
        assert (await db.execute(text("SELECT withdrawn_reason FROM advisor_consents"))).scalar_one() == \
            "The practice resigned"
    finally:
        await db.close()
