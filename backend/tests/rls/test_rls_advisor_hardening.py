"""Hardening (docs/CA_CS_ADVISOR_CONSENT_PLAN.md Phase 4), under real RLS.

What has to hold:

* an owner can consent in the app without the link, but only with the 6-digit code just
  emailed to them: five tries, ten minutes, and the code is never stored or logged in clear.
  Nobody else can open, code or decide the request, and the record says how consent was given;
* sign-up emails a confirmation link; a practice cannot email businesses until it is used;
* "Forgot password?" never says whether an address has an account. The link works once,
  for an hour, and signs the account out everywhere. An owner can send one to a member of
  their own team only;
* a member invited by email chooses their own password from the link and is signed in;
  until then nobody can sign in as them;
* "I was not expecting this" works without an account. It declines the request without
  telling the practice it was reported, no tenant can read the report, and a paused practice
  is neither found nor able to send. Three reports in 30 days pause sending by themselves.
"""
# ruff: noqa: F811 -- pytest fixtures are imported by name

import re

import pytest
import pytest_asyncio
from sqlalchemy import text

from tests.rls.test_rls_advisor_appointments import _appoint, _listed_ca
from tests.rls.test_rls_advisor_consent import _app_session, _link, _request, capture_mail
from tests.rls.test_rls_organisations import API, PW, _add_member, _h, _signup, app_client  # noqa: F401

pytestmark = pytest.mark.asyncio

CODE = re.compile(r"^\s+(\d{6})$", re.MULTILINE)


@pytest_asyncio.fixture()
async def mail(monkeypatch):
    """Every email, sign-up confirmations included."""
    return capture_mail(monkeypatch, skip_verification=False)


def _code(mail, to: str) -> str:
    mails = [m for m in mail if to in m["to"] and m["subject"].startswith("Your code to authorise")]
    assert mails, f"no code was emailed to {to}"
    return CODE.search(mails[-1]["text"]).group(1)


def _token(mail, to: str, path: str) -> str:
    mails = [m for m in mail if to in m["to"] and f"/{path}#t=" in m["text"]]
    assert mails, f"no /{path} link was emailed to {to}"
    return re.search(rf"/{path}#t=([A-Za-z0-9_\-]+)", mails[-1]["text"]).group(1)


AUTHORISE = {"decision": "authorise", "declared_authority": True, "agreed_terms": True}


# --- in-app consent with an emailed code ---------------------------------------------------


