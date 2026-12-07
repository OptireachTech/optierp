"""Demo accounts for the CA/CS advisor flows (docs/ADVISOR_CONSENT_DEMO_GUIDE.md).

    cd backend && python -m scripts.seed_advisor_demo

Creates, through the app's own API (so every side effect is the real one), three practices
and three businesses with the logins listed in the guide, all with the password
``Demo@12345``:

* Mehta & Co (CA): listed and verified, so it appears in businesses' list.
* Shah Partners (CA and CS): listed but not yet verified; the platform admin verifies it
  during the demo.
* Iyer Associates (CS): cannot be listed (ICSI); found by ICSI number.
* Bharat Retail Pvt Ltd (owner and accountant), Coastal Stores LLP and Deccan Foods Pvt Ltd.

Safe to run again: accounts that exist are left as they are and their profiles re-applied.
It does not reset what a demo did (connections, consents); end access under Advisors to
repeat a scenario. Verification uses the platform admin (``--admin-email`` /
``--admin-password``, default admin@example.com / ChangeMe!123). If that login fails,
the script marks the practice verified directly in the database.

Uses the database in backend/.env, like the app. Unset DATABASE_URL first if a test run
left one in your shell.
"""

from __future__ import annotations

import argparse
import asyncio

from httpx import ASGITransport, AsyncClient

API = "/api/v1"
PASSWORD = "Demo@12345"
DOMAIN = "example.com"

PRACTICES = [
    {
        "key": "mehta", "org_type": "ca", "org_name": "Mehta & Co", "first": "Rohan", "last": "Mehta",
        "email": f"partner@mehta.{DOMAIN}",
        "profile": {"icai_frn": "012345W", "icai_membership_no": "123456", "city": "Pune", "state": "Maharashtra",
                    "services_offered": ["books", "gst", "tds", "itr"], "listed": True},
        "verify": True,
        "team": [{"first": "Arjun", "last": "Kulkarni", "email": f"article@mehta.{DOMAIN}", "profile": "staff"}],
    },
    {
        "key": "shah", "org_type": "ca_cs", "org_name": "Shah Partners", "first": "Kiran", "last": "Shah",
        "email": f"partner@shah.{DOMAIN}",
        "profile": {"icai_frn": "054321N", "icai_membership_no": "234567", "icsi_membership_no": "A23456",
                    "city": "Mumbai", "state": "Maharashtra",
                    "services_offered": ["books", "gst", "tds", "secretarial"], "listed": True},
        "verify": False,
        "team": [],
    },
    {
        "key": "iyer", "org_type": "cs", "org_name": "Iyer Associates", "first": "Lakshmi", "last": "Iyer",
        "email": f"partner@iyer.{DOMAIN}",
        "profile": {"icsi_membership_no": "A12345", "icsi_cop_no": "9876", "city": "Chennai", "state": "Tamil Nadu",
                    "services_offered": ["secretarial"], "listed": False},
        "verify": False,
        "team": [],
    },
]

BUSINESSES = [
    {
        "org_name": "Bharat Retail Pvt Ltd", "first": "Anita", "last": "Desai", "email": f"owner@bharatretail.{DOMAIN}",
        "constitution": "company", "gstin": "27AABCB1234K1Z5", "services": ["books", "gst", "tds", "secretarial"],
        # Moving from Tally, so its Getting started shows the import steps (Tally demo guide).
        "source": "tally",
        "team": [{"first": "Priya", "last": "Nair", "email": f"accounts@bharatretail.{DOMAIN}", "profile": "accountant"}],
    },
    {
        "org_name": "Coastal Stores LLP", "first": "Vikram", "last": "Rao", "email": f"owner@coastalstores.{DOMAIN}",
        "constitution": "llp", "gstin": None, "services": ["books", "gst", "secretarial"], "team": [],
    },
    {
        "org_name": "Deccan Foods Pvt Ltd", "first": "Meera", "last": "Joshi", "email": f"owner@deccanfoods.{DOMAIN}",
        "constitution": "company", "gstin": None, "services": ["books", "gst"], "team": [],
    },
]


