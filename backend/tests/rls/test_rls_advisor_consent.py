"""A practice asks a business owner for access by email; the owner consents through a link.

docs/CA_CS_ADVISOR_CONSENT_PLAN.md Phase 1, under real RLS and the real role matrix. What has
to hold:

* the link alone grants nothing: details and the decision need the recipient's own session;
* the owner can remove services and banking, never add them, and must tick both declarations;
* the decision writes an immutable consent record that both parties can read and nobody can
  rewrite (only the closing fields change, when access ends);
* a practice never learns whether an address belongs to an OptiERP account, and cannot see,
  resend or withdraw another practice's requests;
* someone with no account can create their business from the link, even with sign-up closed;
* the daily job reminds once and expires unanswered requests.

Outgoing email is captured (``app.services.email.send_email``), so the tests read the link
exactly as the owner would.
"""
# ruff: noqa: F811 -- pytest fixtures are imported by name

import re
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from sqlalchemy import text

from tests.rls.test_rls_organisations import API, PW, _add_member, _h, _signup, app_client  # noqa: F401

pytestmark = pytest.mark.asyncio

LINK = re.compile(r"/consent#t=([A-Za-z0-9_\-]+)")


def capture_mail(monkeypatch, *, skip_verification: bool) -> list[dict]:
    sent: list[dict] = []

    async def fake_send(to, subject, body, *, html=False, attachments=None, text_body=None):
        if skip_verification and subject.startswith("Confirm your email address"):
            return None  # sign-up's confirmation email (Phase 4): not what these suites read
        sent.append({"to": list(to), "subject": subject, "body": body, "text": text_body or body,
                     "attachments": attachments or []})
        return None

    monkeypatch.setattr("app.services.email.send_email", fake_send)
    monkeypatch.setattr("app.services.account_links.send_email", fake_send)
    return sent


@pytest_asyncio.fixture()
async def outbox(monkeypatch):
    return capture_mail(monkeypatch, skip_verification=True)


def _link(outbox, to: str) -> str:
    mails = [m for m in outbox if to in m["to"] and "/consent#t=" in m["text"]]
    assert mails, f"no consent link was emailed to {to}"
    return LINK.search(mails[-1]["text"]).group(1)


async def _request(client, partner, email, services, **extra):
    resp = await client.post(f"{API}/practice/access-requests", headers=partner,
                             json={"email": email, "services": services, **extra})
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _app_session(company_id=None):
    from app.core.database import async_session_factory, set_company_context

    db = async_session_factory()
    await set_company_context(db, company_id)
    return db