async def test_an_owner_consents_in_the_app_with_an_emailed_code(app_client, ctx, mail):
    client = app_client
    _, _, admin = ctx
    owner, biz = await _signup(client, "business", "B Retail Pvt Ltd", "owner@bretail.in", services=["books", "gst"])
    rival, _ = await _signup(client, "business", "C Stores Pvt Ltd", "owner@cstores.in")
    partner, firm = await _signup(client, "ca", "Mehta and Co", "partner@mehta.in")
    req = await _request(client, partner, "owner@bretail.in", ["books", "gst"])

    pending = (await client.get(f"{API}/organisation/advisors/pending", headers=owner)).json()
    assert [(p["id"], p["flow"]) for p in pending] == [(req["id"], "practice_request")]
    assert (await client.get(f"{API}/organisation/advisors/pending", headers=rival)).json() == []

    page = await client.get(f"{API}/consent/app/{req['id']}", headers=owner)
    assert page.status_code == 200, page.text
    assert page.json()["firm_name"] == "Mehta and Co" and page.json()["businesses"][0]["name"] == "B Retail Pvt Ltd"
    # Only the address it was sent to: another owner, and the practice itself, see nothing.
    for other in (rival, partner):
        assert (await client.get(f"{API}/consent/app/{req['id']}", headers=other)).status_code == 404
        assert (await client.post(f"{API}/consent/app/{req['id']}/code", headers=other)).status_code == 404
        assert (await client.post(f"{API}/consent/app/{req['id']}/decide", headers=other,
                                  json={**AUTHORISE, "company_id": biz["company_id"], "services": ["books"],
                                        "code": "000000"})).status_code == 404

    # Authorising needs a code, and the code must have been asked for.
    body = {**AUTHORISE, "company_id": biz["company_id"], "services": ["gst"]}
    no_code = await client.post(f"{API}/consent/app/{req['id']}/decide", headers=owner, json=body)
    assert no_code.status_code == 422 and no_code.json()["code"] == "ERR_CODE_INVALID"
    sent = await client.post(f"{API}/consent/app/{req['id']}/code", headers=owner)
    assert sent.status_code == 200, sent.text
    assert sent.json()["sent_to"] == "o•••@bretail.in"
    first = _code(mail, "owner@bretail.in")
    # A second code replaces the first.
    assert (await client.post(f"{API}/consent/app/{req['id']}/code", headers=owner)).status_code == 200
    code = _code(mail, "owner@bretail.in")
    if code != first:
        stale = await client.post(f"{API}/consent/app/{req['id']}/decide", headers=owner, json={**body, "code": first})
        assert stale.status_code == 422 and "4 tries left" in stale.json()["detail"]

    # The code is in the mailbox only: not in the subject, nor in email_logs.
    assert all(code not in m["subject"] for m in mail)
    async with await _app_session(biz["company_id"]) as db:
        subjects = (await db.execute(text("SELECT subject FROM email_logs"))).scalars().all()
    assert subjects and all(code not in s for s in subjects)

    wrong = "000000" if code != "000000" else "111111"
    bad = await client.post(f"{API}/consent/app/{req['id']}/decide", headers=owner, json={**body, "code": wrong})
    assert bad.status_code == 422 and "tries left" in bad.json()["detail"]

    done = await client.post(f"{API}/consent/app/{req['id']}/decide", headers=owner, json={**body, "code": code})
    assert done.status_code == 200, done.text
    assert done.json()["state"] == "authorised" and done.json()["client_name"] == "B Retail Pvt Ltd"
    async with await _app_session(biz["company_id"]) as db:
        method, services = (await db.execute(text("SELECT method, services FROM advisor_consents"))).one()
    assert method == "email_otp" and services == ["gst"]
    # Spent: neither the code nor the emailed link answers again.
    again = await client.post(f"{API}/consent/app/{req['id']}/decide", headers=owner, json={**body, "code": code})
    assert again.status_code == 422 and again.json()["code"] == "ERR_CONSENT_CLOSED"
    link = _link(mail, "owner@bretail.in")
    assert (await client.post(f"{API}/consent/resolve", json={"token": link})).json()["state"] == "authorised"


