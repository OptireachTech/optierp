"""Inventory reports: valuation summary with GL tie-out, slow/dead stock, batch expiry."""

import uuid
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ValidationError
from app.models.accounts import Account, GLEntry
from app.models.stock import Batch, Bin, Item, ItemGroup, StockLedgerEntry
from app.schemas.report_envelope import ChartHint, Column, ReportResult
from app.services import stock_reports
from app.services.reports import common
from app.services.reports.common import ZERO, money
from app.services.reports.registry import Param, register_report

_NO_GROUP = "(No item group)"


async def _item_groups(db: AsyncSession, company_id: uuid.UUID) -> dict[uuid.UUID, str]:
    rows = (
        await db.execute(
            select(Item.id, ItemGroup.item_group_name)
            .outerjoin(ItemGroup, ItemGroup.id == Item.item_group_id)
            .where(Item.company_id == company_id)
        )
    ).all()
    return {item_id: name or _NO_GROUP for item_id, name in rows}


# --- F1 Inventory Valuation Summary -----------------------------------------------------


@register_report(
    id="inventory-valuation",
    title="Inventory Valuation Summary",
    description="Value of stock on hand by item group, warehouse or item, checked against the "
    "stock accounts in the ledger.",
    category="Inventory",
    permission=("Stock Ledger Entry", "report"),
    params=(
        Param("as_of", "As on", "date"),
        Param("group_by", "Group by", "str", default="item_group", choices=("item_group", "warehouse", "item")),
    ),
)
async def inventory_valuation(
    db: AsyncSession, company_id: uuid.UUID, *, as_of: date | None = None, group_by: str = "item_group"
) -> ReportResult:
    today = date.today()
    as_of = as_of or today
    # Today's figures come from the live balance table; a past date replays the ledger.
    balances = await stock_reports.stock_balance(
        db, company_id, as_of=None if as_of >= today else as_of
    )
    groups = await _item_groups(db, company_id) if group_by == "item_group" else {}

    value: dict[str, Decimal] = defaultdict(Decimal)
    qty: dict[str, Decimal] = defaultdict(Decimal)
    members: dict[str, set] = defaultdict(set)
    for b in balances:
        label = {
            "item_group": groups.get(b.item_id, _NO_GROUP),
            "warehouse": b.warehouse_name,
            "item": f"{b.item_code} — {b.item_name}",
        }[group_by]
        value[label] += b.stock_value
        qty[label] += b.actual_qty
        members[label].add(b.item_id)
    total = sum(value.values(), ZERO)

    rows = []
    for label in sorted(value, key=lambda k: (-value[k], k)):
        row = {
            "group_name": label,
            "items": len(members[label]),
            "stock_value": money(value[label]),
            "share_pct": _pct(common.pct(value[label], total)),
        }
        if group_by == "item":
            row["qty"] = qty[label]
        rows.append(row)

    gl_balance = Decimal(
        (
            await db.execute(
                select(func.coalesce(func.sum(GLEntry.debit - GLEntry.credit), 0))
                .join(Account, Account.id == GLEntry.account_id)
                .where(
                    GLEntry.company_id == company_id,
                    Account.account_type == "Stock",
                    GLEntry.posting_date <= as_of,
                )
            )
        ).scalar_one()
    )

    columns = [
        Column(key="group_name", label={"item_group": "Item group", "warehouse": "Warehouse", "item": "Item"}[group_by]),
        Column(key="items", label="Items", type="int"),
    ]
    if group_by == "item":
        columns.append(Column(key="qty", label="Qty", type="qty"))
    columns += [
        Column(key="stock_value", label="Stock value", type="money"),
        Column(key="share_pct", label="Share", type="percent"),
    ]
    return ReportResult(
        id="inventory-valuation",
        title="Inventory Valuation Summary",
        as_of=as_of,
        filters={"group_by": group_by},
        columns=columns,
        rows=rows,
        totals={
            "stock_value": money(total),
            "gl_stock_balance": money(gl_balance),
            "difference": money(total - gl_balance),
        },
        notes=[
            "Stock value = quantity on hand × moving-average valuation rate, summed from the stock ledger.",
            "GL stock balance = debits − credits on accounts of type 'Stock' up to the date. A non-zero "
            "difference means stock and ledger are out of step (for example perpetual inventory was off, or "
            "opening stock went only to one side).",
        ],
        chart=ChartHint(kind="pie", x="group_name", y=["stock_value"]),
    )