async def test_the_owner_consents_through_the_emailed_link(app_client, outbox):
    client = app_client
    owner, biz = await _signup(client, "business", "B Retail Pvt Ltd", "owner@bretail.in",
                               services=["books", "gst", "secretarial"])
    partner, firm = await _signup(client, "ca", "Mehta and Co", "partner@mehta.in")

    req = await _request(client, partner, "Owner@BRetail.in", ["books", "gst", "secretarial"],
                         business_name="B Retail", include_banking=True, message="As discussed on the call.")
    assert req["recipient"] == "o•••@bretail.in" and req["status"] == "pending"
    assert req["services"] == ["books", "gst", "secretarial"] and req["letter_sent"] is True
    letter = next(m for m in outbox if m["to"] == ["owner@bretail.in"])
    assert letter["subject"].startswith("Action required: authorise M/s Mehta and Co, Chartered Accountants")
    assert "As discussed on the call." in letter["text"] and "never asks for your password" in letter["text"]
    token = _link(outbox, "owner@bretail.in")

    # Before sign-in: only what the link is about.
    preview = await client.post(f"{API}/consent/resolve", json={"token": token})
    assert preview.status_code == 200, preview.text
    assert preview.json() == {"state": "open", "firm_name": "Mehta and Co", "firm_kind": "Chartered Accountants",
                              "recipient": "o•••@bretail.in", "flow": "practice_request", "business_name": None}
    assert (await client.post(f"{API}/consent/details", json={"token": token})).status_code == 401
    assert (await client.post(f"{API}/consent/resolve", json={"token": token[:-3] + "xyz"})).status_code == 404

    # The link is useless to anyone but the recipient, however it reached them.
    wrong = await client.post(f"{API}/consent/details", headers=partner, json={"token": token})
    assert wrong.status_code == 403 and wrong.json()["code"] == "ERR_CONSENT_WRONG_ACCOUNT"

    details = (await client.post(f"{API}/consent/details", headers=owner, json={"token": token})).json()
    assert [b["company_id"] for b in details["businesses"]] == [biz["company_id"]]
    assert [s["key"] for s in details["services"]] == ["books", "gst", "secretarial"]
    assert details["terms_version"] == "1.0" and "Digital Personal Data Protection Act" in details["terms_text"]

    decide = f"{API}/consent/decide"
    base = {"token": token, "decision": "authorise", "company_id": biz["company_id"],
            "declared_authority": True, "agreed_terms": True}
    widened = await client.post(decide, headers=owner, json={**base, "services": ["books", "tds"]})
    assert widened.status_code == 422 and widened.json()["field"] == "services"
    unticked = await client.post(decide, headers=owner, json={**base, "services": ["books"], "agreed_terms": False})
    assert unticked.status_code == 422 and unticked.json()["field"] == "declarations"
    other_firm, other_tok = await _signup(client, "ca", "Other And Co", "partner@other.in")
    not_mine = await client.post(decide, headers=owner,
                                 json={**base, "services": ["books"], "company_id": other_tok["company_id"]})
    assert not_mine.status_code == 403

    # Authorise, removing secretarial work and bank statements.
    done = await client.post(decide, headers=owner, json={**base, "services": ["gst", "books"],
                                                          "include_banking": False})
    assert done.status_code == 200, done.text
    result = done.json()
    assert result["state"] == "authorised" and result["reference"].startswith("ADV-")
    assert result["client_name"] == "B Retail Pvt Ltd"

    advisors = (await client.get(f"{API}/organisation/advisors", headers=owner)).json()
    assert len(advisors) == 1
    assert advisors[0]["services"] == ["books", "gst"] and advisors[0]["services_recorded"] is True
    assert advisors[0]["consent_reference"] == result["reference"] and advisors[0]["scope"] == "accounting"
    assert not any("Bank statements and payment details are included" in s for s in advisors[0]["summary"])

    # Live at once: the practice has the client and works in its books.
    listing = (await client.get(f"{API}/practice/clients", headers=partner)).json()
    connected = next(c for c in listing if c["relationship"] == "connected")
    assert connected["books_company_id"] == biz["company_id"]
    inside = _h(await client.post(f"{API}/auth/switch-company", headers=partner,
                                  json={"company_id": biz["company_id"]}))
    assert (await client.get(f"{API}/journal-entries", headers=inside)).status_code == 200

    # Both sides are told; the request shows as answered; the link is spent.
    live = [m for m in outbox if m["subject"].startswith("Access is live")]
    assert sorted(m["to"][0] for m in live) == ["owner@bretail.in", "partner@mehta.in"]
    sent = (await client.get(f"{API}/practice/access-requests", headers=partner)).json()
    assert sent[0]["status"] == "redeemed"
    again = await client.post(f"{API}/consent/resolve", json={"token": token})
    assert again.json()["state"] == "authorised"
    replay = await client.post(decide, headers=owner, json={**base, "services": ["books"]})
    assert replay.status_code == 422 and replay.json()["code"] == "ERR_CONSENT_CLOSED"

    # The consent record: both parties read it, nobody rewrites it.
    from sqlalchemy.exc import DBAPIError

    from app.models.practice import AdvisorConsent

    db = await _app_session(biz["company_id"])
    try:
        consent = (await db.execute(text("SELECT * FROM advisor_consents"))).mappings().one()
        assert consent["services"] == ["books", "gst"] and consent["include_banking"] is False
        assert consent["financial_access"] == "ledger_write" and consent["method"] == "email_link"
        assert consent["consented_by_email"] == "owner@bretail.in" and consent["terms_version"] == "1.0"
        assert "GST returns" in consent["rendered_text"] and "Secretarial" not in consent["rendered_text"]
        with pytest.raises(DBAPIError, match="immutable"):
            await db.execute(text("UPDATE advisor_consents SET services = '[\"books\"]'::jsonb"))
        await db.rollback()
    finally:
        await db.close()
    db = await _app_session(firm["company_id"])
    try:
        assert len((await db.execute(text("SELECT id FROM advisor_consents"))).all()) == 1
    finally:
        await db.close()
    db = await _app_session(other_tok["company_id"])
    try:
        assert (await db.execute(text("SELECT id FROM advisor_consents"))).all() == []
    finally:
        await db.close()

    # Certificates: both sides may download (501 only where the PDF engine is missing).
    cert = await client.get(f"{API}/organisation/advisors/{advisors[0]['engagement_id']}/consent.pdf", headers=owner)
    assert cert.status_code in (200, 501), cert.text
    cert = await client.get(f"{API}/practice/clients/{connected['id']}/consent.pdf", headers=partner)
    assert cert.status_code in (200, 501), cert.text
    assert (await client.get(f"{API}/organisation/advisors/{advisors[0]['engagement_id']}/consent.pdf",
                             headers=other_firm)).status_code in (403, 404)

    # Ending access stamps the record, which is the one change it allows.
    ended = await client.post(f"{API}/organisation/advisors/{advisors[0]['engagement_id']}/end", headers=owner,
                              json={"reason": "Changed accountants"})
    assert ended.status_code == 200, ended.text
    db = await _app_session(biz["company_id"])
    try:
        row = await db.get(AdvisorConsent, consent["id"])
        assert row.withdrawn_at is not None and row.withdrawn_reason == "Changed accountants"
    finally:
        await db.close()
    assert (await client.post(f"{API}/auth/switch-company", headers=partner,
                              json={"company_id": biz["company_id"]})).status_code == 403
    # And the session already inside the client's books stops at once, not when its token
    # expires: the roles are re-read on every request (found in a demo, 2026-12-04).
    stale = await client.get(f"{API}/journal-entries", headers=inside)
    assert stale.status_code == 401 and stale.json()["code"] == "ERR_COMPANY_ACCESS_ENDED"


