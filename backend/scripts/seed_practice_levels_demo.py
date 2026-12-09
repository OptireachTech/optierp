"""Demo practice for firm roles and per-client levels (docs/ACCESS_MANAGEMENT_DEMO_GUIDE.md, Phase 4).

    cd backend && python -m scripts.seed_practice_levels_demo

Made through the app's own API, like ``seed_advisor_demo``, so every side effect is the real
one. Password for every login: ``Demo@12345``.

* **Verma & Co Demo** (CA and CS practice): partner Vikram, practice manager Kavya, staff Rahul,
  article Anil.
* **Lotus Garments Demo**: a *managed* client (the practice keeps its books).
* **Rose Bakery Demo**: a business on OptiERP, owner Rosa, *connected* to the practice with
  bookkeeping access (a connection code the owner accepted).

Each run puts the client teams back to the guide's starting point: on Lotus, Rahul at View and
Anil at Prepare; on Rose, Rahul at Full and Anil at Prepare; Kavya on neither. Refuses production.
Uses the database in backend/.env, like the app.
"""

from __future__ import annotations

import asyncio

from httpx import AsyncClient, ASGITransport

from scripts.seed_advisor_demo import API, PASSWORD, _clear_forced_change, _login, _org, _team

FIRM = {"org_type": "ca_cs", "org_name": "Verma & Co Demo", "first_name": "Vikram", "last_name": "Verma",
        "email": "partner@verma.example.com"}
TEAM = [
    {"first": "Kavya", "last": "Manager", "email": "manager@verma.example.com", "profile": "manager"},
    {"first": "Rahul", "last": "Staff", "email": "staff@verma.example.com", "profile": "staff"},
    {"first": "Anil", "last": "Article", "email": "article@verma.example.com", "profile": "article"},
]
MANAGED = {"client_name": "Lotus Garments Demo", "services": ["books"], "constitution": "partnership"}
BUSINESS = {"org_type": "business", "org_name": "Rose Bakery Demo", "first_name": "Rosa", "last_name": "Owner",
            "email": "owner@rosebakery.example.com", "constitution": "llp", "services": ["books"],
            "source_system": "none"}
# client -> {email: level}
LEVELS = {
    "Lotus Garments Demo": {"staff@verma.example.com": "view", "article@verma.example.com": "prepare"},
    "Rose Bakery Demo": {"staff@verma.example.com": "full", "article@verma.example.com": "prepare"},
}


def _ok(resp, what: str):
    if resp.status_code not in (200, 201):
        raise SystemExit(f"{what}: {resp.status_code} {resp.text}")
    return resp.json()


async def main() -> None:
    from app.core.production_guard import refuse_demo_seed  # noqa: PLC0415

    refuse_demo_seed("seed_practice_levels_demo")
    from app.core.config import get_settings
    from app.main import app

    settings = get_settings()
    settings.signup_enabled = True  # this process only: the demo accounts are made through sign-up
    settings.auth_rate_limit_enabled = False
    code = settings.signup_code or None

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://seed") as client:
        partner, _firm_id, state = await _org(client, FIRM, code)
        print(f"{FIRM['org_name']}: {state}")
        for member in TEAM:
            print(f"  {member['email']} ({member['profile']}): {await _team(client, partner, member)}")
        await _clear_forced_change([FIRM["email"], *(m["email"] for m in TEAM), BUSINESS["email"]])

        clients = _ok(await client.get(f"{API}/practice/clients", headers=partner), "list clients")
        if not any(c["client_name"] == MANAGED["client_name"] for c in clients):
            _ok(await client.post(f"{API}/practice/clients", headers=partner, json=MANAGED), "add managed client")
            print(f"{MANAGED['client_name']}: created (managed)")

        owner, _biz_id, state = await _org(client, BUSINESS, code)
        print(f"{BUSINESS['org_name']}: {state}")
        advisors = _ok(await client.get(f"{API}/organisation/advisors", headers=owner), "advisors")
        if not any(a["firm_name"] == FIRM["org_name"] and a["status"] == "active" for a in advisors):
            issued = _ok(await client.post(f"{API}/practice/connections", headers=partner,
                                           json={"services": ["books"]}), "connection code")
            _ok(await client.post(f"{API}/organisation/advisors/accept", headers=owner,
                                  json={"code": issued["code"]}), "accept connection")
            print(f"{BUSINESS['org_name']}: connected to {FIRM['org_name']}")

        clients = _ok(await client.get(f"{API}/practice/clients", headers=partner), "list clients")
        for name, levels in LEVELS.items():
            row = next((c for c in clients if c["client_name"] == name), None)
            if row is None:
                raise SystemExit(f"{name} is not among {FIRM['org_name']}'s clients")
            team = _ok(await client.get(f"{API}/practice/clients/{row['id']}/team", headers=partner), "team")
            by_email = {m["email"]: m["user_id"] for m in team}
            members = [{"user_id": by_email[e], "access_level": lv} for e, lv in levels.items()]
            _ok(await client.put(f"{API}/practice/clients/{row['id']}/team", headers=partner,
                                 json={"members": members}), f"team of {name}")
            print(f"{name}: " + ", ".join(f"{e.split('@')[0]} at {lv}" for e, lv in levels.items()))

        if await _login(client, FIRM["email"]) is None:
            raise SystemExit(f"{FIRM['email']} exists but the demo password does not work")

    print(f"\nPassword for every login: {PASSWORD}")


if __name__ == "__main__":
    asyncio.run(main())
