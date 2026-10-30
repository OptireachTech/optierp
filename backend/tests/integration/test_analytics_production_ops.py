"""Integration: production operations reports (schedule, yield, job cards, quality, subcontract, capacity), June 2026.

One combo = 1 cooler (4,000) + 1 stand (500), with a 60-minute 'Assemble' operation on workstation Bench-1 (8 hours a day)."""

import uuid
from datetime import date, datetime, timezone

import pytest

from tests.integration.analytics_helpers import API, run, tenant_session
from tests.integration.conftest import coa_account
from tests.integration.test_manufacturing import make_item, make_warehouse, receive

pytestmark = pytest.mark.asyncio

JUNE = {"from_date": "2026-06-01", "to_date": "2026-06-30"}


async def _setup(ctx):
    client, company, headers = ctx
    wh = await make_warehouse(client, headers, "Main Store")
    cooler = await make_item(client, headers, "COOLER", wh["id"], valuation_rate="4000")
    stand = await make_item(client, headers, "STAND", wh["id"], valuation_rate="500")
    combo = await make_item(client, headers, "AC-COMBO", wh["id"])
    op = (await client.post(f"{API}/registry/operation", json={"operation_name": "Assemble", "default_hour_rate": "600"}, headers=headers)).json()
    ws = (await client.post(f"{API}/registry/workstation",
                            json={"workstation_name": "Bench-1", "hour_rate": "600", "working_hours": "8"}, headers=headers)).json()
    r = await client.post(f"{API}/boms", json={
        "production_item_id": combo["id"], "quantity": "1", "is_default": True, "operating_cost": "0",
        "items": [{"item_id": cooler["id"], "qty": "1"}, {"item_id": stand["id"], "qty": "1"}],
        "operations": [{"operation_id": op["id"], "workstation_id": ws["id"], "time_in_mins": "60", "hour_rate": "600"}]},
        headers=headers)
    assert r.status_code == 201, r.text
    bom = r.json()
    await client.post(f"{API}/boms/{bom['id']}/submit", headers=headers)
    await receive(client, headers, cooler["id"], wh["id"], "50", "4000", "2026-06-01")
    await receive(client, headers, stand["id"], wh["id"], "50", "500", "2026-06-01")
    return client, company, headers, wh, bom, combo


async def _order(ctx_parts, qty, planned_start, planned_end):
    client, company, headers, wh, bom, _combo = ctx_parts
    op_acct = await coa_account(client, company, headers, "Expenses Included In Valuation")
    r = await client.post(f"{API}/work-orders", json={
        "bom_id": bom["id"], "qty": str(qty), "source_warehouse_id": wh["id"], "fg_warehouse_id": wh["id"],
        "operating_cost_account_id": op_acct["id"], "planned_start_date": planned_start, "planned_end_date": planned_end},
        headers=headers)
    assert r.status_code == 201, r.text
    wo = r.json()
    assert (await client.post(f"{API}/work-orders/{wo['id']}/submit", headers=headers)).status_code == 200
    return wo


async def _set(company_id, model, row_id, **values):
    from sqlalchemy import update

    async with tenant_session(company_id) as db:
        await db.execute(update(model).where(model.id == uuid.UUID(row_id)).values(**values))
        await db.commit()