def _pct(value: Decimal | None) -> Decimal | None:
    return None if value is None else money(value)


# --- F3 Slow-Moving & Dead Stock --------------------------------------------------------

_DEAD_AFTER_DAYS = 365


@register_report(
    id="slow-dead-stock",
    title="Slow-Moving & Dead Stock",
    description="Items still in stock that have not been issued, delivered or consumed for a set "
    "number of days, with the money locked up in them.",
    category="Inventory",
    permission=("Stock Ledger Entry", "report"),
    params=(
        Param("as_of", "As on", "date"),
        Param("days", "No movement for (days)", "int", default=90),
    ),
)
async def slow_dead_stock(
    db: AsyncSession, company_id: uuid.UUID, *, as_of: date | None = None, days: int = 90
) -> ReportResult:
    today = date.today()
    as_of = as_of or today
    if days < 1:
        raise ValidationError("days must be at least 1")

    balances = await stock_reports.stock_balance(db, company_id, as_of=None if as_of >= today else as_of)
    on_hand: dict[uuid.UUID, list] = defaultdict(lambda: [ZERO, ZERO])
    for b in balances:
        on_hand[b.item_id][0] += b.actual_qty
        on_hand[b.item_id][1] += b.stock_value

    movement = {
        item_id: (last_out, first_seen)
        for item_id, last_out, first_seen in (
            await db.execute(
                select(
                    StockLedgerEntry.item_id,
                    func.max(StockLedgerEntry.posting_date).filter(
                        StockLedgerEntry.actual_qty < 0, StockLedgerEntry.is_cancellation.is_(False)
                    ),
                    func.min(StockLedgerEntry.posting_date),
                )
                .where(StockLedgerEntry.company_id == company_id, StockLedgerEntry.posting_date <= as_of)
                .group_by(StockLedgerEntry.item_id)
            )
        ).all()
    }
    items = {
        i.id: (i, g)
        for i, g in (
            await db.execute(
                select(Item, ItemGroup.item_group_name)
                .outerjoin(ItemGroup, ItemGroup.id == Item.item_group_id)
                .where(Item.company_id == company_id, Item.id.in_(list(on_hand)))
            )
        ).all()
    } if on_hand else {}

    rows, locked, dead_value = [], ZERO, ZERO
    for item_id, (quantity, stock_value) in on_hand.items():
        if quantity <= ZERO or item_id not in movement:
            continue
        last_out, first_seen = movement[item_id]
        idle = (as_of - (last_out or first_seen)).days
        if idle < days:
            continue
        item, group = items[item_id]
        locked += stock_value
        if idle >= _DEAD_AFTER_DAYS:
            dead_value += stock_value
        rows.append(
            {
                "item_code": item.item_code,
                "item_name": item.item_name,
                "item_group": group,
                "qty": quantity,
                "stock_value": money(stock_value),
                "last_outflow_date": last_out,
                "days_idle": idle,
                "suggested_action": (
                    "Dead stock: consider liquidation, return to supplier or write-off"
                    if idle >= _DEAD_AFTER_DAYS
                    else "Never issued since it arrived: check it is still needed"
                    if last_out is None
                    else "Slow-moving: promote it or stop reordering"
                ),
            }
        )
    rows.sort(key=lambda r: (-r["stock_value"], r["item_code"]))
    return ReportResult(
        id="slow-dead-stock",
        title="Slow-Moving & Dead Stock",
        as_of=as_of,
        filters={"days": days},
        columns=[
            Column(key="item_code", label="Code"),
            Column(key="item_name", label="Item"),
            Column(key="item_group", label="Group"),
            Column(key="qty", label="Qty", type="qty"),
            Column(key="stock_value", label="Value locked", type="money"),
            Column(key="last_outflow_date", label="Last outflow", type="date"),
            Column(key="days_idle", label="Days idle", type="int"),
            Column(key="suggested_action", label="Suggested action"),
        ],
        rows=rows,
        totals={
            "items": len(rows),
            "value_locked": money(locked),
            "dead_stock_value": money(dead_value),
        },
        notes=[
            f"Idle days = days since the last stock outflow (issue, delivery, consumption), or since the first "
            f"stock entry if it has never gone out. Listed when idle for {days} days or more.",
            f"Dead stock = idle {_DEAD_AFTER_DAYS} days or more. Suggested actions follow that rule only.",
            "Transfers between warehouses count as an outflow, so a recently transferred item is not flagged.",
        ],
        chart=ChartHint(kind="bar", x="item_name", y=["stock_value"]),
    )


