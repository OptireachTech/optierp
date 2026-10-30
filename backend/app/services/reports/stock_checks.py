"""Stock control reports: E8 Margin Watch, F8 Stock Reconciliation Variance and F9 Negative Stock & Valuation Anomalies.

E8 sets each item's latest selling price against its current and earlier cost. F8 reads the stock counts that were entered as
stock reconciliations. F9 lists stock balances and rates that look wrong.
"""

import uuid
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ValidationError
from app.models.accounts import SalesInvoice, SalesInvoiceItem
from app.models.stock import Bin, Item, StockLedgerEntry, StockReconciliation, StockReconciliationItem, Warehouse
from app.schemas.report_envelope import ChartHint, Column, ReportResult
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


# --- E8 Price vs Cost Margin Watch -----------------------------------------------------------


async def _valuation_on(db: AsyncSession, company_id: uuid.UUID, on: date) -> dict[uuid.UUID, Decimal]:
    """Each item's stock valuation rate after the last ledger entry on or before ``on``."""
    rows = (
        await db.execute(
            select(StockLedgerEntry.item_id, StockLedgerEntry.valuation_rate)
            .where(StockLedgerEntry.company_id == company_id, StockLedgerEntry.posting_date <= on)
            .distinct(StockLedgerEntry.item_id)
            .order_by(StockLedgerEntry.item_id, StockLedgerEntry.posting_date.desc(), StockLedgerEntry.creation.desc())
        )
    ).all()
    return {i: Decimal(rate) for i, rate in rows}


@register_report(
    id="margin-watch",
    title="Price vs Cost Margin Watch",
    description="Items whose selling price no longer leaves a healthy margin because their cost has risen: current margin, "
    "the margin a few weeks ago at the same price, and the price that would restore your target.",
    category="Profitability",
    permission=("Sales Invoice", "report"),
    params=(
        Param("as_of", "As on", "date"),
        Param("target_margin_pct", "Target margin %", "decimal", default=20),
        Param("lookback_days", "Compare with cost this many days ago", "int", default=90),
        Param("fall_points", "Flag margin falls of (points)", "decimal", default=5),
        Param("show_all", "Show items that are fine too", "bool", default=False),
    ),
)
async def margin_watch(
    db: AsyncSession, company_id: uuid.UUID, *, as_of: date | None = None, target_margin_pct: Decimal | int = 20,
    lookback_days: int = 90, fall_points: Decimal | int = 5, show_all: bool = False,
) -> ReportResult:
    as_of = as_of or date.today()
    target, fall = Decimal(target_margin_pct), Decimal(fall_points)
    if not ZERO <= target < HUNDRED:
        raise ValidationError("target_margin_pct must be between 0 and 100")
    if not 1 <= lookback_days <= 1095:
        raise ValidationError("lookback_days must be between 1 and 1095")
    if fall < ZERO:
        raise ValidationError("fall_points cannot be negative")

    now_cost = await _valuation_on(db, company_id, as_of)
    before_cost = await _valuation_on(db, company_id, as_of - timedelta(days=lookback_days))
    latest_price = {
        i: (Decimal(rate), day)
        for i, rate, day in (
            await db.execute(
                select(SalesInvoiceItem.item_id, SalesInvoiceItem.base_rate, SalesInvoice.posting_date)
                .join(SalesInvoice, SalesInvoice.id == SalesInvoiceItem.invoice_id)
                .where(SalesInvoice.company_id == company_id, SalesInvoice.docstatus == 1, SalesInvoice.is_return.is_(False),
                       SalesInvoice.is_opening.is_(False), SalesInvoice.posting_date <= as_of,
                       SalesInvoiceItem.item_id.is_not(None), SalesInvoiceItem.base_rate > 0)
                .distinct(SalesInvoiceItem.item_id)
                .order_by(SalesInvoiceItem.item_id, SalesInvoice.posting_date.desc(), SalesInvoice.creation.desc())
            )
        ).all()
    }
    items = (
        await db.execute(select(Item).where(Item.company_id == company_id, Item.disabled.is_(False), Item.id.in_(list(now_cost))))
    ).scalars().all() if now_cost else []

    rows, counts = [], {"below": 0, "loss": 0, "rising": 0}
    for item in items:
        cost = now_cost[item.id]
        if cost <= ZERO:
            continue  # no cost to measure a margin against
        if item.id in latest_price:
            price, since = latest_price[item.id]
            source = f"Last invoiced {since:%d-%m-%Y}"
        elif Decimal(item.standard_rate) > ZERO:
            price, source = Decimal(item.standard_rate), "Standard rate"
        else:
            continue
        margin = (price - cost) / price * HUNDRED
        earlier = before_cost.get(item.id)
        before_margin = None if earlier is None or earlier <= ZERO else (price - earlier) / price * HUNDRED
        change = None if before_margin is None else margin - before_margin
        flags = []
        if margin < ZERO:
            flags.append("Selling below cost")
            counts["loss"] += 1
        elif margin < target:
            flags.append("Below target margin")
        if margin < target:
            counts["below"] += 1
        if change is not None and change <= -fall:
            flags.append("Cost rising")
            counts["rising"] += 1
        if not flags and not show_all:
            continue
        rows.append(
            {
                "item_code": item.item_code, "item_name": item.item_name, "selling_price": money(price), "price_source": source,
                "cost_now": money(cost), "cost_before": None if earlier is None else money(earlier),
                "cost_change_pct": None if earlier is None or earlier <= ZERO else _round((cost - earlier) / earlier * HUNDRED),
                "margin_pct": _round(margin), "margin_before_pct": _round(before_margin), "margin_change_points": _round(change),
                "price_for_target": money(cost / (1 - target / HUNDRED)), "flags": "; ".join(flags) or None,
            }
        )
    rows.sort(key=lambda r: (r["margin_pct"], r["item_code"]))
    return ReportResult(
        id="margin-watch",
        title="Price vs Cost Margin Watch",
        as_of=as_of,
        filters={"target_margin_pct": str(target), "lookback_days": lookback_days, "fall_points": str(fall), "show_all": show_all},
        columns=[
            Column(key="item_code", label="Code"),
            Column(key="item_name", label="Item"),
            Column(key="selling_price", label="Selling price", type="money"),
            Column(key="price_source", label="Price from"),
            Column(key="cost_now", label="Cost now", type="money"),
            Column(key="cost_before", label="Cost before", type="money"),
            Column(key="cost_change_pct", label="Cost change", type="percent"),
            Column(key="margin_pct", label="Margin now", type="percent"),
            Column(key="margin_before_pct", label="Margin before", type="percent"),
            Column(key="margin_change_points", label="Change (points)", type="percent"),
            Column(key="price_for_target", label="Price for target margin", type="money"),
            Column(key="flags", label="Flags"),
        ],
        rows=rows,
        totals={
            "items_listed": len(rows), "below_target": counts["below"], "selling_below_cost": counts["loss"],
            "cost_rising": counts["rising"],
        },
        total_types={"items_listed": "int", "below_target": "int", "selling_below_cost": "int", "cost_rising": "int"},
        notes=[
            "Selling price = the rate on the item's latest submitted sales invoice (before tax, in company currency), or its "
            "standard rate if it has never been invoiced. Cost = the item's stock valuation rate after the last ledger entry "
            "on or before the date; 'cost before' is the same figure the chosen number of days earlier.",
            "Margin = (price − cost) ÷ price. 'Margin before' uses today's price with the earlier cost, so the change in "
            "margin is the effect of cost movement alone. Cost rising = margin down by the set number of points or more.",
            "Price for target margin = cost ÷ (1 − target margin %). Items with no stock history or no price are not listed; "
            "this is a pointer for pricing review, since list prices, discounts and the mix of customers also matter.",
        ],
        chart=ChartHint(kind="bar", x="item_name", y=["margin_pct"]),
    )