async def test_schedule_adherence(ctx):
    from app.models.manufacturing import WorkOrder

    parts = await _setup(ctx)
    client, company, headers, *_ = parts
    a = await _order(parts, 2, "2026-06-01", "2026-06-10")
    b = await _order(parts, 2, "2026-06-05", "2026-06-15")
    c = await _order(parts, 2, "2026-06-10", "2026-06-20")
    d = await _order(parts, 2, "2026-07-01", "2026-07-31")  # planned end outside the window
    await _set(company["id"], WorkOrder, a["id"], status="Completed", actual_start_date=date(2026, 6, 3), actual_end_date=date(2026, 6, 12))
    await _set(company["id"], WorkOrder, b["id"], status="Completed", actual_start_date=date(2026, 6, 5), actual_end_date=date(2026, 6, 15))

    body = await run(client, headers, "schedule-adherence", as_of="2026-06-30", **JUNE)
    rows = {r["work_order"]: r for r in body["rows"]}
    assert set(rows) == {a["name"], b["name"], c["name"]} and d["name"] not in rows
    assert (rows[a["name"]]["outcome"], rows[a["name"]]["days_late"], rows[a["name"]]["start_delay_days"]) == ("Finished late", 2, 2)
    assert (rows[b["name"]]["outcome"], rows[b["name"]]["days_late"]) == ("Finished on time", 0)
    assert (rows[c["name"]]["outcome"], rows[c["name"]]["days_late"], rows[c["name"]]["actual_end"]) == ("Open and overdue", 10, None)
    assert [r["work_order"] for r in body["rows"]] == [c["name"], a["name"], b["name"]]  # most late first
    t = body["totals"]
    assert (t["work_orders"], t["finished_on_time"], t["finished_late"], t["open_overdue"], float(t["on_time_pct"])) == (3, 1, 1, 1, 50)
    assert float(t["average_days_late"]) == 6  # (2 + 10) ÷ 2
    early = await run(client, headers, "schedule-adherence", as_of="2026-06-15", **JUNE)  # 15 Jun is before C's planned end of 20 Jun
    assert next(r for r in early["rows"] if r["work_order"] == c["name"])["outcome"] == "Open, on schedule"
    assert early["totals"]["open_on_schedule"] == 1 and early["totals"]["open_overdue"] == 0


async def test_material_yield_and_loss(ctx):
    from app.models.manufacturing import WorkOrder, WorkOrderItem

    parts = await _setup(ctx)
    client, company, headers, *_ = parts
    first = await _order(parts, 10, "2026-06-01", "2026-06-10")
    second = await _order(parts, 4, "2026-06-05", "2026-06-12")
    # First: 5 of 10 made; the cooler used 6 (should be 5), the stand 5. Second: all 4 made; cooler 4, stand 3.
    await _set(company["id"], WorkOrder, first["id"], produced_qty=5, actual_end_date=date(2026, 6, 10))
    await _set(company["id"], WorkOrder, second["id"], produced_qty=4, actual_end_date=date(2026, 6, 12))
    for wo, used in ((first, {"COOLER": 6, "STAND": 5}), (second, {"COOLER": 4, "STAND": 3})):
        detail = (await client.get(f"{API}/work-orders/{wo['id']}", headers=headers)).json()
        for line in detail["items"]:
            await _set(company["id"], WorkOrderItem, line["id"], consumed_qty=used[line["item_code"]])

    body = await run(client, headers, "material-yield-loss", **JUNE)
    cooler, stand = body["rows"]  # biggest cost of excess first
    f = lambda row, key: float(row[key])  # noqa: E731
    assert (cooler["item_code"], cooler["orders"], f(cooler, "expected_qty"), f(cooler, "used_qty"), f(cooler, "excess_qty")) == (
        "COOLER", 2, 9, 10, 1)
    assert (f(cooler, "excess_pct"), f(cooler, "excess_value")) == (11.11, 4000)
    assert (f(stand, "expected_qty"), f(stand, "used_qty"), f(stand, "excess_qty"), f(stand, "excess_value")) == (9, 8, -1, -500)
    assert (body["totals"]["materials"], body["totals"]["orders"], float(body["totals"]["cost_of_excess"])) == (2, 2, 3500)
    assert (await run(client, headers, "material-yield-loss", from_date="2026-07-01", to_date="2026-07-31"))["rows"] == []


