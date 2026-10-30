"""Production operations reports: G2 Schedule Adherence, G3 Material Yield / Loss, G4 Job Card Efficiency,
G5 Quality Inspection Summary, G6 Subcontract Tracking and G8 Capacity Utilisation.

All read the manufacturing documents as they stand: work orders and their operations, job cards and their time logs,
quality inspections and subcontract jobs.
"""

import calendar
import uuid
from collections import defaultdict
from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.exceptions import ValidationError
from app.models.base import DOCSTATUS_SUBMITTED
from app.models.buying import Supplier
from app.models.manufacturing import (
    JobCard, JobCardTimeLog, Operation, SubcontractJob, Workstation, WorkOrder, WorkOrderOperation,
)
from app.models.quality import QualityInspection
from app.models.stock import Item
from app.schemas.report_envelope import ChartHint, Column, DrillLink, ReportResult
from app.services.reports import common
from app.services.reports.common import ZERO, money
from app.services.reports.registry import Param, register_report

_DUST = Decimal("0.005")
HUNDRED = Decimal(100)


def _round(value: Decimal | None) -> Decimal | None:
    return None if value is None else money(value)


def _period(from_date: date | None, to_date: date | None) -> tuple[date, date]:
    to_date = to_date or date.today()
    from_date = from_date or common.indian_fy(to_date).from_date
    if from_date > to_date:
        raise ValidationError("from_date must be on or before to_date")
    return from_date, to_date


# --- G2 Schedule Adherence -------------------------------------------------------------------


@register_report(
    id="schedule-adherence",
    title="Production Schedule Adherence",
    description="Work orders against their planned dates: which finished on time, which finished late and by how much, and "
    "which are still open past their planned end.",
    category="Profitability",
    permission=("Work Order", "report"),
    params=(
        Param("from_date", "Planned end from", "date"),
        Param("to_date", "Planned end to", "date"),
        Param("as_of", "As on (for open orders)", "date"),
    ),
)
async def schedule_adherence(
    db: AsyncSession, company_id: uuid.UUID, *, from_date: date | None = None, to_date: date | None = None,
    as_of: date | None = None,
) -> ReportResult:
    from_date, to_date = _period(from_date, to_date)
    as_of = as_of or date.today()
    orders = (
        await db.execute(
            select(WorkOrder).where(
                WorkOrder.company_id == company_id, WorkOrder.docstatus == DOCSTATUS_SUBMITTED,
                WorkOrder.planned_end_date >= from_date, WorkOrder.planned_end_date <= to_date,
            ).order_by(WorkOrder.planned_end_date, WorkOrder.name)
        )
    ).scalars().all()
    rows, counts = [], defaultdict(int)
    late_days = []
    for wo in orders:
        finished = wo.actual_end_date if wo.status == "Completed" else None
        if finished is not None:
            delay = (finished - wo.planned_end_date).days
            outcome = "Finished late" if delay > 0 else "Finished on time"
        elif wo.status == "Cancelled":
            continue
        else:
            delay = (as_of - wo.planned_end_date).days
            outcome = "Open and overdue" if delay > 0 else "Open, on schedule"
        counts[outcome] += 1
        if delay > 0:
            late_days.append(delay)
        start_delay = None if wo.actual_start_date is None or wo.planned_start_date is None \
            else (wo.actual_start_date - wo.planned_start_date).days
        rows.append(
            {
                "work_order_id": str(wo.id), "work_order": wo.name, "item": wo.production_item_name, "status": wo.status,
                "planned_start": wo.planned_start_date, "actual_start": wo.actual_start_date,
                "planned_end": wo.planned_end_date, "actual_end": finished, "start_delay_days": start_delay,
                "days_late": max(delay, 0), "outcome": outcome,
            }
        )
    rows.sort(key=lambda r: (-r["days_late"], r["planned_end"], r["work_order"]))
    finished_total = counts["Finished on time"] + counts["Finished late"]
    return ReportResult(
        id="schedule-adherence",
        title="Production Schedule Adherence",
        from_date=from_date,
        to_date=to_date,
        as_of=as_of,
        columns=[
            Column(key="work_order", label="Work Order"),
            Column(key="item", label="Item"),
            Column(key="status", label="Status"),
            Column(key="planned_start", label="Planned start", type="date"),
            Column(key="actual_start", label="Actual start", type="date"),
            Column(key="start_delay_days", label="Start delay (days)", type="int"),
            Column(key="planned_end", label="Planned end", type="date"),
            Column(key="actual_end", label="Actual end", type="date"),
            Column(key="days_late", label="Days late", type="int"),
            Column(key="outcome", label="Outcome"),
        ],
        rows=rows,
        totals={
            "work_orders": len(rows), "finished_on_time": counts["Finished on time"], "finished_late": counts["Finished late"],
            "open_overdue": counts["Open and overdue"], "open_on_schedule": counts["Open, on schedule"],
            "on_time_pct": _round(common.pct(Decimal(counts["Finished on time"]), Decimal(finished_total))),
            "average_days_late": _round(Decimal(sum(late_days)) / len(late_days)) if late_days else None,
        },
        total_types={"work_orders": "int", "finished_on_time": "int", "finished_late": "int", "open_overdue": "int",
                     "open_on_schedule": "int", "on_time_pct": "percent", "average_days_late": "qty"},
        notes=[
            "Covers submitted work orders whose planned end date falls in the period. A completed order is on time if its actual "
            "end date is on or before the planned end; an open order is overdue once the 'as on' date passes its planned end.",
            "Days late = actual end (or the 'as on' date for an open order) minus planned end, shown only when positive. "
            "Start delay = actual start minus planned start. Cancelled orders are left out; orders with no planned end date are not tested.",
            "On time % = orders finished on time ÷ orders finished. Most overdue first.",
        ],
        drill=[DrillLink(label="Work Order", doctype="Work Order", id_key="work_order_id")],
    )