# --- F8 Stock Reconciliation Variance --------------------------------------------------------


@register_report(
    id="stock-reconciliation-variance",
    title="Stock Reconciliation Variance",
    description="What stock counts found against the books: for each item, the quantity and value of shortages and gains "
    "and the shrinkage rate.",
    category="Inventory",
    permission=("Stock Ledger Entry", "report"),
    params=(
        Param("from_date", "From", "date"),
        Param("to_date", "To", "date"),
        Param("include_opening", "Include opening stock entries", "bool", default=False),
        Param("top_n", "Show top", "int", default=100),
    ),
)
async def stock_reconciliation_variance(
    db: AsyncSession, company_id: uuid.UUID, *, from_date: date | None = None, to_date: date | None = None,
    include_opening: bool = False, top_n: int = 100,
) -> ReportResult:
    from_date, to_date = _period(from_date, to_date)
    if top_n < 1:
        raise ValidationError("top_n must be at least 1")
    stmt = (
        select(StockReconciliation.id, Item.item_code, Item.item_name, StockReconciliationItem.warehouse_id, StockReconciliationItem.qty,
               StockReconciliationItem.current_qty, StockReconciliationItem.amount_difference)
        .select_from(StockReconciliationItem)
        .join(StockReconciliation, StockReconciliation.id == StockReconciliationItem.reconciliation_id)
        .join(Item, Item.id == StockReconciliationItem.item_id)
        .where(StockReconciliation.company_id == company_id, StockReconciliation.docstatus == 1,
               StockReconciliation.posting_date >= from_date, StockReconciliation.posting_date <= to_date)
    )
    if not include_opening:
        stmt = stmt.where(StockReconciliation.purpose != "Opening Stock")
    found = (await db.execute(stmt)).all()

    groups: dict[str, dict] = defaultdict(
        lambda: {"name": "", "lines": 0, "warehouses": set(), "system": ZERO, "counted": ZERO, "short_qty": ZERO,
                 "short_value": ZERO, "gain_value": ZERO}
    )
    sheets: set[uuid.UUID] = set()
    for recon_id, code, name, warehouse_id, counted, system, diff_value in found:
        sheets.add(recon_id)
        counted, system, diff_value = Decimal(counted), Decimal(system), Decimal(diff_value)
        g = groups[code]
        g["name"] = name
        g["lines"] += 1
        g["warehouses"].add(warehouse_id)
        g["system"] += system
        g["counted"] += counted
        if counted < system:
            g["short_qty"] += system - counted
        if diff_value < ZERO:
            g["short_value"] += -diff_value
        else:
            g["gain_value"] += diff_value
    rows = [
        {
            "item_code": code, "item_name": g["name"], "counts": g["lines"], "warehouses": len(g["warehouses"]),
            "system_qty": g["system"], "counted_qty": g["counted"], "difference_qty": g["counted"] - g["system"],
            "shortage_value": money(g["short_value"]), "gain_value": money(g["gain_value"]),
            "net_value": money(g["gain_value"] - g["short_value"]),
            "shrinkage_pct": _round(common.pct(g["short_qty"], g["system"])),
        }
        for code, g in groups.items()
    ]
    rows.sort(key=lambda r: (-r["shortage_value"], r["item_code"]))
    short_value = sum((g["short_value"] for g in groups.values()), ZERO)
    gain_value = sum((g["gain_value"] for g in groups.values()), ZERO)
    return ReportResult(
        id="stock-reconciliation-variance",
        title="Stock Reconciliation Variance",
        from_date=from_date,
        to_date=to_date,
        filters={"include_opening": include_opening, "top_n": top_n},
        columns=[
            Column(key="item_code", label="Code"),
            Column(key="item_name", label="Item"),
            Column(key="counts", label="Count lines", type="int"),
            Column(key="warehouses", label="Warehouses", type="int"),
            Column(key="system_qty", label="Qty in books", type="qty"),
            Column(key="counted_qty", label="Qty counted", type="qty"),
            Column(key="difference_qty", label="Difference", type="qty"),
            Column(key="shortage_value", label="Shortage value", type="money"),
            Column(key="gain_value", label="Gain value", type="money"),
            Column(key="net_value", label="Net value", type="money"),
            Column(key="shrinkage_pct", label="Shrinkage", type="percent"),
        ],
        rows=rows[:top_n],
        totals={
            "reconciliations": len(sheets), "items": len(rows), "shortage_value": money(short_value),
            "gain_value": money(gain_value), "net_value": money(gain_value - short_value),
            "shrinkage_pct": _round(common.pct(sum((g["short_qty"] for g in groups.values()), ZERO),
                                               sum((g["system"] for g in groups.values()), ZERO))),
        },
        total_types={"reconciliations": "int", "items": "int", "shrinkage_pct": "percent"},
        notes=[
            "Covers lines of submitted stock reconciliations dated in the period: the quantity the books held when the "
            "count was entered, the quantity counted, and the value difference posted. Opening stock entries are left out "
            "unless you include them, since they set up stock rather than count it.",
            "Shortage value = value of counts below the books; gain value = counts above. Shrinkage % = the quantity short ÷ "
            "the quantity in the books across the counted lines. Quantities of different units are added, so read the "
            "percentage per item, not for a mixed total.",
            *([f"Showing the top {top_n} of {len(rows)} items by shortage value."] if len(rows) > top_n else []),
        ],
        chart=ChartHint(kind="bar", x="item_name", y=["shortage_value"]),
    )