async def test_five_wrong_codes_end_the_code_and_decline_needs_none(app_client, ctx, mail):
    client = app_client
    _, _, admin = ctx
    owner, biz = await _signup(client, "business", "B Retail Pvt Ltd", "owner@bretail.in", services=["books", "gst"])
    accountant_id, accountant = await _add_member(client, owner, "accounts@bretail.in", "accountant")
    _, firm = await _listed_ca(client, admin, "Mehta and Co", "partner@mehta.in", "012345W")
    partner_one, _ = await _signup(client, "ca", "Shah and Co", "partner@shah.in")
    req = await _request(client, partner_one, "owner@bretail.in", ["books"])

    await client.post(f"{API}/consent/app/{req['id']}/code", headers=owner)
    code = _code(mail, "owner@bretail.in")
    body = {**AUTHORISE, "company_id": biz["company_id"], "services": ["books"]}
    wrong = "000000" if code != "000000" else "111111"
    for _ in range(4):
        assert (await client.post(f"{API}/consent/app/{req['id']}/decide", headers=owner,
                                  json={**body, "code": wrong})).status_code == 422
    last = await client.post(f"{API}/consent/app/{req['id']}/decide", headers=owner, json={**body, "code": wrong})
    assert "too many times" in last.json()["detail"]
    # The right code no longer works either; a new one does.
    assert (await client.post(f"{API}/consent/app/{req['id']}/decide", headers=owner,
                              json={**body, "code": code})).status_code == 422

    declined = await client.post(f"{API}/consent/app/{req['id']}/decide", headers=owner,
                                 json={"decision": "decline", "reason": "Not now"})
    assert declined.status_code == 200 and declined.json()["state"] == "refused"

    # A request the business started waits for the owner, who can answer it in the app too.
    made = await _appoint(client, accountant, services=["books", "gst"], practice_company_id=firm["company_id"])
    assert made.status_code == 201, made.text
    pending = (await client.get(f"{API}/organisation/advisors/pending", headers=owner)).json()
    assert [(p["flow"], p["requested_by"]) for p in pending] == [("business_request", "accounts")]
    # The accountant started it but is not an owner: no page and no code.
    assert (await client.get(f"{API}/organisation/advisors/pending", headers=accountant)).json() == []
    assert (await client.post(f"{API}/consent/app/{made.json()['id']}/code", headers=accountant)).status_code == 403
    await client.post(f"{API}/consent/app/{made.json()['id']}/code", headers=owner)
    given = await client.post(f"{API}/consent/app/{made.json()['id']}/decide", headers=owner,
                              json={**AUTHORISE, "services": ["books"], "code": _code(mail, "owner@bretail.in")})
    assert given.status_code == 200, given.text
    assert given.json()["state"] == "awaiting_firm"
    async with await _app_session(biz["company_id"]) as db:
        methods = (await db.execute(text("SELECT method FROM advisor_consents"))).scalars().all()
    assert methods == ["email_otp"]
    assert accountant_id


# --- email verification ----------------------------------------------------------------


async def test_sign_up_sends_a_confirmation_and_a_practice_must_confirm_before_sending(app_client, mail):
    client = app_client
    partner, _ = await _signup(client, "ca", "Mehta and Co", "partner@mehta.in", verified=False)
    me = (await client.get(f"{API}/auth/me", headers=partner)).json()
    assert me["email_verified_at"] is None
    token = _token(mail, "partner@mehta.in", "verify-email")

    blocked = await client.post(f"{API}/practice/access-requests", headers=partner,
                                json={"email": "owner@bretail.in", "services": ["books"]})
    assert blocked.status_code == 403 and blocked.json()["code"] == "ERR_EMAIL_NOT_VERIFIED"
    # The banner's "send again": not twice in two minutes.
    assert (await client.post(f"{API}/auth/verify-email/resend", headers=partner)).status_code == 422

    assert (await client.post(f"{API}/auth/verify-email", json={"token": "x" * 43})).status_code == 404
    ok = await client.post(f"{API}/auth/verify-email", json={"token": token})
    assert ok.status_code == 200 and ok.json()["email"] == "p•••@mehta.in"
    assert (await client.get(f"{API}/auth/me", headers=partner)).json()["email_verified_at"] is not None
    # Opening it again still says confirmed; asking again sends nothing.
    assert (await client.post(f"{API}/auth/verify-email", json={"token": token})).status_code == 200
    assert (await client.post(f"{API}/auth/verify-email/resend", headers=partner)).json() == {"sent": False}

    assert (await client.post(f"{API}/practice/access-requests", headers=partner,
                              json={"email": "owner@bretail.in", "services": ["books"]})).status_code == 201


# --- password reset ------------------------------------------------------------------------


