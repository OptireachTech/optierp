"""F2 ABC Analysis and F6 Stock Movement Summary, both read from the stock ledger.

ABC ranks items by the cost of stock used (the same definition as Inventory Turnover and Stock-Out Risk). The movement
summary rolls each item from its opening quantity through what was bought, sold, made and adjusted to its closing quantity.
"""

import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import and_, case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ValidationError
from app.models.stock import Item, StockEntry, StockLedgerEntry
from app.schemas.report_envelope import ChartHint, Column, ReportResult
from app.services.reports import common
from app.services.reports.common import ZERO, money
from app.services.reports.inventory import _value_by_item, issued_by_item
from app.services.reports.registry import Param, register_report


def _round(value: Decimal | None) -> Decimal | None:
    return None if value is None else money(value)


# --- F2 ABC Analysis ----------------------------------------------------------------------------


@register_report(
    id="abc-analysis",
    title="ABC Analysis",
    description="Items ranked by the cost of stock used, with running share and class: A items are the few that account "
    "for most of the value and deserve the tightest control.",
    category="Inventory",
    permission=("Stock Ledger Entry", "report"),
    params=(
        Param("from_date", "From", "date"),
        Param("to_date", "To", "date"),
        Param("top_n", "Show top", "int", default=100),
    ),
)
async def abc_analysis(
    db: AsyncSession,
    company_id: uuid.UUID,
    *,
    from_date: date | None = None,
    to_date: date | None = None,
    top_n: int = 100,
) -> ReportResult:
    to_date = to_date or date.today()
    from_date = from_date or common.indian_fy(to_date).from_date
    if from_date > to_date:
        raise ValidationError("from_date must be on or before to_date")
    if top_n < 1:
        raise ValidationError("top_n must be at least 1")
    period = common.Period(from_date, to_date)

    cost = {k: v for k, v in (await issued_by_item(db, company_id, period)).items() if v > ZERO}
    qty = await issued_by_item(db, company_id, period, quantity=True)
    names = {
        i.id: (i.item_code, i.item_name)
        for i in (await db.execute(select(Item).where(Item.company_id == company_id, Item.id.in_(list(cost))))).scalars()
    } if cost else {}
    total = sum(cost.values(), ZERO)

    ranked = sorted(cost, key=lambda i: (-cost[i], names.get(i, ("", ""))[0]))
    rows, cumulative = [], ZERO
    counts = {"A": ZERO, "B": ZERO, "C": ZERO}
    items = {"A": 0, "B": 0, "C": 0}
    for rank, item_id in enumerate(ranked, start=1):
        before = common.pct(cumulative, total) or ZERO
        cumulative += cost[item_id]
        klass = common.abc_class(before)
        counts[klass] += cost[item_id]
        items[klass] += 1
        code, name = names.get(item_id, ("", "(unnamed item)"))
        rows.append(
            {
                "rank": rank, "item_code": code, "item_name": name, "qty_used": qty.get(item_id, ZERO),
                "cost_used": money(cost[item_id]), "share_pct": _round(common.pct(cost[item_id], total)),
                "cumulative_pct": _round(common.pct(cumulative, total)), "abc_class": klass,
            }
        )
    return ReportResult(
        id="abc-analysis",
        title="ABC Analysis",
        from_date=from_date,
        to_date=to_date,
        filters={"top_n": top_n},
        columns=[
            Column(key="rank", label="#", type="int"),
            Column(key="item_code", label="Code"),
            Column(key="item_name", label="Item"),
            Column(key="qty_used", label="Qty used", type="qty"),
            Column(key="cost_used", label="Cost of stock used", type="money"),
            Column(key="share_pct", label="Share", type="percent"),
            Column(key="cumulative_pct", label="Cumulative", type="percent"),
            Column(key="abc_class", label="Class"),
        ],
        rows=rows[:top_n],
        totals={
            "items_used": len(rows),
            "total_cost_used": money(total),
            "a_items": items["A"], "b_items": items["B"], "c_items": items["C"],
            "a_share": _round(common.pct(counts["A"], total)),
            "b_share": _round(common.pct(counts["B"], total)),
            "c_share": _round(common.pct(counts["C"], total)),
        },
        total_types={
            "items_used": "int", "a_items": "int", "b_items": "int", "c_items": "int",
            "a_share": "percent", "b_share": "percent", "c_share": "percent",
        },
        notes=[
            "Cost of stock used = the stock-ledger value of goods delivered or invoiced from stock (net of sales returns) "
            "plus materials issued or consumed in manufacturing; transfers are not use. Items not used in the period are "
            "not ranked.",
            "Class A = the items that together account for the first 80% of that cost, B = the next 15%, C = the rest. The "
            "item that crosses a line belongs to the higher class.",
            "Ranking is by value of use, not by quantity or by stock held; an item that sells in small numbers at a high cost "
            "can be class A.",
            *([f"Showing the top {top_n} of {len(rows)}; the totals cover all of them."] if len(rows) > top_n else []),
        ],
        chart=ChartHint(kind="bar", x="item_code", y=["cost_used"]),
    )


