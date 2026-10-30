"""G1 Production Cost Variance: what each Work Order's materials actually cost against the standard.

Standard = the BOM quantity and rate copied onto the Work Order when it was created, scaled to the
quantity actually produced. Actual = what the stock ledger valued the materials at when they were
consumed. The gap is split into usage (used more or less than the recipe) and price (the stock cost
more or less than the recipe assumed). Positive variance = cost more than standard (adverse).
"""

import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.exceptions import ValidationError
from app.models.base import DOCSTATUS_SUBMITTED
from app.models.manufacturing import WorkOrder
from app.models.stock import Item, StockEntry, StockLedgerEntry
from app.schemas.report_envelope import ChartHint, Column, DrillLink, ReportResult
from app.services.reports import common
from app.services.reports.common import ZERO, money
from app.services.reports.registry import Param, register_report

_MANUFACTURE = "Manufacture"
_CONSUMING = (_MANUFACTURE, "Material Consumption for Manufacture")
_ON_STANDARD_PCT = Decimal("1")  # within ±1% of standard counts as on standard


def material_variance(
    std_qty: Decimal, std_rate: Decimal, actual_qty: Decimal, actual_cost: Decimal, *, planned: bool = True
) -> tuple[Decimal, Decimal]:
    """(usage variance, price variance) for one material.

    usage = (actual qty − standard qty) × standard rate
    price = actual cost − actual qty × standard rate
    Their sum is actual cost − standard cost. A material the recipe did not call for has no standard
    rate, so all of its cost is usage."""
    if not planned:
        return actual_cost, ZERO
    return (actual_qty - std_qty) * std_rate, actual_cost - actual_qty * std_rate


@register_report(
    id="production-cost-variance",
    title="Production Cost Variance",
    description="For each Work Order: standard material cost against what the materials actually cost, "
    "split into usage and price variance.",
    category="Profitability",
    permission=("Work Order", "report"),
    params=(
        Param("from_date", "From", "date"),
        Param("to_date", "To", "date"),
        Param("only_adverse", "Only orders that cost more", "bool", default=False),
    ),
)
async def production_cost_variance(
    db: AsyncSession,
    company_id: uuid.UUID,
    *,
    from_date: date | None = None,
    to_date: date | None = None,
    only_adverse: bool = False,
) -> ReportResult:
    to_date = to_date or date.today()
    from_date = from_date or common.indian_fy(to_date).from_date
    if from_date > to_date:
        raise ValidationError("from_date must be on or before to_date")

    entry = (
        StockEntry.company_id == company_id,
        StockEntry.docstatus == DOCSTATUS_SUBMITTED,
        StockEntry.work_order_id.is_not(None),
    )
    finished = {
        wo_id: (last_on, Decimal(op_cost))
        for wo_id, last_on, op_cost in (
            await db.execute(
                select(StockEntry.work_order_id, func.max(StockEntry.posting_date), func.sum(StockEntry.operating_cost))
                .where(*entry, StockEntry.purpose == _MANUFACTURE)
                .group_by(StockEntry.work_order_id)
            )
        ).all()
        if from_date <= last_on <= to_date
    }
    if not finished:
        return _result(from_date, to_date, only_adverse, [])

    orders = {
        wo.id: wo
        for wo in (
            await db.execute(
                select(WorkOrder)
                .options(selectinload(WorkOrder.items))
                .where(WorkOrder.id.in_(list(finished)), WorkOrder.produced_qty > 0)
            )
        ).scalars()
    }
    actual: dict[tuple[uuid.UUID, uuid.UUID], tuple[Decimal, Decimal]] = {
        (wo_id, item_id): (Decimal(qty), Decimal(cost))
        for wo_id, item_id, qty, cost in (
            await db.execute(
                select(
                    StockEntry.work_order_id, StockLedgerEntry.item_id,
                    -func.sum(StockLedgerEntry.actual_qty), -func.sum(StockLedgerEntry.stock_value_difference),
                )
                .join(
                    StockLedgerEntry,
                    and_(StockLedgerEntry.voucher_type == "Stock Entry", StockLedgerEntry.voucher_id == StockEntry.id),
                )
                .where(
                    *entry,
                    StockEntry.purpose.in_(_CONSUMING),
                    StockEntry.work_order_id.in_(list(orders)),
                    StockLedgerEntry.actual_qty < 0,
                )
                .group_by(StockEntry.work_order_id, StockLedgerEntry.item_id)
            )
        ).all()
    }
    names = {
        i.id: i.item_name
        for i in (await db.execute(select(Item).where(Item.company_id == company_id))).scalars()
    }

    rows = []
    for wo_id, wo in orders.items():
        share = wo.produced_qty / wo.qty if wo.qty else ZERO
        std_cost = actual_cost = usage = price = ZERO
        planned_items = {wi.item_id for wi in wo.items}
        for wi in wo.items:
            std_qty = wi.required_qty * share
            qty, cost = actual.get((wo_id, wi.item_id), (ZERO, ZERO))
            u, p = material_variance(std_qty, wi.rate, qty, cost)
            std_cost += std_qty * wi.rate
            actual_cost += cost
            usage, price = usage + u, price + p
        for (order_id, item_id), (qty, cost) in actual.items():
            if order_id == wo_id and item_id not in planned_items:  # a material the recipe did not call for
                u, p = material_variance(ZERO, ZERO, qty, cost, planned=False)
                actual_cost += cost
                usage, price = usage + u, price + p
        variance = actual_cost - std_cost
        variance_pct = common.pct(variance, std_cost)
        if variance_pct is None:
            status = "No standard cost"
        elif abs(variance_pct) <= _ON_STANDARD_PCT:
            status = "On standard"
        else:
            status = "Over standard" if variance > ZERO else "Under standard"
        if only_adverse and status != "Over standard":
            continue
        rows.append(
            {
                "work_order_id": str(wo_id),
                "work_order": wo.name,
                "item": names.get(wo.production_item_id),
                "finished_on": finished[wo_id][0],
                "produced_qty": wo.produced_qty,
                "standard_material": money(std_cost),
                "actual_material": money(actual_cost),
                "usage_variance": money(usage),
                "price_variance": money(price),
                "total_variance": money(variance),
                "variance_pct": None if variance_pct is None else money(variance_pct),
                "operating_cost": money(finished[wo_id][1]),
                "status": status,
            }
        )
    rows.sort(key=lambda r: (-abs(r["total_variance"]), r["work_order"]))
    return _result(from_date, to_date, only_adverse, rows)


