"""Populate the practice-side and delegation features so a person can click through them.

The earlier seeds (``seed_secretarial_demo`` / ``_scenario`` / ``_deep``) fill the module's
registers, meetings, circulars, filings and capital. This one adds what was built after them,
and it is deliberately the part a *team* needs in order to test the module together:

* **Three more people at the practice** - an associate (drafts, cannot approve), a second
  Company Secretary (the checker), plus the existing partner - so maker-checker has a maker and
  a checker who are genuinely different people.
* **Managed clients ready to hand over** - Riverdale Foods and Kestrel Components, with
  directors (one shared between them), a signed board meeting, certificates and a calendar.
* **Each client's own OptiReach account** - so the accepting side of a hand-over exists, plus
  an account (Sunrise) that already holds an entity with the same CIN, to show the refusal.
* **The work board and the approvals queue** - tasks in every column with real checklists, and
  approvals that are pending, decided-and-used, and rejected.
* **Delegation extras** - a second Mango entity that the firm is *not* granted (scoping), and a
  live invitation from each side.
* **A client-portal link, and sample MCA spreadsheets** to import.

It drives the real API in-process, as the real demo users, so permissions and second-signature
gates apply exactly as they do for a person in a browser. Idempotent: safe to re-run.

    python -m scripts.seed_secretarial_practice

Needs the earlier seeds to have run (the two demo tenants and their logins).
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from datetime import date, timedelta
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

PASSWORD = "Demo!Pass123"
ADMIN = ("admin@example.com", "ChangeMe!123")
FY = "2025-26"
MANGO = "Mango Appliances Demo"
FIRM = "OptiReach Demo Pvt Ltd"


def _args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument(
        "--database-url",
        default=os.environ.get("SEED_DATABASE_URL") or os.environ.get("MIGRATIONS_DATABASE_URL"),
        help="Owner-role DSN. Defaults to MIGRATIONS_DATABASE_URL, then backend/.env.",
    )
    p.add_argument(
        "--samples-dir",
        default=str(BACKEND.parent / "docs" / "demo-data"),
        help="Where to write the sample MCA spreadsheets.",
    )
    return p.parse_args()


ARGS = _args()
if ARGS.database_url:
    os.environ["DATABASE_URL"] = ARGS.database_url
else:
    from app.core.config import get_settings

    os.environ["DATABASE_URL"] = get_settings().alembic_url

from app.core.config import get_settings  # noqa: E402

# The links this script prints must open the SPA you are actually running. The setting defaults
# to the Docker frontend's port; a local `vite` dev server is on the first allowed origin.
_settings = get_settings()
if _settings.public_base_url == "http://localhost:8080" and _settings.cors_origins:
    os.environ["PUBLIC_BASE_URL"] = _settings.cors_origins[0]
get_settings.cache_clear()

from httpx import ASGITransport, AsyncClient  # noqa: E402
from sqlalchemy import select  # noqa: E402

from app.core.database import async_session_factory, set_company_context  # noqa: E402
from app.main import app  # noqa: E402
from app.models.core import Company  # noqa: E402
from app.models.secretarial import SecretarialSettings  # noqa: E402
from app.services import module_flags as module_flags_service  # noqa: E402

API = "/api/v1"

# --- The cast ----------------------------------------------------------------------

# (email, first name, roles) -- staff at the practice, in addition to cs@optireachsecretarial.com
STAFF = [
    ("associate@optireachsecretarial.com", "Neha", ["CS Associate"]),
    ("partner@optireachsecretarial.com", "Meera", ["Company Secretary"]),
]

# Each managed client also gets its own OptiReach account, so a hand-over has a receiving side.
# (account name, abbr, owner email, owner first name)
CLIENT_ACCOUNTS = [
    ("Riverdale Foods (Client Account)", "RVFD", "owner@riverdalefoods.in", "Vikram"),
    ("Kestrel Components (Client Account)", "KSTR", "owner@kestrelcomponents.in", "Kavita"),
    ("Sunrise Textiles (Client Account)", "SNRS", "owner@sunrisetextiles.in", "Sunita"),
]

RIVERDALE = ("Riverdale Foods Pvt Ltd", "U15100MH2018PTC300001")
KESTREL = ("Kestrel Components Pvt Ltd", "U29100MH2016PTC500001")

# (full name, DIN, email)
DIRECTORS = {
    "vikram": ("Vikram Shah", "08123401", "vikram@riverdalefoods.in"),
    "anita": ("Anita Rao", "08123402", "anita.rao@example.in"),  # sits on BOTH boards
    "devendra": ("Devendra Patil", "08123403", "devendra@riverdalefoods.in"),
    "rohan": ("Rohan Kulkarni", "08123404", "rohan@kestrelcomponents.in"),
    "farah": ("Farah Sheikh", "08123405", "farah@kestrelcomponents.in"),
}


class Api:
    """The real API, in-process, as real logins."""

    def __init__(self, client: AsyncClient):
        self.client = client
        self._headers: dict[str, dict[str, str]] = {}
        self.user_ids: dict[str, str] = {}

    async def as_user(self, email: str, password: str = PASSWORD) -> dict[str, str]:
        if email not in self._headers:
            resp = await self.client.post(f"{API}/auth/login", json={"email": email, "password": password})
            if resp.status_code != 200:
                raise SystemExit(f"! cannot log in as {email} ({resp.status_code}): run the earlier seeds first")
            self._headers[email] = {"Authorization": f"Bearer {resp.json()['access_token']}"}
            self.user_ids[email] = resp.json()["user_id"]
        return self._headers[email]

    async def call(self, method: str, path: str, who: str, *, expect=(200, 201), **kw):
        headers = await self.as_user(*(who if isinstance(who, tuple) else (who,)))
        resp = await self.client.request(method, f"{API}{path}", headers=headers, **kw)
        if resp.status_code not in expect:
            raise SystemExit(f"! {method} {path} as {who if isinstance(who, str) else who[0]} -> {resp.status_code}: {resp.text[:300]}")
        return resp

    async def get(self, path, who, **kw):
        return (await self.call("GET", path, who, **kw)).json()

    async def post(self, path, who, body=None, **kw):
        return await self.call("POST", path, who, json=body or {}, **kw)

    async def patch(self, path, who, body, **kw):
        return await self.call("PATCH", path, who, json=body, **kw)


# --- Step 0: the tenants and the earlier seeds must exist --------------------------


async def _company_id(name: str):
    async with async_session_factory() as db:
        return await db.scalar(select(Company.id).where(Company.company_name == name))


async def check_prerequisites() -> None:
    missing = [n for n in (MANGO, FIRM) if await _company_id(n) is None]
    if missing:
        raise SystemExit(
            f"! company not found: {', '.join(missing)}. Create the demo tenants and run "
            "seed_secretarial_demo / _scenario / _deep first (see docs/SECRETARIAL_DEMO_AND_TEST_GUIDE.md)."
        )


# --- Step 1: people and accounts ---------------------------------------------------


async def ensure_user(api: Api, email: str, first: str, company_id, roles: list[str]) -> None:
    resp = await api.client.post(f"{API}/auth/login", json={"email": email, "password": PASSWORD})
    if resp.status_code == 200:
        return
    await api.post(
        "/users",
        ADMIN,
        {
            "email": email,
            "first_name": first,
            "password": PASSWORD,
            "default_company_id": str(company_id),
            "roles": roles,
        },
    )
    print(f"  created {email}")


async def ensure_company(api: Api, name: str, abbr: str):
    existing = await _company_id(name)
    if existing:
        return existing
    resp = await api.post(
        "/companies",
        ADMIN,
        {"company_name": name, "abbr": abbr, "default_currency": "INR", "country_code": "IN"},
    )
    print(f"  created account '{name}'")
    return resp.json()["id"]


async def enable_secretarial(company_id, *, profile: str) -> None:
    """Settings row (profile) and the module flag, so the launcher and sidebar show the module."""
    async with async_session_factory() as db:
        await set_company_context(db, company_id)
        settings = await db.scalar(
            select(SecretarialSettings).where(SecretarialSettings.company_id == company_id)
        )
        if settings is None:
            settings = SecretarialSettings(company_id=company_id)
            db.add(settings)
        settings.profile = profile
        await db.flush()
        await module_flags_service.update_module_flags(db, company_id, {"secretarial": True})
        await db.commit()


async def seed_people(api: Api) -> None:
    print("People and accounts:")
    firm_id = await _company_id(FIRM)
    for email, first, roles in STAFF:
        await ensure_user(api, email, first, firm_id, roles)
    for name, abbr, email, first in CLIENT_ACCOUNTS:
        company_id = await ensure_company(api, name, abbr)
        await ensure_user(api, email, first, company_id, ["Company Secretary", "Accounts Manager"])
        await enable_secretarial(company_id, profile="business")
    print("  practice staff: cs@ (partner), partner@ (checker), associate@ (maker)")
    print("  client accounts: Riverdale, Kestrel, Sunrise - each with its own owner login")


# --- Step 2: managed clients ------------------------------------------------------

CS = "cs@optireachsecretarial.com"
ASSOC = "associate@optireachsecretarial.com"
PARTNER = "partner@optireachsecretarial.com"


async def _entity(api: Api, who: str, name: str, cin: str, **extra) -> str:
    listing = await api.get("/secretarial/entities", who, params={"page_size": 200})
    for item in listing["items"]:
        if item["entity_name"] == name:
            return item["id"]
    resp = await api.post(
        "/secretarial/entities",
        who,
        {"entity_name": name, "kind": "company", "entity_class": "private", "cin": cin, **extra},
    )
    return resp.json()["id"]


async def _person(api: Api, who: str, key: str) -> str:
    name, din, email = DIRECTORS[key]
    listing = await api.get("/secretarial/persons", who, params={"page_size": 200})
    for item in listing["items"]:
        if item.get("din") == din:
            return item["id"]
    resp = await api.post("/secretarial/persons", who, {"full_name": name, "din": din, "email": email})
    return resp.json()["id"]


async def _appoint(api: Api, who: str, entity_id: str, person_id: str, on: str) -> None:
    have = await api.get(f"/secretarial/entities/{entity_id}/appointments", who, params={"page_size": 200})
    if any(a["person_id"] == person_id for a in have["items"]):
        return
    await api.post(
        "/secretarial/appointments",
        who,
        {"entity_id": entity_id, "person_id": person_id, "role_type": "director", "appointed_on": on},
    )


async def _generate(api: Api, who: str, entity_id: str) -> None:
    await api.post("/secretarial/compliance/generate", who, {"fy": FY, "entity_id": entity_id})


async def _signed_meeting(api: Api, who: str, entity_id: str, people: list[str], title: str, when: date) -> None:
    existing = await api.get("/secretarial/meetings", who, params={"entity_id": entity_id})
    if any(m["title"] == title for m in existing["items"]):
        return
    meeting = (
        await api.post(
            "/secretarial/meetings",
            who,
            {
                "entity_id": entity_id,
                "meeting_type": "board",
                "title": title,
                "scheduled_at": f"{when.isoformat()}T11:00:00+05:30",
                "venue": "Registered office",
                "chairperson_id": people[0],
            },
        )
    ).json()
    mid = meeting["id"]
    # Notice went out three weeks ahead, so the SS-1 seven-day rule is honoured.
    await api.patch(f"/secretarial/meetings/{mid}", who, {"notice_sent_on": (when - timedelta(days=21)).isoformat()})
    await call_put(api, f"/secretarial/meetings/{mid}/agenda", who, [
        {"title": "Approval of the minutes of the previous meeting"},
        {
            "title": "Approve the financial statements for FY 2025-26",
            "resolution_text": "RESOLVED THAT the audited financial statements for FY 2025-26 be approved.",
        },
        {"title": "Authorise the Company Secretary to file the annual return"},
    ])
    await call_put(api, f"/secretarial/meetings/{mid}/attendance", who, [
        {"person_id": p, "status": "present", "is_chairperson": i == 0} for i, p in enumerate(people)
    ])
    for step, extra in (
        ("scheduled", {}),
        ("held", {"on_date": when.isoformat()}),
        ("minutes_draft", {}),
        ("minutes_signed", {"pages": 2}),
    ):
        await api.post(f"/secretarial/meetings/{mid}/transition", who, {"target": step, **extra})


async def call_put(api: Api, path: str, who: str, body):
    return await api.call("PUT", path, who, json=body)


async def _certificate(api: Api, who: str, entity_id: str, holder: str, shares: int) -> None:
    have = await api.get("/secretarial/capital/certificates", who, params={"entity_id": entity_id, "page_size": 100})
    if any(c["holder_name"] == holder and c["status"] == "issued" for c in have["items"]):
        return
    await api.post(
        "/secretarial/capital/certificates",
        who,
        {
            "entity_id": entity_id,
            "holder_name": holder,
            "no_of_shares": str(shares),
            "share_class": "Equity",
            "face_value": "10",
        },
    )


async def seed_clients(api: Api) -> dict[str, str]:
    print("Managed clients (held by the practice, ready to hand over):")
    river = await _entity(
        api, CS, *RIVERDALE, incorporated_on="2018-04-12", email="secretarial@riverdalefoods.in",
        registered_office={"line1": "14 Harbour Road", "city": "Pune", "state": "Maharashtra", "pincode": "411001"},
    )
    # No email on Kestrel: the sample MCA company master fills it, which is the "fills blanks" demo.
    # (Riverdale has one typed, and the sample file says something different: the "skips" demo.)
    kest = await _entity(
        api, CS, *KESTREL, incorporated_on="2016-08-03",
        registered_office={"line1": "Plot 7, MIDC", "city": "Nashik", "state": "Maharashtra", "pincode": "422010"},
    )
    p = {k: await _person(api, CS, k) for k in DIRECTORS}
    for k in ("vikram", "anita", "devendra"):
        await _appoint(api, CS, river, p[k], "2018-04-12")
    for k in ("anita", "rohan", "farah"):
        await _appoint(api, CS, kest, p[k], "2016-08-03")

    # Kestrel's figures are typed in and cross the CSR threshold; Riverdale's are NOT entered, so its
    # CSR row is created and flagged "could not be decided" -- the honest-about-doubt demo.
    # s.135 and the small-company turnover test (s.2(85)(ii)) read the *preceding* year, so Kestrel
    # needs FY 2024-25 as well: Rs 5.6 cr net profit puts CSR on it, and Rs 2 cr paid-up with Rs 28 cr
    # turnover keeps it a small company (MGT-7A, two board meetings).
    # Rule 9B asks whether it was a small company at every year end from 31 March 2023, and the first
    # of those tests reads FY 2021-22's turnover, so the three years before are entered too (small under
    # G.S.R. 700(E): Rs 4 cr / Rs 40 cr). Without them the Demat screen can only say "cannot tell".
    # Net profit stays under Rs 5 cr, so no earlier CSR year.
    for fy, turnover, profit, worth, reserves in (("2021-22", "180000000", "30000000", "95000000", "40000000"),
                                                  ("2022-23", "220000000", "38000000", "110000000", "50000000"),
                                                  ("2023-24", "250000000", "42000000", "130000000", "65000000")):
        await api.call(
            "PUT", f"/secretarial/entities/{kest}/facts", CS,
            json={"fy": fy, "turnover": turnover, "net_profit": profit, "net_worth": worth,
                  "paid_up_capital": "20000000", "free_reserves": reserves},
        )
    await api.call(
        "PUT", f"/secretarial/entities/{kest}/facts", CS,
        json={"fy": "2024-25", "turnover": "280000000", "net_profit": "56000000", "net_worth": "150000000",
              "paid_up_capital": "20000000", "free_reserves": "80000000"},
    )
    await api.call(
        "PUT", f"/secretarial/entities/{kest}/facts", CS,
        json={"fy": FY, "turnover": "310000000", "net_profit": "62000000", "net_worth": "180000000",
              "paid_up_capital": "20000000", "free_reserves": "95000000"},
    )
    await _generate(api, CS, river)
    await _generate(api, CS, kest)

    await _signed_meeting(api, CS, river, [p["vikram"], p["anita"], p["devendra"]],
                          "Board meeting - approval of accounts FY 2025-26", date(2026, 8, 20))
    await _certificate(api, CS, river, "Vikram Shah", 1000)
    await _certificate(api, CS, river, "Anita Rao", 500)
    await _certificate(api, CS, kest, "Rohan Kulkarni", 5000)
    print("  Riverdale Foods: 3 directors, signed board meeting, 2 certificates, FY 2025-26 calendar (CSR flagged)")
    print("  Kestrel Components: 3 directors (Anita Rao is on both boards), CSR applies from its figures")

    # Sunrise's own account already holds an entity with the same CIN, so accepting a hand-over
    # of Sunrise is refused with a warning until they rename it.
    sunrise = next(
        i for i in (await api.get("/secretarial/entities", CS, params={"page_size": 200}))["items"]
        if i["entity_name"] == "Sunrise Textiles Pvt Ltd"
    )
    sunrise_id = sunrise["id"]
    if sunrise.get("cin"):
        owner = "owner@sunrisetextiles.in"
        theirs = await api.get("/secretarial/entities", owner, params={"page_size": 200})
        if not any(i.get("cin") == sunrise["cin"] for i in theirs["items"]):
            await api.post(
                "/secretarial/entities", owner,
                {"entity_name": "Sunrise Textiles (draft)", "kind": "company", "entity_class": "private", "cin": sunrise["cin"]},
            )
        print("  Sunrise Textiles: its own account already holds an entity with the same CIN (clash demo)")
    return {"river": river, "kest": kest, "sunrise": sunrise_id}


# --- Step 3: the work board --------------------------------------------------------


async def seed_tasks(api: Api, ids: dict[str, str]) -> None:
    print("Work board:")
    rows = (await api.get("/secretarial/tasks", CS, params={"page_size": 200}))["items"]
    existing = {t["title"] for t in rows}
    has_started_from_calendar = any(t.get("item_id") for t in rows)
    await api.as_user(ASSOC)
    neha = api.user_ids[ASSOC]
    today = date.today()

    async def task(title: str, **body) -> dict | None:
        if title in existing:
            return None
        resp = await api.post("/secretarial/tasks", CS, {"title": title, **body})
        return resp.json()

    async def tick(task_row: dict, how_many: int | None = None) -> None:
        steps = await api.get(f"/secretarial/tasks/{task_row['id']}/checklist", CS)
        for step in steps[: how_many if how_many is not None else len(steps)]:
            await api.post(f"/secretarial/checklist-items/{step['id']}/tick", CS, {"is_done": True})

    agm = await task(
        "Prepare the AGM pack - Riverdale Foods", entity_id=ids["river"], template_code="AGM",
        priority="high", due_on=(today + timedelta(days=21)).isoformat(), assigned_to_user_id=neha,
    )
    if agm:
        await tick(agm, 3)
        await api.patch(f"/secretarial/tasks/{agm['id']}", CS, {"status": "in_progress"})
    await task(
        "Director KYC sweep - Kestrel", entity_id=ids["kest"], template_code="DIR-3-KYC",
        priority="normal", due_on=(today + timedelta(days=10)).isoformat(), assigned_to_user_id=neha,
    )
    dsc = await task("Collect DSCs for the Mehta group", priority="normal", due_on=(today + timedelta(days=5)).isoformat())
    if dsc:
        await api.patch(f"/secretarial/tasks/{dsc['id']}", CS, {"status": "in_progress"})
        await api.patch(f"/secretarial/tasks/{dsc['id']}", CS,
                        {"status": "blocked", "blocked_reason": "Two directors are abroad until next week"})
    onboard = await task("Onboard Kestrel Components", entity_id=ids["kest"], template_code="ONBOARDING", priority="low")
    if onboard:
        await tick(onboard)
        await api.patch(f"/secretarial/tasks/{onboard['id']}", CS, {"status": "in_progress"})
        await api.patch(f"/secretarial/tasks/{onboard['id']}", CS, {"status": "done"})
    await task(
        "Chase the auditor's signed report - Sunrise", entity_id=ids["sunrise"], priority="urgent",
        due_on=(today - timedelta(days=3)).isoformat(),
    )

    # "Start work" on a calendar row: a card carrying the checklist that obligation implies.
    items = await api.get("/secretarial/compliance/items", CS,
                          params={"entity_id": ids["river"], "fy": FY, "open_only": "true", "page_size": 50})
    if items["items"] and not has_started_from_calendar:
        await api.post(f"/secretarial/compliance/items/{items['items'][0]['id']}/task", CS)
    counts = await api.get("/secretarial/tasks/counts", CS)
    print(f"  tasks by column: {counts}")


# --- Step 4: maker-checker ---------------------------------------------------------


async def seed_approvals(api: Api, ids: dict[str, str]) -> None:
    print("Second signatures:")
    # The queue defaults to "pending", so ask for every state before deciding there is none.
    for status in ("pending", "approved", "used", "rejected"):
        if (await api.get("/secretarial/approvals", CS, params={"status": status, "page_size": 1}))["total"] > 0:
            print("  approvals already present - left as they are")
            return
    # Gate waivers on. Left on afterwards, so the queue is live for whoever tests next.
    await api.call("PUT", "/secretarial/approval-settings", PARTNER, json={"require_approval_for": ["compliance.waive"]})
    rows = (await api.get("/secretarial/compliance/items", CS,
                          params={"entity_id": ids["kest"], "fy": FY, "open_only": "true", "page_size": 50}))["items"]
    if len(rows) < 3:
        print("  ! fewer than three open Kestrel obligations; skipping approval history")
        return
    a, b, c = rows[0], rows[1], rows[2]

    async def waive(item: dict, reason: str):
        return await api.call(
            "PATCH", f"/secretarial/compliance/items/{item['id']}", ASSOC,
            expect=(200, 202), json={"status": "waived", "waived_reason": reason},
        )

    # 1. Requested by Neha, approved by Meera, then Neha repeats it once: an approval that was USED.
    held = (await waive(a, "Exemption applies: dormant filing accepted by the ROC")).json()
    await api.post(f"/secretarial/approvals/{held['approval_id']}/decide", PARTNER,
                   {"approve": True, "decision_note": "Reviewed the ROC letter. Fine."})
    await waive(a, "Exemption applies: dormant filing accepted by the ROC")
    # 2. Requested and rejected, with the reason the maker needs.
    rejected = (await waive(b, "Not required this year")).json()
    await api.post(f"/secretarial/approvals/{rejected['approval_id']}/decide", PARTNER,
                   {"approve": False, "decision_note": "Turnover was 31 Cr, so this does apply. File it; do not waive."})
    # 3. Requested and left waiting: what a checker sees when they open the queue.
    await waive(c, "Client says it is not applicable")
    print("  gate ON for 'waive an obligation'; queue holds one used, one rejected, one pending approval")


# --- Step 5: delegation extras -----------------------------------------------------


async def seed_delegation(api: Api) -> list[str]:
    print("Delegation:")
    notes: list[str] = []
    owner = "owner@mangoappliances.com"

    mango_entities = (await api.get("/secretarial/entities", owner, params={"page_size": 200}))["items"]
    exports = next((e for e in mango_entities if e["entity_name"] == "Mango Exports Pvt Ltd"), None)
    if exports is None:
        exports = (
            await api.post(
                "/secretarial/entities", owner,
                {"entity_name": "Mango Exports Pvt Ltd", "kind": "company", "entity_class": "private",
                 "cin": "U51909MH2020PTC340002"},
            )
        ).json()
    print("  Mango has a SECOND entity, Mango Exports, that the practice is NOT granted (scoping demo)")

    firm_invites = await api.get("/secretarial/engagement-invitations", CS, params={"status": "pending", "page_size": 20})
    if not firm_invites["items"]:
        made = (
            await api.post(
                "/secretarial/engagement-invitations", CS,
                {"side": "firm", "scope": "secretarial", "financial_access": "reports_read",
                 "message": "We would like to look after your statutory records."},
            )
        ).json()
        notes.append(f"firm-issued invitation (the practice asks a prospective client): {made['code']}")
    client_invites = await api.get("/secretarial/engagement-invitations", owner, params={"status": "pending", "page_size": 20})
    if not [i for i in client_invites["items"] if i["side"] == "client"]:
        made = (
            await api.post(
                "/secretarial/engagement-invitations", owner,
                {"side": "client", "entity_id": exports["id"], "scope": "secretarial", "financial_access": "none",
                 "message": "Please look after Mango Exports' registers."},
            )
        ).json()
        notes.append(f"client-issued invitation for Mango Exports (Mango invites a firm): {made['code']}")
    return notes


# --- Step 6: client portal ---------------------------------------------------------


async def seed_portal(api: Api, ids: dict[str, str]) -> str:
    made = (
        await api.post(
            "/secretarial/client-portal/users", CS,
            {"entity_id": ids["sunrise"], "email": "accounts@sunrisetextiles.in",
             "full_name": "Sunita Bhatt", "role_label": "Director"},
        )
    ).json()
    return made["link"]


# --- Step 7: sample MCA spreadsheets -----------------------------------------------


def write_samples(directory: Path) -> list[Path]:
    import openpyxl

    directory.mkdir(parents=True, exist_ok=True)

    def book(name: str, sheet: str, headers: list[str], rows: list[list]) -> Path:
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = sheet
        ws.append(headers)
        for row in rows:
            ws.append(row)
        path = directory / name
        wb.save(path)
        return path

    directors = book(
        "mca_director_data_sample.xlsx",
        "Director Data",
        ["DIN", "Director Name", "CIN", "Company Name", "Designation", "Date of Appointment", "Date of Cessation"],
        [
            ["08123401", "Vikram Shah", RIVERDALE[1], RIVERDALE[0], "Director", "12/04/2018", None],
            ["08123402", "Anita Rao", RIVERDALE[1], RIVERDALE[0], "Director", "12/04/2018", None],
            ["08123402", "Anita Rao", KESTREL[1], KESTREL[0], "Director", "03/08/2016", None],
            # A new director the register does not have yet.
            ["08123406", "Meenal Joshi", RIVERDALE[1], RIVERDALE[0], "Additional Director", "01/09/2026", None],
            # A company this practice does not hold: reported, never created.
            ["08123402", "Anita Rao", "U74999DL2015PTC999999", "Somewhere Else Ltd", "Director", "01/01/2015", "31/03/2020"],
        ],
    )
    master = book(
        "mca_company_master_sample.xlsx",
        "Company Master",
        ["CIN", "Company Name", "Date of Incorporation", "Registered Office Address", "Email ID", "Company Class", "Company Status"],
        [
            # Differs from the address typed on the entity, so applying it reports "skipped: email".
            [RIVERDALE[1], RIVERDALE[0], "12/04/2018", "14 Harbour Road, Pune 411001", "cs@riverdalefoods.in", "Private", "Active"],
            [KESTREL[1], KESTREL[0], "03/08/2016", "Plot 7, MIDC, Nashik 422010", "secretarial@kestrelcomponents.in", "Private", "Active"],
        ],
    )
    return [directors, master]


# --- main --------------------------------------------------------------------------


async def main() -> None:
    from app.core.production_guard import refuse_demo_seed  # noqa: PLC0415

    refuse_demo_seed("seed_secretarial_practice")
    await check_prerequisites()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        api = Api(client)
        await seed_people(api)
        ids = await seed_clients(api)
        await seed_tasks(api, ids)
        await seed_approvals(api, ids)
        codes = await seed_delegation(api)
        link = await seed_portal(api, ids)
    samples = write_samples(Path(ARGS.samples_dir))

    # A delegated client lives in another account, so its counts on the roster come from the
    # nightly job. Run it once, so the demo does not open on an honest-but-empty row.
    from app.jobs.secretarial_reminders import refresh_practice_rosters

    refreshed = await refresh_practice_rosters()
    print(f"Nightly roster job run once: {refreshed} delegated client(s) filled in")

    print("\nDone. Sample files for the MCA import:")
    for s in samples:
        print(f"  {s}")
    print("\nClient-portal link for Sunrise Textiles (no login needed; replaces any earlier link):")
    print(f"  {link}")
    if codes:
        print("\nLive one-time codes created by this run (each can be withdrawn in the UI):")
        for line in codes:
            print(f"  {line}")
    print(
        "\nEvery login uses the password Demo!Pass123 except admin@example.com. "
        "See docs/SECRETARIAL_DEMO_AND_TEST_GUIDE.md."
    )


if __name__ == "__main__":
    asyncio.run(main())