async def test_declining_privacy_and_who_may_act(app_client, outbox):
    client = app_client
    owner, biz = await _signup(client, "business", "C Stores LLP", "owner@cstores.in", constitution="llp")
    partner, _ = await _signup(client, "cs", "Iyer Associates", "partner@iyer.in")
    rival, _ = await _signup(client, "ca", "Rival And Co", "partner@rival.in")

    # Same answer whether or not the address has an account.
    unknown = await _request(client, partner, "nobody@nowhere.in", ["secretarial"])
    known = await _request(client, partner, "owner@cstores.in", ["secretarial"])
    assert set(unknown) == set(known) and unknown["status"] == known["status"] == "pending"
    assert unknown["letter_sent"] is True and known["letter_sent"] is True

    # Only a practice partner may ask; nobody else sees, resends or withdraws its requests.
    _, staff = await _add_member(client, partner, "article@iyer.in", "staff")
    assert (await client.post(f"{API}/practice/access-requests", headers=staff,
                              json={"email": "x@y.in", "services": ["secretarial"]})).status_code == 403
    assert (await client.post(f"{API}/practice/access-requests", headers=owner,
                              json={"email": "x@y.in", "services": ["books"]})).status_code == 403
    assert (await client.get(f"{API}/practice/access-requests", headers=rival)).json() == []
    for action in ("resend", "withdraw"):
        resp = await client.post(f"{API}/practice/access-requests/{known['id']}/{action}", headers=rival)
        assert resp.status_code == 404, resp.text

    # The business sees what is waiting for it; a non-owner does not.
    pending = (await client.get(f"{API}/organisation/advisors/pending", headers=owner)).json()
    assert [p["firm_name"] for p in pending] == ["Iyer Associates"]
    assert pending[0]["firm_kind"] == "Company Secretaries" and pending[0]["services"] == ["Secretarial compliance"]
    # The accountant may open Advisors (plan D3) but sees only requests sent to their own address.
    _, accountant = await _add_member(client, owner, "acct@cstores.in", "accountant")
    assert (await client.get(f"{API}/organisation/advisors/pending", headers=accountant)).json() == []
    _, clerk = await _add_member(client, owner, "clerk@cstores.in", "data_entry")
    assert (await client.get(f"{API}/organisation/advisors/pending", headers=clerk)).status_code == 403

    # The owner declines with a reason; the practice is told and sees it.
    token = _link(outbox, "owner@cstores.in")
    declined = await client.post(f"{API}/consent/decide", headers=owner,
                                 json={"token": token, "decision": "decline", "reason": "We have a CS already"})
    assert declined.status_code == 200 and declined.json()["state"] == "refused"
    mine = {r["id"]: r for r in (await client.get(f"{API}/practice/access-requests", headers=partner)).json()}
    assert mine[known["id"]]["status"] == "refused" and mine[known["id"]]["decided_reason"] == "We have a CS already"
    note = next(m for m in outbox if m["to"] == ["partner@iyer.in"] and "declined" in m["subject"])
    assert "We have a CS already" in note["text"]
    assert (await client.post(f"{API}/practice/access-requests/{known['id']}/resend",
                              headers=partner)).status_code == 422
    assert (await client.get(f"{API}/organisation/advisors", headers=owner)).json() == []
    assert (await client.get(f"{API}/organisation/advisors/pending", headers=owner)).json() == []