# --- G3 Material Yield / Loss ----------------------------------------------------------------


@register_report(
    id="material-yield-loss",
    title="Material Yield & Loss",
    description="For each raw material: what the recipe says the orders should have used for what they produced, what was "
    "actually consumed, and the cost of the excess.",
    category="Profitability",
    permission=("Work Order", "report"),
    params=(
        Param("from_date", "From", "date"),
        Param("to_date", "To", "date"),
        Param("top_n", "Show top", "int", default=50),
    ),
)
async def material_yield_loss(
    db: AsyncSession, company_id: uuid.UUID, *, from_date: date | None = None, to_date: date | None = None, top_n: int = 50,
) -> ReportResult:
    from_date, to_date = _period(from_date, to_date)
    if top_n < 1:
        raise ValidationError("top_n must be at least 1")
    when = func.coalesce(WorkOrder.actual_end_date, WorkOrder.actual_start_date, WorkOrder.planned_end_date, WorkOrder.planned_start_date)
    orders = (
        await db.execute(
            select(WorkOrder).options(selectinload(WorkOrder.items)).where(
                WorkOrder.company_id == company_id, WorkOrder.docstatus == DOCSTATUS_SUBMITTED, WorkOrder.produced_qty > 0,
                when >= from_date, when <= to_date,
            )
        )
    ).scalars().all()
    groups: dict[str, dict] = defaultdict(
        lambda: {"name": "", "orders": set(), "expected": ZERO, "used": ZERO, "excess_value": ZERO}
    )
    for wo in orders:
        share = Decimal(wo.produced_qty) / Decimal(wo.qty)
        for line in wo.items:
            expected = Decimal(line.required_qty) * share
            used = Decimal(line.consumed_qty)
            g = groups[line.item_code or str(line.item_id)]
            g["name"] = line.item_name or line.item_code
            g["orders"].add(wo.id)
            g["expected"] += expected
            g["used"] += used
            g["excess_value"] += (used - expected) * Decimal(line.rate)
    rows = [
        {
            "item_code": code, "item_name": g["name"], "orders": len(g["orders"]), "expected_qty": g["expected"],
            "used_qty": g["used"], "excess_qty": g["used"] - g["expected"],
            "excess_pct": _round(common.pct(g["used"] - g["expected"], g["expected"])), "excess_value": money(g["excess_value"]),
        }
        for code, g in groups.items()
    ]
    rows.sort(key=lambda r: (-r["excess_value"], r["item_code"]))
    total = sum((g["excess_value"] for g in groups.values()), ZERO)
    return ReportResult(
        id="material-yield-loss",
        title="Material Yield & Loss",
        from_date=from_date,
        to_date=to_date,
        filters={"top_n": top_n},
        columns=[
            Column(key="item_code", label="Code"),
            Column(key="item_name", label="Material"),
            Column(key="orders", label="Work orders", type="int"),
            Column(key="expected_qty", label="Should have used", type="qty"),
            Column(key="used_qty", label="Actually used", type="qty"),
            Column(key="excess_qty", label="Excess (loss)", type="qty"),
            Column(key="excess_pct", label="Excess %", type="percent"),
            Column(key="excess_value", label="Cost of excess", type="money"),
        ],
        rows=rows[:top_n],
        totals={"materials": len(rows), "orders": len(orders), "cost_of_excess": money(total)},
        total_types={"materials": "int", "orders": "int"},
        notes=[
            "Covers submitted work orders with some output, dated by their actual end, actual start or planned dates in "
            "that order of preference. Should have used = the recipe quantity on the work order × (quantity produced ÷ quantity ordered); "
            "actually used = the quantity consumed so far.",
            "Excess = used minus should-have-used (negative when less was used), costed at the rate on the work order line. "
            "An order not yet finished may simply not have consumed all its materials yet, which shows as a saving.",
            "Scrap and by-product output is not recorded separately, so this cannot show scrap value; the production cost "
            "variance report splits the same difference into usage and price.",
            *([f"Showing the top {top_n} of {len(rows)} materials by cost of excess."] if len(rows) > top_n else []),
        ],
        chart=ChartHint(kind="bar", x="item_name", y=["excess_value"]),
    )