async def test_forgot_password_resets_once_and_says_nothing_about_who_exists(app_client, mail):
    client = app_client
    owner, _ = await _signup(client, "business", "B Retail Pvt Ltd", "owner@bretail.in")
    stranger, _ = await _signup(client, "business", "C Stores Pvt Ltd", "owner@cstores.in")
    member_id, member = await _add_member(client, owner, "accounts@bretail.in", "accountant")

    unknown = await client.post(f"{API}/auth/forgot-password", json={"email": "nobody@nowhere.in"})
    known = await client.post(f"{API}/auth/forgot-password", json={"email": "Owner@BRetail.in"})
    assert unknown.status_code == known.status_code == 200 and unknown.json() == known.json()
    assert not [m for m in mail if "nobody@nowhere.in" in m["to"]]
    token = _token(mail, "owner@bretail.in", "reset-password")
    # A second request within two minutes sends nothing new.
    await client.post(f"{API}/auth/forgot-password", json={"email": "owner@bretail.in"})
    assert len([m for m in mail if m["to"] == ["owner@bretail.in"] and "/reset-password#t=" in m["text"]]) == 1

    assert (await client.post(f"{API}/auth/reset-password/resolve", json={"token": token})).json()["email"] == \
        "o•••@bretail.in"
    done = await client.post(f"{API}/auth/reset-password", json={"token": token, "new_password": "N3w!Password99"})
    assert done.status_code == 200 and done.json()["email"] == "owner@bretail.in"
    assert (await client.post(f"{API}/auth/login", json={"email": "owner@bretail.in", "password": PW})).status_code == 401
    assert (await client.post(f"{API}/auth/login", json={"email": "owner@bretail.in",
                                                         "password": "N3w!Password99"})).status_code == 200
    reused = await client.post(f"{API}/auth/reset-password", json={"token": token, "new_password": "Other!Pass123"})
    assert reused.status_code == 404

    # An owner can email a reset link to their own team, not to someone else's.
    owner = _h(await client.post(f"{API}/auth/login", json={"email": "owner@bretail.in", "password": "N3w!Password99"}))
    sent = await client.post(f"{API}/organisation/team/{member_id}/send-reset-link", headers=owner)
    assert sent.status_code == 200 and sent.json() == {"sent": True}
    assert _token(mail, "accounts@bretail.in", "reset-password")
    assert (await client.post(f"{API}/organisation/team/{member_id}/send-reset-link",
                              headers=stranger)).status_code in (403, 422)
    assert member


# --- team invitations ---------------------------------------------------------------------


async def test_a_member_invited_by_email_chooses_their_own_password(app_client, mail):
    client = app_client
    owner, biz = await _signup(client, "business", "B Retail Pvt Ltd", "owner@bretail.in")
    added = await client.post(f"{API}/organisation/team", headers=owner, json={
        "first_name": "Asha", "email": "asha@bretail.in", "profile": "accountant"})
    assert added.status_code == 201, added.text
    assert added.json()["invite_sent"] is True and added.json()["invite_status"] == "pending"
    team = {m["email"]: m for m in (await client.get(f"{API}/organisation/team", headers=owner)).json()}
    assert team["asha@bretail.in"]["invite_status"] == "pending"
    token = _token(mail, "asha@bretail.in", "join")
    letter = next(m for m in mail if "asha@bretail.in" in m["to"])
    assert "B Retail Pvt Ltd" in letter["subject"] and "password" not in letter["subject"].lower()

    # Nobody knows the password in the meantime.
    for guess in (PW, "", "Asha12345!"):
        assert (await client.post(f"{API}/auth/login", json={"email": "asha@bretail.in",
                                                             "password": guess or "x"})).status_code == 401

    # Resend replaces the link.
    resent = await client.post(f"{API}/organisation/team/{added.json()['user_id']}/resend-invite", headers=owner)
    assert resent.status_code == 200 and resent.json()["invite_sent"] is True
    assert (await client.post(f"{API}/auth/invite/resolve", json={"token": token})).json()["state"] == "expired"
    token = _token(mail, "asha@bretail.in", "join")

    preview = (await client.post(f"{API}/auth/invite/resolve", json={"token": token})).json()
    assert preview["state"] == "open" and preview["org_name"] == "B Retail Pvt Ltd" and preview["email"] == "asha@bretail.in"
    joined = await client.post(f"{API}/auth/invite/accept", json={"token": token, "password": "Asha!Pass1234"})
    assert joined.status_code == 200, joined.text
    assert joined.json()["company_id"] == biz["company_id"] and joined.json()["must_change_password"] is False
    asha = _h(joined)
    assert (await client.get(f"{API}/auth/me", headers=asha)).json()["email_verified_at"] is not None
    assert (await client.get(f"{API}/organisation", headers=asha)).json()["my_profile"] == "accountant"

    team = {m["email"]: m for m in (await client.get(f"{API}/organisation/team", headers=owner)).json()}
    assert team["asha@bretail.in"]["invite_status"] is None
    assert (await client.post(f"{API}/auth/invite/resolve", json={"token": token})).json()["state"] == "accepted"
    assert (await client.post(f"{API}/auth/invite/accept", json={"token": token,
                                                                 "password": "Other!Pass123"})).status_code == 404
    assert (await client.post(f"{API}/organisation/team/{added.json()['user_id']}/resend-invite",
                              headers=owner)).status_code == 422


