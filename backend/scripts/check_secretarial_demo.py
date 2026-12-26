"""Is the Secretarial demo data intact? Run this before a demo, or after anything odd.

Logs in as each demo user, through the real API, and checks the state the test guide starts
from. Read-only: it changes nothing. Exit code 0 means every check passed.

    python -m scripts.check_secretarial_demo

Uses the application role from backend/.env, exactly as the running app does, so it also proves
the data is visible under row-level security -- not just present in the tables.
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from httpx import ASGITransport, AsyncClient  # noqa: E402

if os.environ.get("CHECK_DATABASE_URL"):
    os.environ["DATABASE_URL"] = os.environ["CHECK_DATABASE_URL"]

from app.main import app  # noqa: E402

API = "/api/v1"
PW = "Demo!Pass123"

USERS = [
    "cs@optireachsecretarial.com",
    "partner@optireachsecretarial.com",
    "associate@optireachsecretarial.com",
    "owner@mangoappliances.com",
    "owner@riverdalefoods.in",
    "owner@kestrelcomponents.in",
    "owner@sunrisetextiles.in",
]

_results: list[tuple[bool, str]] = []


def check(ok: bool, label: str, detail: str = "") -> None:
    _results.append((ok, label))
    print(f"  [{'ok' if ok else 'FAIL'}] {label}" + (f"  ({detail})" if detail and not ok else ""))


async def main() -> int:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        tokens: dict[str, dict] = {}
        ids: dict[str, str] = {}

        async def get(path, who, **kw):
            return await c.get(f"{API}{path}", headers=tokens[who], **kw)

        print("Logins")
        for email in USERS:
            r = await c.post(f"{API}/auth/login", json={"email": email, "password": PW})
            ok = r.status_code == 200
            check(ok, email, r.text[:80])
            if ok:
                tokens[email] = {"Authorization": f"Bearer {r.json()['access_token']}"}
                ids[email] = r.json()["company_id"]
        if len(tokens) < len(USERS):
            print("\nCannot continue: some logins failed. Run the seed scripts (see the test guide).")
            return 1

        cs = "cs@optireachsecretarial.com"
        print("\nPractice roster (cs@)")
        roster = (await get("/secretarial/practice/clients", cs, params={"page_size": 100})).json()["items"]
        by_name = {r["entity_name"]: r for r in roster}
        for name, rel in (
            ("Riverdale Foods Pvt Ltd", "managed"),
            ("Kestrel Components Pvt Ltd", "managed"),
            ("Sunrise Textiles Pvt Ltd", "managed"),
            ("Mehta Advisory LLP", "managed"),
        ):
            check(by_name.get(name, {}).get("relationship_type") == rel, f"{name} is {rel}")
        check(
            any(r["relationship_type"] == "delegated" for r in roster),
            "a delegated client (Mango) is on the roster",
        )

        print("\nWork board")
        counts = (await get("/secretarial/tasks/counts", cs)).json()
        for status in ("open", "in_progress", "blocked", "done"):
            check(counts.get(status, 0) >= 1, f"at least one task {status}", str(counts))

        print("\nSecond signatures")
        # The queue defaults to what is waiting, so each state is asked for by name.
        by_status: dict[str, list[dict]] = {}
        for status in ("pending", "used", "rejected"):
            by_status[status] = (
                await get("/secretarial/approvals", cs, params={"status": status, "page_size": 100})
            ).json()["items"]
            check(bool(by_status[status]), f"an approval is {status}")
        assoc = "associate@optireachsecretarial.com"
        pending = next(iter(by_status["pending"]), None)
        if pending:
            r = await c.post(
                f"{API}/secretarial/approvals/{pending['id']}/decide",
                json={"approve": True},
                headers=tokens[assoc],
            )
            check(r.status_code == 403, "an associate cannot approve", f"got {r.status_code}")

        print("\nKestrel / Riverdale calendars")
        for name, expect_flag in (("Kestrel Components Pvt Ltd", False), ("Riverdale Foods Pvt Ltd", True)):
            items = (
                await get(
                    "/secretarial/compliance/items",
                    cs,
                    params={"entity_id": by_name[name]["entity_id"], "fy": "2025-26", "page_size": 100},
                )
            ).json()["items"]
            csr = next((i for i in items if i["rule_code"].startswith("CSR")), None)
            flagged = bool(csr and "could not be decided" in (csr.get("notes") or ""))
            check(bool(items), f"{name}: calendar generated ({len(items)} rows)")
            check(csr is not None and flagged == expect_flag,
                  f"{name}: CSR row {'flagged as undecidable' if expect_flag else 'decided from its figures'}")

        print("\nDelegation")
        mango = "owner@mangoappliances.com"
        mango_entities = (await get("/secretarial/entities", mango, params={"page_size": 50})).json()["items"]
        check(
            "Mango Exports Pvt Ltd" in {e["entity_name"] for e in mango_entities},
            "Mango owns a second entity, Mango Exports",
        )
        sw = await c.post(f"{API}/auth/switch-company", json={"company_id": ids[mango]}, headers=tokens[cs])
        if sw.status_code == 200:
            delegate = {"Authorization": f"Bearer {sw.json()['access_token']}"}
            seen_entities = (await c.get(f"{API}/secretarial/entities", headers=delegate, params={"page_size": 50})).json()["items"]
            names = {e["entity_name"] for e in seen_entities}
            check(len(seen_entities) == 1 and "Mango Exports Pvt Ltd" not in names,
                  "the practice, inside Mango, sees only the one entity it was granted", str(names))
        else:
            check(False, "the practice can switch into Mango", str(sw.status_code))
        firm_inv = (await get("/secretarial/engagement-invitations", cs, params={"status": "pending"})).json()["items"]
        check(bool(firm_inv), "a live firm-issued invitation exists")
        client_inv = (await get("/secretarial/engagement-invitations", mango, params={"status": "pending"})).json()["items"]
        check(bool(client_inv), "a live client-issued invitation exists")

        print("\nMango's shares in demat (Rule 9B)")
        appliances = next(
            (e for e in mango_entities if e["entity_name"].startswith("Mango Appliances")), None
        )
        if appliances is None:
            check(False, "Mango Appliances is on Mango's own account")
        else:
            eid = appliances["id"]
            table = (await get("/secretarial/capital/cap-table", mango, params={"entity_id": eid})).json()
            holdings = {
                r["holder_name"]: (float(r["shares"]), float(r["demat_shares"] or 0)) for r in table.get("rows", [])
            }
            check(
                table.get("source") == "members"
                and holdings == {"Priya Sharma": (66000, 66000), "Rahul Mehta": (54000, 54000)},
                "the cap table is the register of members: 66,000 and 54,000, all in demat",
                f"{table.get('source')} {holdings}",
            )
            live = (
                await get("/secretarial/capital/certificates", mango, params={"entity_id": eid, "status": "issued"})
            ).json()["total"]
            check(live == 0, "no certificate is live: each was dematerialised in June 2025", f"{live} live")
            transfers = (await get("/secretarial/capital/transfers", mango, params={"entity_id": eid})).json()["items"]
            check(
                any(t["mode"] == "demat" and t["status"] == "issued_posted" and not t["issued_certificate_id"]
                    for t in transfers),
                "the 2026 transfer was made in demat, with no SH-4 and no certificate",
                str([(t["instrument_label"], t["status"]) for t in transfers]),
            )

        print("\nHand-over readiness")
        offers = (await get("/secretarial/transfer-offers", cs)).json()["items"]
        check(not [o for o in offers if o["status"] == "pending"], "no hand-over offer is open yet (a fresh start)")
        sunrise = "owner@sunrisetextiles.in"
        theirs = (await get("/secretarial/entities", sunrise, params={"page_size": 50})).json()["items"]
        check(any(e.get("cin") for e in theirs), "Sunrise's own account holds an entity with a CIN (clash demo)")
        for who in ("owner@riverdalefoods.in", "owner@kestrelcomponents.in"):
            mine = (await get("/secretarial/entities", who, params={"page_size": 50})).json()["total"]
            check(mine <= 1, f"{who} starts with no client entity", f"has {mine}")

    failed = [label for ok, label in _results if not ok]
    print(f"\n{len(_results) - len(failed)} of {len(_results)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