# --- G4 Job Card Efficiency ------------------------------------------------------------------


@register_report(
    id="job-card-efficiency",
    title="Job Card Efficiency",
    description="Time planned for each operation against the time job cards actually took, by workstation and operation.",
    category="Profitability",
    permission=("Work Order", "report"),
    params=(Param("from_date", "From", "date"), Param("to_date", "To", "date")),
)
async def job_card_efficiency(
    db: AsyncSession, company_id: uuid.UUID, *, from_date: date | None = None, to_date: date | None = None
) -> ReportResult:
    from_date, to_date = _period(from_date, to_date)
    started = func.min(func.date(JobCardTimeLog.from_time))
    found = (
        await db.execute(
            select(JobCard.id, Workstation.workstation_name, Operation.operation_name, JobCard.for_quantity,
                   JobCard.total_completed_qty, WorkOrder.qty, WorkOrderOperation.time_in_mins, started,
                   func.coalesce(func.sum(JobCardTimeLog.time_in_mins), 0))
            .select_from(JobCard)
            .join(JobCardTimeLog, JobCardTimeLog.job_card_id == JobCard.id)
            .join(WorkOrder, WorkOrder.id == JobCard.work_order_id)
            .join(WorkOrderOperation, WorkOrderOperation.id == JobCard.work_order_operation_id)
            .join(Operation, Operation.id == JobCard.operation_id)
            .outerjoin(Workstation, Workstation.id == JobCard.workstation_id)
            .where(JobCard.company_id == company_id)
            .group_by(JobCard.id, Workstation.workstation_name, Operation.operation_name, JobCard.for_quantity,
                      JobCard.total_completed_qty, WorkOrder.qty, WorkOrderOperation.time_in_mins)
            .having(started >= from_date, started <= to_date)
        )
    ).all()
    groups: dict[tuple, dict] = defaultdict(lambda: {"cards": 0, "qty": ZERO, "planned": ZERO, "actual": ZERO})
    for _id, station, operation, for_qty, done_qty, wo_qty, planned_total, _day, actual in found:
        g = groups[(station or "(No workstation)", operation)]
        g["cards"] += 1
        g["qty"] += Decimal(done_qty)
        g["planned"] += Decimal(planned_total) * Decimal(for_qty) / Decimal(wo_qty)
        g["actual"] += Decimal(actual)
    rows = [
        {
            "workstation": k[0], "operation": k[1], "job_cards": g["cards"], "completed_qty": g["qty"],
            "planned_minutes": money(g["planned"]), "actual_minutes": money(g["actual"]),
            "minutes_over": money(g["actual"] - g["planned"]),
            "efficiency_pct": _round(common.pct(g["planned"], g["actual"])),
        }
        for k, g in groups.items()
    ]
    rows.sort(key=lambda r: (r["efficiency_pct"] is None, r["efficiency_pct"] or ZERO, r["workstation"], r["operation"]))
    planned = sum((g["planned"] for g in groups.values()), ZERO)
    actual = sum((g["actual"] for g in groups.values()), ZERO)
    return ReportResult(
        id="job-card-efficiency",
        title="Job Card Efficiency",
        from_date=from_date,
        to_date=to_date,
        columns=[
            Column(key="workstation", label="Workstation"),
            Column(key="operation", label="Operation"),
            Column(key="job_cards", label="Job cards", type="int"),
            Column(key="completed_qty", label="Qty completed", type="qty"),
            Column(key="planned_minutes", label="Planned minutes", type="qty"),
            Column(key="actual_minutes", label="Actual minutes", type="qty"),
            Column(key="minutes_over", label="Minutes over (under)", type="qty"),
            Column(key="efficiency_pct", label="Efficiency", type="percent"),
        ],
        rows=rows,
        totals={"job_cards": sum(g["cards"] for g in groups.values()), "planned_minutes": money(planned),
                "actual_minutes": money(actual), "efficiency_pct": _round(common.pct(planned, actual))},
        total_types={"job_cards": "int", "planned_minutes": "qty", "actual_minutes": "qty", "efficiency_pct": "percent"},
        notes=[
            "Job cards whose first time log falls in the period. Actual minutes = the sum of the card's time logs. Planned "
            "minutes = the work order operation's planned time × (the card's quantity ÷ the work order quantity).",
            "Efficiency = planned ÷ actual × 100: above 100% means faster than planned, below 100% slower. Least efficient first.",
            "Time is not recorded per operator, so the breakdown is by workstation and operation only.",
        ],
        chart=ChartHint(kind="bar", x="workstation", y=["planned_minutes", "actual_minutes"]),
    )


