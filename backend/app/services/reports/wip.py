"""G7 Work-in-Progress Valuation: the cost of materials sitting in Work Orders that are not finished.

Read from the stock ledger entries that each Work Order's stock entries posted. An order that moves materials into a
WIP warehouse holds them there until they are consumed into finished goods; an order that consumes straight from
stock holds only what was consumed mid-process, before the order completes.
"""

import uuid
from collections import defaultdict
from datetime import date
from decimal import Decimal

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.base import DOCSTATUS_SUBMITTED
from app.models.manufacturing import WorkOrder
from app.models.stock import StockEntry, StockLedgerEntry
from app.schemas.report_envelope import Column, DrillLink, ReportResult
from app.services.reports import common
from app.services.reports.common import ZERO, money
from app.services.reports.registry import Param, register_report

_TRANSFER = "Material Transfer for Manufacture"
_CONSUME = "Material Consumption for Manufacture"
_MANUFACTURE = "Manufacture"
_CLOSED = ("Completed", "Cancelled")
_DUST = Decimal("0.005")


@register_report(
    id="wip-valuation",
    title="Work-in-Progress Valuation",
    description="Value of materials issued to Work Orders that are not finished: what is sitting on the shop floor, "
    "order by order, and for how long.",
    category="Inventory",
    permission=("Work Order", "report"),
    params=(Param("as_of", "As on", "date"),),
)
async def wip_valuation(db: AsyncSession, company_id: uuid.UUID, *, as_of: date | None = None) -> ReportResult:
    as_of = as_of or date.today()
    flows = (
        await db.execute(
            select(
                StockEntry.work_order_id, StockEntry.purpose, StockLedgerEntry.warehouse_id,
                StockLedgerEntry.item_id, func.sum(StockLedgerEntry.stock_value_difference),
            )
            .join(
                StockEntry,
                and_(StockLedgerEntry.voucher_type == "Stock Entry", StockEntry.id == StockLedgerEntry.voucher_id),
            )
            .where(
                StockLedgerEntry.company_id == company_id,
                StockEntry.work_order_id.is_not(None),
                StockLedgerEntry.posting_date <= as_of,
            )
            .group_by(StockEntry.work_order_id, StockEntry.purpose, StockLedgerEntry.warehouse_id, StockLedgerEntry.item_id)
        )
    ).all()
    by_order: dict[uuid.UUID, list] = defaultdict(list)
    for wo_id, purpose, warehouse_id, item_id, value in flows:
        by_order[wo_id].append((purpose, warehouse_id, item_id, Decimal(value)))

    orders = (
        (
            await db.execute(
                select(WorkOrder).where(
                    WorkOrder.company_id == company_id,
                    WorkOrder.docstatus == DOCSTATUS_SUBMITTED,
                    WorkOrder.id.in_(list(by_order)),
                )
            )
        ).scalars().all()
        if by_order
        else []
    )

    rows, total = [], ZERO
    for wo in orders:
        if wo.status in _CLOSED:
            continue  # a finished order's materials are now finished goods
        into_wip = outof = converted = ZERO
        for purpose, warehouse_id, item_id, value in by_order[wo.id]:
            raw = item_id != wo.production_item_id  # the finished item itself is not a material
            if purpose == _TRANSFER and warehouse_id == wo.wip_warehouse_id:
                into_wip += value
            elif purpose == _CONSUME and raw:
                outof -= value
            elif purpose == _MANUFACTURE and raw:
                converted -= value
        uses_wip = bool(not wo.skip_transfer and wo.wip_warehouse_id)
        issued = into_wip if uses_wip else outof
        wip = issued - converted if uses_wip else outof
        if wip <= _DUST:
            continue
        total += wip
        started = wo.actual_start_date or wo.planned_start_date
        qty, produced = Decimal(wo.qty), Decimal(wo.produced_qty)
        rows.append(
            {
                "work_order_id": str(wo.id),
                "work_order": wo.name,
                "item": wo.production_item_name,
                "status": wo.status,
                "method": "Via WIP warehouse" if uses_wip else "Consumed from stock",
                "planned_qty": qty,
                "produced_qty": produced,
                "percent_complete": money(common.pct(produced, qty) or ZERO),
                "materials_issued": money(issued),
                "converted_to_finished": money(converted),
                "wip_value": money(wip),
                "started": started,
                "days_open": (as_of - started).days if started else None,
            }
        )
    rows.sort(key=lambda r: (-r["wip_value"], r["work_order"]))
    ages = [r["days_open"] for r in rows if r["days_open"] is not None]
    return ReportResult(
        id="wip-valuation",
        title="Work-in-Progress Valuation",
        as_of=as_of,
        columns=[
            Column(key="work_order", label="Work Order"),
            Column(key="item", label="Item being made"),
            Column(key="status", label="Status"),
            Column(key="method", label="Materials held"),
            Column(key="planned_qty", label="Qty ordered", type="qty"),
            Column(key="produced_qty", label="Qty finished", type="qty"),
            Column(key="percent_complete", label="Complete", type="percent"),
            Column(key="materials_issued", label="Materials issued", type="money"),
            Column(key="converted_to_finished", label="Moved into finished goods", type="money"),
            Column(key="wip_value", label="Work in progress", type="money"),
            Column(key="started", label="Started", type="date"),
            Column(key="days_open", label="Days open", type="int"),
        ],
        rows=rows,
        totals={
            "open_orders": len(rows),
            "work_in_progress": money(total),
            "oldest_days": max(ages) if ages else None,
        },
        total_types={"open_orders": "int", "oldest_days": "int"},
        notes=[
            "Work in progress = the stock-ledger cost of materials issued to an unfinished Work Order. For an order that "
            "uses a WIP warehouse: materials moved there less those already moved into finished goods. For an order "
            "that consumes straight from stock: materials consumed mid-process so far.",
            "Labour and overhead (the order's operating cost) are added to the finished item only when it is finished, so "
            "they are not in this figure. Orders that are completed or cancelled are left out.",
            "Quantities and status are as the order stands now; the stock entries counted run up to the 'as on' date. For a "
            "partly finished order that consumes straight from stock, the mid-process consumption stays here until the "
            "order completes, so its work in progress can be overstated.",
        ],
        drill=[DrillLink(label="Work Order", doctype="Work Order", id_key="work_order_id")],
    )
