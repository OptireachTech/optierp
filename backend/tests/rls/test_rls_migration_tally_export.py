"""A real-shaped TallyPrime export (Master.xml + Transactions.xml), imported under RLS.

The files come from ``scripts/gen_tally_export_xml.py``: one retailer's year, written the
way Tally's own Export menu writes it (UTF-16, ``&#4;`` escapes, reserved groups, opening
bills on party ledgers, opening stock per godown, a cancelled voucher). They are what the
Tally import demo (docs/TALLY_EXPORT_IMPORT_DEMO_GUIDE.md) hands to a tester, so this
checks the demo as the tester will run it: the business's accountant uploads masters
first with the opening date, then the transactions, and ties the trial balance out.

Skipped when the files have not been generated (they are not committed).
"""
# ruff: noqa: F811 -- pytest fixtures are imported by name

import base64
import uuid
from pathlib import Path

import pytest

from tests.rls.test_rls_migration_samples import IMPORTS, _gl, _records
from tests.rls.test_rls_organisations import API, _add_member, _signup, app_client  # noqa: F401

pytestmark = pytest.mark.asyncio

PACK = Path(__file__).resolve().parents[3] / "docs" / "demo-data" / "tally-export-bharat-retail"
needs_pack = pytest.mark.skipif(
    not (PACK / "Transactions.xml").exists(),
    reason="run backend/scripts/gen_tally_export_xml.py first",
)


async def _run(client, headers, path: Path, **body) -> dict:
    import asyncio

    from app.services.migration import background

    resp = await client.post(IMPORTS, headers=headers, json={
        "file_name": path.name, "title": path.name,
        "content_base64": base64.b64encode(path.read_bytes()).decode("ascii"), **body})
    assert resp.status_code == 201, resp.text
    imp = resp.json()
    assert (await client.post(f"{IMPORTS}/{imp['id']}/automap", headers=headers)).status_code == 200
    assert (await client.post(f"{IMPORTS}/{imp['id']}/run", headers=headers)).status_code == 202
    loop = asyncio.get_running_loop()
    deadline = loop.time() + 900
    while (await client.get(f"{IMPORTS}/{imp['id']}/status", headers=headers)).json()["is_running"]:
        assert loop.time() < deadline, "the import never finished"
        await asyncio.sleep(1)
    while background.active_run_count():
        await asyncio.sleep(0.1)
    return (await client.get(f"{IMPORTS}/{imp['id']}/summary", headers=headers)).json()


@needs_pack
async def test_the_tally_export_imports_cleanly_and_ties_out(app_client):
    client = app_client
    owner, tok = await _signup(client, "business", "Bharat Retail Pvt Ltd", "owner@bharat-check.in",
                               source_system="tally", gstin="27AABCB1234K1Z5", constitution="company",
                               services=["books", "gst"])
    _uid, accountant = await _add_member(client, owner, "accounts@bharat-check.in", "accountant")

    masters = await _run(client, accountant, PACK / "Master.xml", opening_date="2025-04-01")
    session = masters["session"]
    failed = {e["entity_key"]: e["failed"] for e in masters["entities"] if e["failed"]}
    print("\nMASTERS", session["status"], {e["entity_key"]: (e["created"], e["total"]) for e in masters["entities"]})
    errors = await _records(client, accountant, session["id"], status="Error")
    for r in errors[:15]:
        print("  ERR", r.get("entity_key"), r.get("source_name"), [m["message"] for m in r.get("messages") or []])
    assert failed == {}, failed

    vouchers = await _run(client, accountant, PACK / "Transactions.xml")
    session = vouchers["session"]
    print("VOUCHERS", session["status"], {e["entity_key"]: (e["created"], e["skipped"] if "skipped" in e else None,
                                                             e["failed"], e["total"]) for e in vouchers["entities"]})
    errors = await _records(client, accountant, session["id"], status="Error")
    seen: dict[str, int] = {}
    for r in errors:
        for m in r.get("messages") or []:
            seen[m["message"][:160]] = seen.get(m["message"][:160], 0) + 1
    for msg, n in sorted(seen.items(), key=lambda kv: -kv[1])[:20]:
        print(f"  ERR x{n}: {msg}")
    warned: dict[str, int] = {}
    for r in await _records(client, accountant, session["id"]):
        for m in r.get("messages") or []:
            if m.get("level") == "warning":
                key = m["message"][:90]
                warned[key] = warned.get(key, 0) + 1
    for msg, n in sorted(warned.items(), key=lambda kv: -kv[1])[:12]:
        print(f"  WARN x{n}: {msg}")
    failed = {e["entity_key"]: e["failed"] for e in vouchers["entities"] if e["failed"]}
    assert failed == {}, failed

    dr, cr, _ = await _gl(tok["company_id"])
    assert dr > 0 and abs(dr - cr) < 0.01

    # The tie-out a tester runs next, against the trial balance Tally printed.
    me = (await client.get(f"{API}/organisation/getting-started", headers=owner)).json()
    resp = await client.post(f"{API}/practice/clients/{me['id']}/tie-outs", headers=accountant, json={
        "as_of_date": "2026-03-31", "file_name": "Trial Balance.xlsx",
        "content_base64": base64.b64encode((PACK / "Trial Balance.xlsx").read_bytes()).decode("ascii")})
    assert resp.status_code == 201, resp.text
    tie = resp.json()
    print("TIE-OUT", tie["summary"])
    unmatched = [r for r in tie["rows"] if r["status"] != "matched"]
    for row in unmatched:
        print("  ", row["status"], row.get("source_name"), row.get("source_balance"),
              row.get("account_name"), row.get("optierp_balance"), row.get("difference"))
    # Every ledger ties out. What is left is the one difference a CA expects: Tally's
    # trial balance shows the *opening* stock, the books here carry stock on hand.
    assert {(r["status"], r.get("source_name") or r.get("account_name")) for r in unmatched} == {
        ("only_in_source", "Opening Stock"), ("only_in_optierp", "Stock In Hand")}
    # Opening stock and opening balances cancel in Temporary Opening; Tally's Round Off
    # is the company's round-off account, not a second, empty one.
    rows = {r.get("source_name"): r for r in tie["rows"]}
    assert rows["Round Off"]["status"] == "matched"
    assert uuid.UUID(me["id"])