async def test_job_card_efficiency_and_capacity_utilisation(ctx):
    from app.models.manufacturing import JobCardTimeLog

    parts = await _setup(ctx)
    client, company, headers, *_ = parts
    big = await _order(parts, 10, "2026-06-01", "2026-06-10")     # planned 600 minutes
    small = await _order(parts, 2, "2026-06-01", "2026-06-10")    # planned 120 minutes
    for wo, day, minutes in ((big, 5, 720), (small, 6, 90)):
        card = (await client.get(f"{API}/job-cards", params={"work_order_id": wo["id"]}, headers=headers)).json()["items"][0]
        async with tenant_session(company["id"]) as db:
            db.add(JobCardTimeLog(job_card_id=uuid.UUID(card["id"]), idx=0, from_time=datetime(2026, 6, day, 9, 0, tzinfo=timezone.utc),
                                  to_time=datetime(2026, 6, day, 21, 0, tzinfo=timezone.utc), time_in_mins=minutes, completed_qty=1))
            await db.commit()

    body = await run(client, headers, "job-card-efficiency", **JUNE)
    [row] = body["rows"]
    assert (row["workstation"], row["operation"], row["job_cards"]) == ("Bench-1", "Assemble", 2)
    # Planned 600 + 120 = 720 minutes against 720 + 90 = 810 actual: 88.89% efficient, 90 minutes over.
    assert (float(row["planned_minutes"]), float(row["actual_minutes"]), float(row["minutes_over"]), float(row["efficiency_pct"])) == (
        720, 810, 90, 88.89)
    assert float(body["totals"]["efficiency_pct"]) == 88.89
    assert (await run(client, headers, "job-card-efficiency", from_date="2026-07-01", to_date="2026-07-31"))["rows"] == []

    # Bench-1 ran 13.5 of 240 available hours in June (8 hours × 30 days); in May it ran none.
    capacity = await run(client, headers, "capacity-utilisation", from_date="2026-05-01", to_date="2026-06-30")
    may, june = capacity["rows"]
    assert (may["month"], float(may["booked_hours"]), float(may["available_hours"]), float(may["utilisation_pct"])) == ("2026-05-01", 0, 248, 0)
    assert (june["workstation"], float(june["booked_hours"]), float(june["available_hours"]), float(june["idle_hours"]),
            float(june["utilisation_pct"])) == ("Bench-1", 13.5, 240, 226.5, 5.63)
    assert (capacity["totals"]["workstations"], float(capacity["totals"]["hours_worked"]), float(capacity["totals"]["hours_available"])) == (1, 13.5, 488)


async def test_quality_inspection_summary(ctx):
    parts = await _setup(ctx)
    client, _company, headers, _wh, _bom, combo = parts
    wo = await _order(parts, 2, "2026-06-01", "2026-06-10")
    for day, qty, verdict in (("2026-06-02", 10, "accept"), ("2026-06-03", 10, "accept"), ("2026-06-09", 5, "reject"),
                              ("2026-07-02", 4, "accept")):
        r = await client.post(f"{API}/quality-inspections", json={
            "reference_type": "Work Order", "reference_id": wo["id"], "item_id": combo["id"], "qty": str(qty), "inspection_date": day}, headers=headers)
        assert r.status_code == 201, r.text
        assert (await client.post(f"{API}/quality-inspections/{r.json()['id']}/{verdict}", headers=headers)).status_code == 200

    body = await run(client, headers, "quality-inspection-summary", **JUNE)
    [row] = body["rows"]
    assert (row["name"], row["inspections"], row["accepted"], row["rejected"], float(row["pass_rate_pct"])) == ("AC-COMBO", 3, 2, 1, 66.67)
    assert (float(row["qty_inspected"]), float(row["qty_rejected"]), float(row["reject_qty_pct"])) == (25, 5, 20)
    by_type = await run(client, headers, "quality-inspection-summary", group_by="document_type", **JUNE)
    assert by_type["rows"][0]["name"] == "Work Order"
    both = await run(client, headers, "quality-inspection-summary", group_by="month", from_date="2026-06-01", to_date="2026-07-31")
    assert [(r["name"], r["inspections"]) for r in both["rows"]] == [("2026-06", 3), ("2026-07", 1)]
    assert both["totals"]["inspections"] == 4