# --- abuse reports and pausing a practice --------------------------------------------------


async def test_a_report_declines_quietly_and_the_admin_can_pause_the_practice(app_client, ctx, mail):
    client = app_client
    _, _, admin = ctx
    partner, firm = await _listed_ca(client, admin, "Mehta and Co", "partner@mehta.in", "012345W")
    owner, _ = await _signup(client, "business", "B Retail Pvt Ltd", "owner@bretail.in")
    req = await _request(client, partner, "stranger@nowhere.in", ["books"])
    letter = next(m for m in mail if m["to"] == ["stranger@nowhere.in"])
    assert "/consent#t=" in letter["text"] and "&r=1" in letter["text"]
    token = _link(mail, "stranger@nowhere.in")

    # No account needed.
    reported = await client.post(f"{API}/consent/report", json={"token": token, "reason": "I do not know them"})
    assert reported.status_code == 200 and reported.json() == {"state": "refused"}
    assert (await client.post(f"{API}/consent/report", json={"token": token})).status_code == 200  # recorded once
    notice = [m for m in mail if m["to"] == ["partner@mehta.in"] and "declined" in m["subject"]]
    assert notice and all("report" not in m["text"].lower() for m in notice)
    mine = {r["id"]: r for r in (await client.get(f"{API}/practice/access-requests", headers=partner)).json()}
    assert mine[req["id"]]["status"] == "refused" and mine[req["id"]]["decided_reason"] is None

    # No tenant can read reports, the reported practice least of all.
    async with await _app_session(firm["company_id"]) as db:
        assert (await db.execute(text("SELECT count(*) FROM advisor_abuse_reports"))).scalar() == 0
    reports = (await client.get(f"{API}/platform/practices/reports", headers=admin)).json()
    assert [(r["firm_name"], r["reporter"], r["reason"]) for r in reports] == \
        [("Mehta and Co", "s•••@nowhere.in", "I do not know them")]
    assert (await client.get(f"{API}/platform/practices/reports", headers=partner)).status_code == 403
    listed = {p["display_name"]: p for p in (await client.get(f"{API}/platform/practices", headers=admin)).json()}
    assert listed["Mehta and Co"]["open_reports"] == 1

    paused = await client.post(f"{API}/platform/practices/reports/{reports[0]['id']}/resolve", headers=admin,
                               json={"action": "suspend", "note": "Unsolicited requests"})
    assert paused.status_code == 200 and paused.json()["resolution"] == "suspended"
    blocked = await client.post(f"{API}/practice/access-requests", headers=partner,
                                json={"email": "owner@bretail.in", "services": ["books"]})
    assert blocked.status_code == 403 and blocked.json()["code"] == "ERR_PRACTICE_SUSPENDED"
    assert (await client.get(f"{API}/organisation/advisors/directory?services=books", headers=owner)).json() == []
    found = await client.post(f"{API}/organisation/advisors/lookup", headers=owner, json={"identifier": "012345W"})
    assert found.status_code in (200, 404) and not (found.status_code == 200 and found.json())
    chosen = await _appoint(client, owner, services=["books"], practice_company_id=firm["company_id"])
    assert chosen.status_code == 404

    lifted = await client.post(f"{API}/platform/practices/{firm['company_id']}/suspend", headers=admin,
                               json={"suspended": False})
    assert lifted.status_code == 200 and lifted.json()["suspended"] is False
    assert (await client.post(f"{API}/practice/access-requests", headers=partner,
                              json={"email": "owner@bretail.in", "services": ["books"]})).status_code == 201