# --- G5 Quality Inspection Summary -----------------------------------------------------------


@register_report(
    id="quality-inspection-summary",
    title="Quality Inspection Summary",
    description="Inspections passed and rejected, by item, month or the kind of document inspected, with the pass rate.",
    category="Profitability",
    permission=("Work Order", "report"),
    params=(
        Param("from_date", "From", "date"),
        Param("to_date", "To", "date"),
        Param("group_by", "Break down by", "str", default="item", choices=("item", "month", "document_type")),
    ),
)
async def quality_inspection_summary(
    db: AsyncSession, company_id: uuid.UUID, *, from_date: date | None = None, to_date: date | None = None, group_by: str = "item",
) -> ReportResult:
    from_date, to_date = _period(from_date, to_date)
    if group_by not in ("item", "month", "document_type"):
        raise ValidationError("group_by must be one of: item, month, document_type")
    found = (
        await db.execute(
            select(Item.item_name, QualityInspection.reference_type, QualityInspection.inspection_date,
                   QualityInspection.status, QualityInspection.qty)
            .join(Item, Item.id == QualityInspection.item_id)
            .where(QualityInspection.company_id == company_id, QualityInspection.docstatus == DOCSTATUS_SUBMITTED,
                   QualityInspection.inspection_date >= from_date, QualityInspection.inspection_date <= to_date)
        )
    ).all()
    groups: dict[str, dict] = defaultdict(lambda: {"n": 0, "ok": 0, "bad": 0, "qty": ZERO, "ok_qty": ZERO, "bad_qty": ZERO})
    for item, kind, day, status, qty in found:
        key = {"item": item, "month": f"{day:%Y-%m}", "document_type": kind}[group_by]
        g = groups[key]
        qty = Decimal(qty)
        g["n"] += 1
        g["qty"] += qty
        if status == "Accepted":
            g["ok"] += 1
            g["ok_qty"] += qty
        elif status == "Rejected":
            g["bad"] += 1
            g["bad_qty"] += qty
    rows = [
        {"name": name, "inspections": g["n"], "accepted": g["ok"], "rejected": g["bad"],
         "pending": g["n"] - g["ok"] - g["bad"],
         "pass_rate_pct": _round(common.pct(Decimal(g["ok"]), Decimal(g["ok"] + g["bad"]))),
         "qty_inspected": g["qty"], "qty_rejected": g["bad_qty"],
         "reject_qty_pct": _round(common.pct(g["bad_qty"], g["qty"]))}
        for name, g in groups.items()
    ]
    rows.sort(key=lambda r: (r["name"],) if group_by == "month" else (r["pass_rate_pct"] is None, r["pass_rate_pct"] or ZERO, r["name"]))
    ok = sum(g["ok"] for g in groups.values())
    bad = sum(g["bad"] for g in groups.values())
    label = {"item": "Item", "month": "Month", "document_type": "Document inspected"}[group_by]
    return ReportResult(
        id="quality-inspection-summary",
        title="Quality Inspection Summary",
        from_date=from_date,
        to_date=to_date,
        filters={"group_by": group_by},
        columns=[
            Column(key="name", label=label),
            Column(key="inspections", label="Inspections", type="int"),
            Column(key="accepted", label="Accepted", type="int"),
            Column(key="rejected", label="Rejected", type="int"),
            Column(key="pending", label="Not decided", type="int"),
            Column(key="pass_rate_pct", label="Pass rate", type="percent"),
            Column(key="qty_inspected", label="Qty inspected", type="qty"),
            Column(key="qty_rejected", label="Qty rejected", type="qty"),
            Column(key="reject_qty_pct", label="Rejected % of qty", type="percent"),
        ],
        rows=rows,
        totals={"inspections": sum(g["n"] for g in groups.values()), "accepted": ok, "rejected": bad,
                "pass_rate_pct": _round(common.pct(Decimal(ok), Decimal(ok + bad)))},
        total_types={"inspections": "int", "accepted": "int", "rejected": "int", "pass_rate_pct": "percent"},
        notes=[
            "Covers submitted quality inspections dated in the period. Pass rate = accepted ÷ (accepted + rejected); inspections "
            "not yet accepted or rejected are counted under 'Not decided' and left out of the rate. Lowest pass rate first.",
            "Inspections in OptiERP are raised against work orders and subcontract jobs, so there is no breakdown by supplier. "
            "Defect types and measured readings are not recorded.",
        ],
        chart=ChartHint(kind="bar", x="name", y=["pass_rate_pct"]),
    )