async def test_subcontract_tracking(ctx):
    parts = await _setup(ctx)
    client, company, headers, wh, bom, _combo = parts
    supplier_wh = await make_warehouse(client, headers, "Job Work")
    op_acct = await coa_account(client, company, headers, "Expenses Included In Valuation")
    vendor = (await client.post(f"{API}/suppliers", json={"supplier_name": "JobWork Co"}, headers=headers)).json()

    async def job(qty, day, cost):
        r = await client.post(f"{API}/subcontract-jobs", json={
            "bom_id": bom["id"], "supplier_id": vendor["id"], "qty": str(qty), "posting_date": day, "source_warehouse_id": wh["id"],
            "supplier_warehouse_id": supplier_wh["id"], "fg_warehouse_id": wh["id"], "service_cost": str(cost),
            "service_cost_account_id": op_acct["id"]}, headers=headers)
        assert r.status_code == 201, r.text
        assert (await client.post(f"{API}/subcontract-jobs/{r.json()['id']}/submit", headers=headers)).status_code == 200
        return r.json()

    done = await job(2, "2026-06-01", 200)
    open_one = await job(4, "2026-06-10", 400)
    for j, qty in ((done, 2), (open_one, 4)):
        s = await client.post(f"{API}/subcontract-jobs/{j['id']}/send", json={"qty": str(qty), "posting_date": "2026-06-11"}, headers=headers)
        assert s.status_code == 200, s.text
    assert (await client.post(f"{API}/subcontract-jobs/{done['id']}/receive", json={"qty": "2", "posting_date": "2026-06-14"}, headers=headers)).status_code == 200
    assert (await client.post(f"{API}/subcontract-jobs/{open_one['id']}/receive", json={"qty": "1", "posting_date": "2026-06-15"}, headers=headers)).status_code == 200

    body = await run(client, headers, "subcontract-tracking", as_of="2026-06-30", **JUNE)
    first, second = body["rows"]  # outstanding first
    assert (first["job_no"], float(first["qty"]), float(first["received_qty"]), float(first["pending_qty"]), first["age_days"]) == (
        open_one["name"], 4, 1, 3, 20)
    assert (float(first["with_vendor_qty"]), float(first["service_cost"]), first["supplier"], first["item"]) == (3, 400, "JobWork Co", "AC-COMBO")
    assert (second["job_no"], float(second["pending_qty"]), second["age_days"], second["status"]) == (done["name"], 0, None, "Completed")
    t = body["totals"]
    assert (t["jobs"], t["open_jobs"], float(t["service_cost"]), t["oldest_open_days"]) == (2, 1, 600, 20)
    only = await run(client, headers, "subcontract-tracking", only_open="true", as_of="2026-06-30", **JUNE)
    assert [r["job_no"] for r in only["rows"]] == [open_one["name"]]


async def test_production_ops_empty_and_validation(ctx):
    client, _company, headers = ctx
    for report in ("schedule-adherence", "material-yield-loss", "job-card-efficiency", "quality-inspection-summary", "subcontract-tracking"):
        assert (await run(client, headers, report, **JUNE))["rows"] == [], report
        r = await client.get(f"{API}/analytics/reports/{report}", params={"from_date": "2026-07-01", "to_date": "2026-06-01"}, headers=headers)
        assert r.status_code == 422, report
    assert (await run(client, headers, "capacity-utilisation", **JUNE))["rows"] == []
    for report, params in (("material-yield-loss", {"top_n": "0"}), ("quality-inspection-summary", {"group_by": "weather"})):
        r = await client.get(f"{API}/analytics/reports/{report}", params=params, headers=headers)
        assert r.status_code == 422, report