# --- F7 Batch Expiry --------------------------------------------------------------------


@register_report(
    id="batch-expiry",
    title="Batch Expiry",
    description="Batches expiring within a number of days, or already expired, with the item's "
    "stock on hand. Quantity per batch is not tracked.",
    category="Inventory",
    permission=("Stock Ledger Entry", "report"),
    params=(
        Param("as_of", "As on", "date"),
        Param("days", "Expiring within (days)", "int", default=90),
        Param("include_expired", "Include already expired", "bool", default=True),
    ),
)
async def batch_expiry(
    db: AsyncSession,
    company_id: uuid.UUID,
    *,
    as_of: date | None = None,
    days: int = 90,
    include_expired: bool = True,
) -> ReportResult:
    as_of = as_of or date.today()
    if days < 1:
        raise ValidationError("days must be at least 1")

    stmt = (
        select(Batch, Item.item_code, Item.item_name)
        .join(Item, Item.id == Batch.item_id)
        .where(
            Batch.company_id == company_id,
            Batch.disabled.is_(False),
            Batch.expiry_date.is_not(None),
            Batch.expiry_date <= as_of + timedelta(days=days),
        )
        .order_by(Batch.expiry_date, Item.item_code, Batch.batch_no)
    )
    if not include_expired:
        stmt = stmt.where(Batch.expiry_date >= as_of)
    batches = (await db.execute(stmt)).all()

    stock = {
        item_id: (Decimal(q), Decimal(v))
        for item_id, q, v in (
            await db.execute(
                select(Bin.item_id, func.sum(Bin.actual_qty), func.sum(Bin.stock_value))
                .where(Bin.company_id == company_id)
                .group_by(Bin.item_id)
            )
        ).all()
    }

    rows, expired, within_30, exposed_items = [], 0, 0, set()
    for batch, code, name in batches:
        left = (batch.expiry_date - as_of).days
        if left < 0:
            status, expired = "Expired", expired + 1
        elif left <= 30:
            status, within_30 = "Within 30 days", within_30 + 1
        elif left <= 60:
            status = "Within 60 days"
        else:
            status = "Within 90 days" if left <= 90 else f"Within {days} days"
        qty, value = stock.get(batch.item_id, (ZERO, ZERO))
        exposed_items.add(batch.item_id)
        rows.append(
            {
                "batch_no": batch.batch_no,
                "item_code": code,
                "item_name": name,
                "expiry_date": batch.expiry_date,
                "days_left": left,
                "status": status,
                "item_stock_qty": qty,
                "item_stock_value": money(value),
            }
        )
    exposure = sum((stock.get(i, (ZERO, ZERO))[1] for i in exposed_items), ZERO)
    return ReportResult(
        id="batch-expiry",
        title="Batch Expiry",
        as_of=as_of,
        filters={"days": days, "include_expired": include_expired},
        columns=[
            Column(key="batch_no", label="Batch"),
            Column(key="item_code", label="Code"),
            Column(key="item_name", label="Item"),
            Column(key="expiry_date", label="Expires", type="date"),
            Column(key="days_left", label="Days left", type="int"),
            Column(key="status", label="Status"),
            Column(key="item_stock_qty", label="Item stock (all batches)", type="qty"),
            Column(key="item_stock_value", label="Item stock value", type="money"),
        ],
        rows=rows,
        totals={
            "batches": len(rows),
            "expired": expired,
            "within_30_days": within_30,
            "item_stock_value_at_risk": money(exposure),
        },
        notes=[
            "OptiERP does not keep a balance per batch, so the stock shown is the item's TOTAL across all "
            "batches and warehouses. How much of it sits in the expiring batch cannot be shown.",
            "Item stock value at risk is therefore an upper limit: the value of every item that has a batch "
            "listed, counted once.",
            "Days left is negative for batches that have already expired. Disabled batches and batches with no "
            "expiry date are left out.",
        ],
    )