# --- F9 Negative Stock & Valuation Anomalies -------------------------------------------------


@register_report(
    id="stock-anomalies",
    title="Negative Stock & Valuation Anomalies",
    description="Stock balances and purchase rates that look wrong: negative quantities, stock carried at no value, and "
    "sudden jumps in the rate paid.",
    category="Inventory",
    permission=("Stock Ledger Entry", "report"),
    params=(
        Param("from_date", "Rate swings from", "date"),
        Param("to_date", "Rate swings to", "date"),
        Param("swing_pct", "Flag rate changes of (%)", "decimal", default=50),
    ),
)
async def stock_anomalies(
    db: AsyncSession, company_id: uuid.UUID, *, from_date: date | None = None, to_date: date | None = None,
    swing_pct: Decimal | int = 50,
) -> ReportResult:
    from_date, to_date = _period(from_date, to_date)
    swing = Decimal(swing_pct)
    if swing <= ZERO:
        raise ValidationError("swing_pct must be greater than zero")
    names = {w.id: w.warehouse_name for w in (await db.execute(select(Warehouse).where(Warehouse.company_id == company_id))).scalars()}
    rows: list[dict] = []

    balances = (
        await db.execute(
            select(Item.item_code, Item.item_name, Bin.warehouse_id, Bin.actual_qty, Bin.valuation_rate, Bin.stock_value)
            .join(Item, Item.id == Bin.item_id)
            .where(Bin.company_id == company_id)
        )
    ).all()
    for code, name, warehouse_id, qty, rate, value in balances:
        qty, rate, value = Decimal(qty), Decimal(rate), Decimal(value)
        if qty < -_DUST:
            rows.append({"issue": "Negative stock", "severity": "High", "item_code": code, "item_name": name,
                         "warehouse": names.get(warehouse_id), "detail": "More has been issued than was ever received into this warehouse",
                         "qty": qty, "value": money(value), "date": None})
        elif qty > _DUST and (rate <= ZERO or value <= ZERO):
            rows.append({"issue": "Stock with no value", "severity": "Medium", "item_code": code, "item_name": name,
                         "warehouse": names.get(warehouse_id), "detail": "Quantity on hand but a zero valuation rate, so it adds nothing to stock value",
                         "qty": qty, "value": money(value), "date": None})

    receipts = (
        await db.execute(
            select(StockLedgerEntry.item_id, Item.item_code, Item.item_name, StockLedgerEntry.warehouse_id,
                   StockLedgerEntry.posting_date, StockLedgerEntry.incoming_rate)
            .join(Item, Item.id == StockLedgerEntry.item_id)
            .where(StockLedgerEntry.company_id == company_id, StockLedgerEntry.actual_qty > 0, StockLedgerEntry.is_cancellation.is_(False),
                   StockLedgerEntry.incoming_rate > 0, StockLedgerEntry.posting_date >= from_date,
                   StockLedgerEntry.posting_date <= to_date)
            .order_by(StockLedgerEntry.item_id, StockLedgerEntry.posting_date, StockLedgerEntry.creation)
        )
    ).all()
    previous: dict[uuid.UUID, Decimal] = {}
    for item_id, code, name, warehouse_id, day, incoming in receipts:
        incoming = Decimal(incoming)
        before = previous.get(item_id)
        previous[item_id] = incoming
        if before is None:
            continue
        change = (incoming - before) / before * HUNDRED
        if abs(change) >= swing:
            rows.append({"issue": "Rate swing", "severity": "Low", "item_code": code, "item_name": name,
                         "warehouse": names.get(warehouse_id),
                         "detail": f"Received at {money(incoming)} after {money(before)} ({change:+.0f}%)",
                         "qty": None, "value": None, "date": day})
    order = {"High": 0, "Medium": 1, "Low": 2}
    rows.sort(key=lambda r: (order[r["severity"]], r["item_code"], str(r["date"])))
    counts = {k: sum(1 for r in rows if r["issue"] == k) for k in ("Negative stock", "Stock with no value", "Rate swing")}
    return ReportResult(
        id="stock-anomalies",
        title="Negative Stock & Valuation Anomalies",
        from_date=from_date,
        to_date=to_date,
        filters={"swing_pct": str(swing)},
        columns=[
            Column(key="severity", label="Severity"),
            Column(key="issue", label="Issue"),
            Column(key="item_code", label="Code"),
            Column(key="item_name", label="Item"),
            Column(key="warehouse", label="Warehouse"),
            Column(key="detail", label="What is wrong"),
            Column(key="qty", label="Qty", type="qty"),
            Column(key="value", label="Stock value", type="money"),
            Column(key="date", label="Date", type="date"),
        ],
        rows=rows,
        totals={"issues": len(rows), "negative_stock": counts["Negative stock"], "no_value": counts["Stock with no value"],
                "rate_swings": counts["Rate swing"]},
        total_types={k: "int" for k in ("issues", "negative_stock", "no_value", "rate_swings")},
        notes=[
            "Negative stock and stock with no value are read from the current stock balance of each item in each warehouse "
            "(as at today, whatever dates you choose). Negative stock usually means a sale or issue was entered before the "
            "receipt; stock with no value usually means a receipt entered without a rate.",
            f"Rate swing = the rate paid on a receipt differs from the item's previous receipt rate by {swing}% or more, "
            "for receipts dated in the chosen period. It may be a genuine price change, or a typing error worth checking.",
            "Most serious first: negative stock, then stock with no value, then rate swings.",
        ],
    )