def _result(from_date: date, to_date: date, only_adverse: bool, rows: list[dict]) -> ReportResult:
    std = sum((r["standard_material"] for r in rows), ZERO)
    act = sum((r["actual_material"] for r in rows), ZERO)
    pct = common.pct(act - std, std)
    return ReportResult(
        id="production-cost-variance",
        title="Production Cost Variance",
        from_date=from_date,
        to_date=to_date,
        filters={"only_adverse": only_adverse},
        columns=[
            Column(key="work_order", label="Work Order"),
            Column(key="item", label="Item made"),
            Column(key="finished_on", label="Finished", type="date"),
            Column(key="produced_qty", label="Qty made", type="qty"),
            Column(key="standard_material", label="Standard materials", type="money"),
            Column(key="actual_material", label="Actual materials", type="money"),
            Column(key="usage_variance", label="Usage variance", type="money"),
            Column(key="price_variance", label="Price variance", type="money"),
            Column(key="total_variance", label="Total variance", type="money"),
            Column(key="variance_pct", label="Variance %", type="percent"),
            Column(key="operating_cost", label="Labour / overhead", type="money"),
            Column(key="status", label="Status"),
        ],
        rows=rows,
        totals={
            "work_orders": len(rows),
            "standard_material": money(std),
            "actual_material": money(act),
            "usage_variance": money(sum((r["usage_variance"] for r in rows), ZERO)),
            "price_variance": money(sum((r["price_variance"] for r in rows), ZERO)),
            "total_variance": money(act - std),
            "variance_pct": None if pct is None else money(pct),
            "orders_over_standard": sum(1 for r in rows if r["status"] == "Over standard"),
        },
        total_types={"work_orders": "int", "variance_pct": "percent", "orders_over_standard": "int"},
        notes=[
            "Standard materials = for each material, the Work Order's quantity per unit × quantity made × the BOM "
            "rate copied onto the Work Order when it was created.",
            "Actual materials = what the stock ledger valued the issued materials at (the moving-average rate on "
            "the day) in the Work Order's manufacture and consumption entries.",
            "Usage variance = (actual qty − standard qty) × standard rate. Price variance = actual cost − actual qty "
            "× standard rate. A material the recipe did not list is counted entirely as usage. Positive = cost more "
            "than standard.",
            "Labour / overhead is booked at the Work Order's planned flat rate, so it cannot differ from standard "
            "and is shown for reference only; it is not in the variance.",
            f"On standard = within ±{_ON_STANDARD_PCT}% of the standard materials. Orders are listed by the size of "
            "their variance. Only Work Orders whose Manufacture entry falls in the period are included.",
        ],
        drill=[DrillLink(label="Work Order", doctype="Work Order", id_key="work_order_id")],
        chart=ChartHint(kind="bar", x="work_order", y=["standard_material", "actual_material"]),
    )