# --- F6 Stock Movement Summary ------------------------------------------------------------------

_BOUGHT = ("Purchase Receipt", "Purchase Invoice")
_SOLD = ("Delivery Note", "Sales Invoice")
_MADE = ("Manufacture", "Material Consumption for Manufacture")


@register_report(
    id="stock-movement-summary",
    title="Stock Movement Summary",
    description="For each item: quantity at the start, what was bought, sold, made or adjusted, and the quantity at "
    "the end — so every difference in stock can be explained.",
    category="Inventory",
    permission=("Stock Ledger Entry", "report"),
    params=(
        Param("from_date", "From", "date"),
        Param("to_date", "To", "date"),
        Param("top_n", "Show top", "int", default=100),
    ),
)
async def stock_movement_summary(
    db: AsyncSession,
    company_id: uuid.UUID,
    *,
    from_date: date | None = None,
    to_date: date | None = None,
    top_n: int = 100,
) -> ReportResult:
    to_date = to_date or date.today()
    from_date = from_date or common.indian_fy(to_date).from_date
    if from_date > to_date:
        raise ValidationError("from_date must be on or before to_date")
    if top_n < 1:
        raise ValidationError("top_n must be at least 1")

    qty = StockLedgerEntry.actual_qty
    in_period = StockLedgerEntry.posting_date >= from_date
    vtype, purpose = StockLedgerEntry.voucher_type, StockEntry.purpose

    def total(*conditions):
        return func.coalesce(func.sum(case((and_(*conditions), qty), else_=0)), 0)

    bought = total(in_period, vtype.in_(_BOUGHT))
    sold = total(in_period, vtype.in_(_SOLD))
    made = total(in_period, vtype == "Stock Entry", purpose.in_(_MADE))
    everything = total(in_period)
    opening = total(StockLedgerEntry.posting_date < from_date)
    rows_in = (
        await db.execute(
            select(StockLedgerEntry.item_id, opening, bought, sold, made, everything)
            .outerjoin(
                StockEntry,
                and_(StockLedgerEntry.voucher_type == "Stock Entry", StockEntry.id == StockLedgerEntry.voucher_id),
            )
            .where(StockLedgerEntry.company_id == company_id, StockLedgerEntry.posting_date <= to_date)
            .group_by(StockLedgerEntry.item_id)
        )
    ).all()
    values = await _value_by_item(db, company_id, to_date)
    names = {
        i.id: (i.item_code, i.item_name)
        for i in (await db.execute(select(Item).where(Item.company_id == company_id, Item.id.in_([r[0] for r in rows_in])))).scalars()
    } if rows_in else {}

    rows, closing_value = [], ZERO
    for item_id, op, b, s, m, all_moves in rows_in:
        op, b, s, m, all_moves = (Decimal(x) for x in (op, b, s, m, all_moves))
        close = op + all_moves
        if op == ZERO and all_moves == ZERO and close == ZERO:
            continue
        code, name = names.get(item_id, ("", "(unnamed item)"))
        value = values.get(item_id, ZERO)
        closing_value += value
        rows.append(
            {
                "item_code": code, "item_name": name, "opening_qty": op, "purchased": b, "sold": s,
                "manufactured": m, "other": all_moves - b - s - m, "closing_qty": close, "closing_value": money(value),
            }
        )
    rows.sort(key=lambda r: (-r["closing_value"], r["item_code"]))
    return ReportResult(
        id="stock-movement-summary",
        title="Stock Movement Summary",
        from_date=from_date,
        to_date=to_date,
        filters={"top_n": top_n},
        columns=[
            Column(key="item_code", label="Code"),
            Column(key="item_name", label="Item"),
            Column(key="opening_qty", label="Opening qty", type="qty"),
            Column(key="purchased", label="Bought", type="qty"),
            Column(key="sold", label="Sold", type="qty"),
            Column(key="manufactured", label="Made / used in production", type="qty"),
            Column(key="other", label="Adjustments & other", type="qty"),
            Column(key="closing_qty", label="Closing qty", type="qty"),
            Column(key="closing_value", label="Closing value", type="money"),
        ],
        rows=rows[:top_n],
        totals={"items": len(rows), "closing_value": money(closing_value)},
        total_types={"items": "int"},
        notes=[
            "Quantities are from the stock ledger in each item's stock unit, all warehouses together: closing = opening + "
            "bought + sold + made / used + adjustments. Sales and consumption show as negative; sales returns and "
            "purchase returns net into those columns.",
            "Bought = purchase receipts and purchase invoices that update stock; sold = delivery notes and sales invoices that "
            "update stock; made / used = finished goods made and materials consumed by manufacturing entries. "
            "Adjustments & other = stock reconciliations, issues, receipts, and the net of transfers (zero across warehouses).",
            "Closing value = quantity at the end × moving-average rate, replayed from the ledger. Items with no stock and "
            "no movement in the period are left out.",
            *([f"Showing the top {top_n} of {len(rows)}; the total covers all of them."] if len(rows) > top_n else []),
        ],
    )