# --- G6 Subcontract Tracking -----------------------------------------------------------------


@register_report(
    id="subcontract-tracking",
    title="Subcontract Tracking",
    description="Job-work orders: material sent to each vendor, goods received back, what is still outstanding and how long it has been.",
    category="Purchasing & suppliers",
    permission=("Work Order", "report"),
    params=(
        Param("from_date", "From", "date"),
        Param("to_date", "To", "date"),
        Param("as_of", "As on (for age)", "date"),
        Param("only_open", "Only jobs still outstanding", "bool", default=False),
    ),
)
async def subcontract_tracking(
    db: AsyncSession, company_id: uuid.UUID, *, from_date: date | None = None, to_date: date | None = None,
    as_of: date | None = None, only_open: bool = False,
) -> ReportResult:
    from_date, to_date = _period(from_date, to_date)
    as_of = as_of or date.today()
    jobs = (
        await db.execute(
            select(SubcontractJob, Supplier.supplier_name, Item.item_name)
            .join(Supplier, Supplier.id == SubcontractJob.supplier_id)
            .join(Item, Item.id == SubcontractJob.production_item_id)
            .where(SubcontractJob.company_id == company_id, SubcontractJob.docstatus == DOCSTATUS_SUBMITTED,
                   SubcontractJob.posting_date >= from_date, SubcontractJob.posting_date <= to_date)
            .order_by(SubcontractJob.posting_date, SubcontractJob.name)
        )
    ).all()
    rows = []
    for job, supplier, item in jobs:
        qty, sent, received = Decimal(job.qty), Decimal(job.sent_qty), Decimal(job.received_qty)
        pending = qty - received
        open_job = pending > _DUST and job.status != "Cancelled"
        if only_open and not open_job:
            continue
        rows.append(
            {
                "job_id": str(job.id), "job_no": job.name, "posting_date": job.posting_date, "supplier": supplier, "item": item,
                "qty": qty, "sent_qty": sent, "received_qty": received, "pending_qty": max(pending, ZERO),
                "with_vendor_qty": sent - received, "service_cost": money(Decimal(job.service_cost)), "status": job.status,
                "age_days": (as_of - job.posting_date).days if open_job else None,
            }
        )
    rows.sort(key=lambda r: (r["age_days"] is None, -(r["age_days"] or 0), r["job_no"]))
    return ReportResult(
        id="subcontract-tracking",
        title="Subcontract Tracking",
        from_date=from_date,
        to_date=to_date,
        as_of=as_of,
        filters={"only_open": only_open},
        columns=[
            Column(key="job_no", label="Subcontract job"),
            Column(key="posting_date", label="Date", type="date"),
            Column(key="supplier", label="Job-work vendor"),
            Column(key="item", label="Item made"),
            Column(key="qty", label="Qty ordered", type="qty"),
            Column(key="sent_qty", label="Material sent for", type="qty"),
            Column(key="received_qty", label="Qty received back", type="qty"),
            Column(key="pending_qty", label="Qty pending", type="qty"),
            Column(key="with_vendor_qty", label="Material with vendor for", type="qty"),
            Column(key="service_cost", label="Service cost", type="money"),
            Column(key="status", label="Status"),
            Column(key="age_days", label="Outstanding (days)", type="int"),
        ],
        rows=rows,
        totals={
            "jobs": len(rows), "open_jobs": sum(1 for r in rows if r["age_days"] is not None),
            "service_cost": money(sum((r["service_cost"] for r in rows), ZERO)),
            "oldest_open_days": max((r["age_days"] for r in rows if r["age_days"] is not None), default=None),
        },
        total_types={"jobs": "int", "open_jobs": "int", "oldest_open_days": "int"},
        notes=[
            "Submitted subcontract jobs dated in the period. Pending = ordered less received back; material with the vendor = "
            "quantity (in units of the item made) sent for processing less received back. Outstanding days count from the job date "
            "while something is still pending. Longest outstanding first.",
            "Service cost is the job-work charge recorded on the job. The cost of the material sent is not shown, and there is "
            "no planned cost on the job to compare it with.",
        ],
        drill=[DrillLink(label="Subcontract Job", doctype="Subcontract Job", id_key="job_id")],
    )