async def test_sign_up_from_the_link_resend_withdraw_and_the_daily_job(app_client, outbox, monkeypatch):
    client = app_client
    partner, firm = await _signup(client, "ca_cs", "Shah Partners", "partner@shah.in")
    req = await _request(client, partner, "founder@newshop.in", ["books", "itr"])
    token = _link(outbox, "founder@newshop.in")

    # With sign-up closed, the link still lets the owner it was sent to create a business,
    # and nobody else; and only a business.
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "signup_enabled", False)
    body = {"org_type": "business", "org_name": "New Shop Pvt Ltd", "first_name": "Founder",
            "email": "founder@newshop.in", "password": PW, "consent_token": token}
    assert (await client.post(f"{API}/auth/signup", json={**body, "consent_token": None})).status_code == 403
    assert (await client.post(f"{API}/auth/signup", json={**body, "email": "someone@else.in"})).status_code == 403
    assert (await client.post(f"{API}/auth/signup", json={**body, "org_type": "ca"})).status_code == 422
    created = await client.post(f"{API}/auth/signup", json=body)
    assert created.status_code == 201, created.text
    founder = _h(created)
    monkeypatch.setattr(get_settings(), "signup_enabled", True)

    from app.core.database import async_session_factory

    async with async_session_factory() as db:
        user = (await db.execute(text("SELECT email_verified_at FROM users WHERE email = 'founder@newshop.in'"))).one()
        assert user.email_verified_at is not None

    # Resend: not twice within a couple of minutes; then a new link replaces the old one.
    assert (await client.post(f"{API}/practice/access-requests/{req['id']}/resend", headers=partner)).status_code == 422
    async with async_session_factory() as db:
        await db.execute(text("UPDATE email_action_tokens SET creation = now() - interval '10 minutes'"))
        await db.commit()
    resent = await client.post(f"{API}/practice/access-requests/{req['id']}/resend", headers=partner)
    assert resent.status_code == 200, resent.text
    assert (await client.post(f"{API}/consent/resolve", json={"token": token})).json()["state"] == "replaced"
    fresh = _link(outbox, "founder@newshop.in")
    assert fresh != token
    details = await client.post(f"{API}/consent/details", headers=founder, json={"token": fresh})
    assert details.status_code == 200 and details.json()["businesses"][0]["name"] == "New Shop Pvt Ltd"

    # Withdrawn by the practice: the link says so.
    assert (await client.post(f"{API}/practice/access-requests/{req['id']}/withdraw",
                              headers=partner)).status_code == 200
    assert (await client.post(f"{API}/consent/resolve", json={"token": fresh})).json()["state"] == "withdrawn"

    # The daily job: one reminder after three days, expiry after fourteen.
    from app.jobs.advisor_requests import run_daily

    later = await _request(client, partner, "late@reply.in", ["gst"])
    async with async_session_factory() as db:
        await db.execute(text("UPDATE engagement_invitations SET creation = now() - interval '4 days' "
                              "WHERE id = :id"), {"id": later["id"]})
        await db.commit()
    assert (await run_daily()) == {"expired": 0, "reminded": 1}
    assert any(m["subject"].startswith("Reminder:") and m["to"] == ["late@reply.in"] for m in outbox)
    assert (await run_daily()) == {"expired": 0, "reminded": 0}
    async with async_session_factory() as db:
        await db.execute(text("UPDATE engagement_invitations SET expires_at = :at WHERE id = :id"),
                         {"id": later["id"], "at": datetime.now(UTC) - timedelta(minutes=1)})
        await db.commit()
    assert (await run_daily()) == {"expired": 1, "reminded": 0}
    assert any(m["subject"].endswith("expired") and m["to"] == ["partner@shah.in"] for m in outbox)
    status = {r["id"]: r["status"] for r in (await client.get(f"{API}/practice/access-requests",
                                                              headers=partner)).json()}
    assert status[later["id"]] == "expired" and status[req["id"]] == "withdrawn"