def _h(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


async def _login(client: AsyncClient, email: str, password: str = PASSWORD) -> tuple[dict, dict] | None:
    resp = await client.post(f"{API}/auth/login", json={"email": email, "password": password})
    if resp.status_code != 200:
        return None
    body = resp.json()
    return _h(body["access_token"]), body


async def _org(client: AsyncClient, body: dict, signup_code: str | None) -> tuple[dict, str, str]:
    """Sign up, or sign in if the account exists. Returns (headers, company_id, 'created'|'exists')."""
    resp = await client.post(f"{API}/auth/signup", json={**body, "password": PASSWORD, "signup_code": signup_code})
    if resp.status_code == 201:
        data = resp.json()
        return _h(data["access_token"]), data["company_id"], "created"
    if resp.status_code == 409 and resp.json().get("field") != "email":
        raise SystemExit(f"Could not create {body['org_name']}: {resp.json().get('detail')} (another organisation "
                         "already uses that name or abbreviation). Rename it in PRACTICES/BUSINESSES and run again.")
    if resp.status_code == 409:
        found = await _login(client, body["email"])
        if found is None:
            raise SystemExit(f"{body['email']} exists but the demo password does not work; reset it first.")
        headers, data = found
        return headers, data["company_id"], "exists"
    raise SystemExit(f"Could not create {body['org_name']}: {resp.status_code} {resp.text}")


async def _team(client: AsyncClient, admin_headers: dict, member: dict) -> str:
    resp = await client.post(f"{API}/organisation/team", headers=admin_headers, json={
        "first_name": member["first"], "last_name": member["last"], "email": member["email"],
        "password": PASSWORD, "profile": member["profile"]})
    if resp.status_code == 201:
        return "created"
    if resp.status_code == 409:
        return "exists"
    raise SystemExit(f"Could not add {member['email']}: {resp.status_code} {resp.text}")


async def _clear_forced_change(emails: list[str]) -> None:
    """Demo logins should open straight into the app: not the change-password screen, and
    with the address confirmed (Phase 4), so the demo practices can send requests. The sign-up
    demo (scenario P) uses fresh addresses to show confirmation itself."""
    from sqlalchemy import func, update

    from app.core.database import async_session_factory
    from app.models.core import User

    async with async_session_factory() as db:
        await db.execute(update(User).where(User.email.in_(emails)).values(must_change_password=False))
        await db.execute(update(User).where(User.email.in_(emails), User.email_verified_at.is_(None))
                         .values(email_verified_at=func.now()))
        await db.commit()


async def _verify_directly(company_id: str) -> None:
    import uuid
    from datetime import UTC, datetime

    from sqlalchemy import update

    from app.core.database import async_session_factory
    from app.models.practice import PracticeProfile

    async with async_session_factory() as db:
        await db.execute(update(PracticeProfile).where(PracticeProfile.company_id == uuid.UUID(company_id))
                         .values(verified_at=datetime.now(UTC)))
        await db.commit()


async def main() -> None:
    from app.core.production_guard import refuse_demo_seed  # noqa: PLC0415

    # These logins and their password are published in the repository.
    refuse_demo_seed("seed_advisor_demo")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--admin-email", default="admin@example.com")
    parser.add_argument("--admin-password", default="ChangeMe!123")
    args = parser.parse_args()

    from app.core.config import get_settings
    from app.main import app

    settings = get_settings()
    settings.signup_enabled = True  # this process only: the demo accounts are made through sign-up
    settings.auth_rate_limit_enabled = False
    code = settings.signup_code or None
    report: list[tuple[str, str, str, str]] = []
    team_emails: list[str] = []

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://seed") as client:
        admin = await _login(client, args.admin_email, args.admin_password)
        for p in PRACTICES:
            headers, company_id, state = await _org(client, {
                "org_type": p["org_type"], "org_name": p["org_name"], "first_name": p["first"],
                "last_name": p["last"], "email": p["email"]}, code)
            resp = await client.put(f"{API}/practice/profile", headers=headers,
                                    json={"accepting_clients": True, **p["profile"]})
            if resp.status_code != 200:
                raise SystemExit(f"Profile for {p['org_name']}: {resp.status_code} {resp.text}")
            if p["verify"]:
                if admin is not None:
                    resp = await client.post(f"{API}/platform/practices/{company_id}/verify", headers=admin[0],
                                             json={"verified": True})
                    if resp.status_code != 200:
                        await _verify_directly(company_id)
                else:
                    await _verify_directly(company_id)
            report.append((p["org_name"], "Partner", p["email"], state))
            for m in p["team"]:
                report.append((p["org_name"], "Staff", m["email"], await _team(client, headers, m)))
                team_emails.append(m["email"])

        for b in BUSINESSES:
            headers, _company_id, state = await _org(client, {
                "org_type": "business", "org_name": b["org_name"], "first_name": b["first"], "last_name": b["last"],
                "email": b["email"], "constitution": b["constitution"], "gstin": b["gstin"],
                "services": b["services"], "source_system": b.get("source", "none")}, code)
            report.append((b["org_name"], "Owner", b["email"], state))
            for m in b["team"]:
                report.append((b["org_name"], m["profile"].capitalize(), m["email"], await _team(client, headers, m)))
                team_emails.append(m["email"])

    confirmed = team_emails + [email for _org, _role, email, _state in report]
    if admin is not None:  # the platform admin is a demo login too
        confirmed.append(args.admin_email)
    await _clear_forced_change(confirmed)
    print(f"\nDemo accounts (password for all: {PASSWORD})\n")
    print(f"{'Organisation':<22} {'Role':<11} {'Email':<38} State")
    for org, role, email, state in report:
        print(f"{org:<22} {role:<11} {email:<38} {state}")
    print(f"\nPlatform admin: {args.admin_email} ({'signed in' if admin else 'login failed: verified directly'})")


if __name__ == "__main__":
    asyncio.run(main())