# --- G8 Capacity Utilisation -----------------------------------------------------------------


@register_report(
    id="capacity-utilisation",
    title="Capacity Utilisation",
    description="Hours each workstation actually ran, from job card time logs, against the hours it could have run, month by month.",
    category="Profitability",
    permission=("Work Order", "report"),
    params=(Param("from_date", "From", "date"), Param("to_date", "To", "date")),
)
async def capacity_utilisation(
    db: AsyncSession, company_id: uuid.UUID, *, from_date: date | None = None, to_date: date | None = None
) -> ReportResult:
    from_date, to_date = _period(from_date, to_date)
    stations = {w.id: w for w in (await db.execute(select(Workstation).where(Workstation.company_id == company_id, Workstation.disabled.is_(False)))).scalars()}
    booked: dict[tuple, Decimal] = defaultdict(Decimal)
    month = func.to_char(JobCardTimeLog.from_time, "YYYY-MM")
    for station_id, ym, minutes in (
        await db.execute(
            select(JobCard.workstation_id, month, func.coalesce(func.sum(JobCardTimeLog.time_in_mins), 0))
            .join(JobCard, JobCard.id == JobCardTimeLog.job_card_id)
            .where(JobCard.company_id == company_id, func.date(JobCardTimeLog.from_time) >= from_date,
                   func.date(JobCardTimeLog.from_time) <= to_date)
            .group_by(JobCard.workstation_id, month)
        )
    ).all():
        booked[(station_id, ym)] += Decimal(minutes)

    months, cur = [], from_date.replace(day=1)
    while cur <= to_date:
        months.append(cur)
        cur = date(cur.year + (cur.month == 12), cur.month % 12 + 1, 1)
    rows = []
    for station_id, ws in sorted(stations.items(), key=lambda kv: kv[1].workstation_name):
        for start in months:
            days = calendar.monthrange(start.year, start.month)[1]
            lo, hi = max(start, from_date), min(start.replace(day=days), to_date)
            available = Decimal(ws.working_hours) * ((hi - lo).days + 1)
            hours = booked.get((station_id, f"{start:%Y-%m}"), ZERO) / 60
            if hours == ZERO and available == ZERO:
                continue
            rows.append(
                {
                    "workstation": ws.workstation_name, "month": start, "booked_hours": money(hours),
                    "available_hours": money(available), "idle_hours": money(available - hours),
                    "utilisation_pct": _round(common.pct(hours, available)),
                }
            )
    rows.sort(key=lambda r: (r["workstation"], r["month"]))
    total_booked = sum((r["booked_hours"] for r in rows), ZERO)
    total_available = sum((r["available_hours"] for r in rows), ZERO)
    return ReportResult(
        id="capacity-utilisation",
        title="Capacity Utilisation",
        from_date=from_date,
        to_date=to_date,
        columns=[
            Column(key="workstation", label="Workstation"),
            Column(key="month", label="Month", type="date"),
            Column(key="booked_hours", label="Hours worked", type="qty"),
            Column(key="available_hours", label="Hours available", type="qty"),
            Column(key="idle_hours", label="Idle hours", type="qty"),
            Column(key="utilisation_pct", label="Utilisation", type="percent"),
        ],
        rows=rows,
        totals={"workstations": len(stations), "hours_worked": money(total_booked), "hours_available": money(total_available),
                "utilisation_pct": _round(common.pct(total_booked, total_available))},
        total_types={"workstations": "int", "utilisation_pct": "percent"},
        notes=[
            "Hours worked = the job card time logs on the workstation in the month, in hours. Hours available = the "
            "workstation's working hours per day × every calendar day in the month (within the dates chosen); holidays, "
            "shifts and maintenance downtime are not recorded, so available hours are an upper bound.",
            "Utilisation above 100% means the logged time exceeds the stated working hours (overtime, or hours set too low). "
            "Overlapping time logs on one workstation are added, not merged.",
        ],
        chart=ChartHint(kind="bar", x="month", y=["booked_hours", "available_hours"]),
    )