async def test_three_reports_in_a_month_pause_sending_until_reviewed(app_client, ctx, mail):
    client = app_client
    _, _, admin = ctx
    partner, _ = await _signup(client, "ca", "Spam and Co", "partner@spam.in")
    for i in range(3):
        await _request(client, partner, f"target{i}@nowhere.in", ["books"])
        token = _link(mail, f"target{i}@nowhere.in")
        assert (await client.post(f"{API}/consent/report", json={"token": token})).status_code == 200
    paused = await client.post(f"{API}/practice/access-requests", headers=partner,
                               json={"email": "target9@nowhere.in", "services": ["books"]})
    assert paused.status_code == 403 and paused.json()["code"] == "ERR_PRACTICE_PAUSED"

    # Dismissing the reports lifts it.
    for r in (await client.get(f"{API}/platform/practices/reports", headers=admin)).json():
        await client.post(f"{API}/platform/practices/reports/{r['id']}/resolve", headers=admin,
                          json={"action": "dismiss"})
    assert (await client.post(f"{API}/practice/access-requests", headers=partner,
                              json={"email": "target9@nowhere.in", "services": ["books"]})).status_code == 201


# --- access ends at once, not when a token expires -----------------------------------------


async def test_a_removed_member_and_an_ended_advisor_lose_access_mid_session(app_client, mail):
    client = app_client
    owner, biz = await _signup(client, "business", "B Retail Pvt Ltd", "owner@bretail.in", services=["books", "gst"])
    member_id, member = await _add_member(client, owner, "accounts@bretail.in", "accountant")
    assert (await client.get(f"{API}/journal-entries", headers=member)).status_code == 200
    assert (await client.delete(f"{API}/organisation/team/{member_id}", headers=owner)).status_code == 204
    gone = await client.get(f"{API}/journal-entries", headers=member)
    assert gone.status_code == 401 and gone.json()["code"] == "ERR_COMPANY_ACCESS_ENDED"

    # A narrowed advisor loses the removed service at once too, on the same token.
    partner, firm = await _signup(client, "ca", "Mehta and Co", "partner@mehta.in")
    req = await _request(client, partner, "owner@bretail.in", ["books", "gst"])
    await client.post(f"{API}/consent/app/{req['id']}/code", headers=owner)
    given = await client.post(f"{API}/consent/app/{req['id']}/decide", headers=owner, json={
        **AUTHORISE, "company_id": biz["company_id"], "services": ["books", "gst"],
        "code": _code(mail, "owner@bretail.in")})
    assert given.status_code == 200, given.text
    inside = _h(await client.post(f"{API}/auth/switch-company", headers=partner,
                                  json={"company_id": biz["company_id"]}))
    body = {"posting_date": "2026-04-01", "accounts": []}
    assert (await client.post(f"{API}/journal-entries", headers=inside, json=body)).status_code != 403
    advisor = (await client.get(f"{API}/organisation/advisors", headers=owner)).json()[0]
    narrowed = await client.patch(f"{API}/organisation/advisors/{advisor['engagement_id']}", headers=owner,
                                  json={"services": ["gst"], "include_banking": False})
    assert narrowed.status_code == 200, narrowed.text
    refused = await client.post(f"{API}/journal-entries", headers=inside, json=body)
    assert refused.status_code == 403, refused.text
    assert (await client.get(f"{API}/journal-entries", headers=inside)).status_code == 200  # still reads
    assert firm
