"""Integration: Work-in-Progress Valuation, with hand-computed numbers (one combo = 1 cooler at 4,000 + 1 stand at 500)."""

from datetime import date

import pytest

from tests.integration.analytics_helpers import API, run
from tests.integration.conftest import coa_account
from tests.integration.test_manufacturing import _combo_bom, make_warehouse, receive

pytestmark = pytest.mark.asyncio

AS_OF = "2026-06-30"


async def _order(client, company, headers, bom, store, qty, start, *, wip=None):
    op_acct = await coa_account(client, company, headers, "Expenses Included In Valuation")
    body = {"bom_id": bom["id"], "qty": qty, "source_warehouse_id": store["id"], "fg_warehouse_id": store["id"],
            "operating_cost_account_id": op_acct["id"], "planned_start_date": start}
    if wip:
        body.update(wip_warehouse_id=wip["id"], skip_transfer=False)
    r = await client.post(f"{API}/work-orders", json=body, headers=headers)
    assert r.status_code == 201, r.text
    wo = r.json()
    assert (await client.post(f"{API}/work-orders/{wo['id']}/submit", headers=headers)).status_code == 200
    return wo


async def _post(client, headers, wo, action, qty, on):
    r = await client.post(f"{API}/work-orders/{wo['id']}/{action}", json={"qty": qty, "posting_date": on}, headers=headers)
    assert r.status_code == 200, r.text


async def _setup(ctx):
    client, company, headers = ctx
    store, wip = await make_warehouse(client, headers, "Main Store"), await make_warehouse(client, headers, "Shop Floor")
    cooler, stand, _combo, bom = await _combo_bom(client, headers, store)
    await client.post(f"{API}/boms/{bom['id']}/submit", headers=headers)
    await receive(client, headers, cooler["id"], store["id"], "20", "4000", "2026-06-01")
    await receive(client, headers, stand["id"], store["id"], "20", "500", "2026-06-01")
    return client, company, headers, store, wip, bom


async def _book(ctx):
    """A: 10 units via a WIP warehouse, all materials moved (45,000), 4 finished -> 18,000 moved into finished goods.
    B: 6 units straight from stock, 2 sets consumed mid-process (9,000).
    C: 2 units, finished completely -> nothing left in progress.
    D: 3 units via WIP, materials moved (13,500), then the transfer is the only activity."""
    client, company, headers, store, wip, bom = await _setup(ctx)
    a = await _order(client, company, headers, bom, store, "10", "2026-06-02", wip=wip)
    await _post(client, headers, a, "transfer", "10", "2026-06-03")
    await _post(client, headers, a, "finish", "4", "2026-06-10")
    b = await _order(client, company, headers, bom, store, "6", "2026-06-05")
    await _post(client, headers, b, "consume", "2", "2026-06-06")
    c = await _order(client, company, headers, bom, store, "2", "2026-06-07")
    await _post(client, headers, c, "finish", "2", "2026-06-08")
    d = await _order(client, company, headers, bom, store, "3", "2026-06-20", wip=wip)
    await _post(client, headers, d, "transfer", "3", "2026-06-21")
    return client, headers, a, b, c, d


async def test_unfinished_orders_hold_the_cost_of_materials_issued_to_them(ctx):
    client, headers, a, b, c, d = await _book(ctx)
    body = await run(client, headers, "wip-valuation", as_of=AS_OF)

    rows = {r["work_order"]: r for r in body["rows"]}
    assert set(rows) == {a["name"], b["name"], d["name"]}  # C is complete
    ra, rb, rd = rows[a["name"]], rows[b["name"]], rows[d["name"]]
    assert (float(ra["materials_issued"]), float(ra["converted_to_finished"]), float(ra["wip_value"])) == (45000, 18000, 27000)
    assert (ra["method"], float(ra["produced_qty"]), float(ra["percent_complete"])) == ("Via WIP warehouse", 4, 40)
    assert (float(rb["materials_issued"]), float(rb["wip_value"]), rb["method"]) == (9000, 9000, "Consumed from stock")
    assert (float(rd["materials_issued"]), float(rd["wip_value"])) == (13500, 13500)
    assert [r["work_order"] for r in body["rows"]] == [a["name"], rd["work_order"], b["name"]]  # biggest first
    t = body["totals"]
    assert (t["open_orders"], float(t["work_in_progress"])) == (3, 49500)
    assert ra["item"] == "AC-COMBO" and ra["days_open"] == (date.fromisoformat(AS_OF) - date.fromisoformat(ra["started"])).days
    assert t["oldest_days"] == max(r["days_open"] for r in body["rows"])


async def test_an_earlier_date_replays_the_ledger(ctx):
    client, headers, a, b, _c, _d = await _book(ctx)
    # On 8 June: A has all its materials in WIP (45,000, nothing converted yet) and B has consumed 9,000; D does not exist.
    early = await run(client, headers, "wip-valuation", as_of="2026-06-08")
    rows = {r["work_order"]: float(r["wip_value"]) for r in early["rows"]}
    assert rows == {a["name"]: 45000, b["name"]: 9000}
    assert float(early["totals"]["work_in_progress"]) == 54000
    before = await run(client, headers, "wip-valuation", as_of="2026-06-02")
    assert before["rows"] == []


async def test_no_work_orders(ctx):
    client, _company, headers = ctx
    body = await run(client, headers, "wip-valuation", as_of=AS_OF)
    assert body["rows"] == [] and float(body["totals"]["work_in_progress"]) == 0 and body["totals"]["oldest_days"] is None
