"""The purchasing document chain: order -> receipt -> invoice.

C5 Supplier Delivery Performance, C6 Goods Received Not Billed (and billed not received) and C4 Purchase Price Variance.
Links come from the documents themselves (the order-item and receipt-item links on receipt and invoice lines).
"""

import uuid
from collections import defaultdict
from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ValidationError
from app.models.accounts import PurchaseInvoice, PurchaseInvoiceItem
from app.models.buying import PurchaseOrder, PurchaseOrderItem, Supplier
from app.models.stock import Item, PurchaseReceipt, PurchaseReceiptItem
from app.schemas.report_envelope import ChartHint, Column, ReportResult
from app.services.reports import common
from app.services.reports.common import ZERO, money
from app.services.reports.registry import Param, register_report

_DUST = Decimal("0.005")


def _round(value: Decimal | None) -> Decimal | None:
    return None if value is None else money(value)


def _period(from_date: date | None, to_date: date | None) -> tuple[date, date]:
    to_date = to_date or date.today()
    from_date = from_date or common.indian_fy(to_date).from_date
    if from_date > to_date:
        raise ValidationError("from_date must be on or before to_date")
    return from_date, to_date


# --- C5 Supplier Delivery Performance --------------------------------------------------------


@register_report(
    id="supplier-delivery-performance",
    title="Supplier Delivery Performance",
    description="Receipts against the date each purchase order promised: the share on time, how late the rest were and "
    "the actual lead time, by supplier or item.",
    category="Purchasing & suppliers",
    permission=("Purchase Receipt", "report"),
    params=(
        Param("from_date", "From", "date"),
        Param("to_date", "To", "date"),
        Param("group_by", "Break down by", "str", default="supplier", choices=("supplier", "item")),
    ),
)
async def supplier_delivery_performance(
    db: AsyncSession, company_id: uuid.UUID, *, from_date: date | None = None, to_date: date | None = None,
    group_by: str = "supplier",
) -> ReportResult:
    from_date, to_date = _period(from_date, to_date)
    if group_by not in ("supplier", "item"):
        raise ValidationError("group_by must be one of: supplier, item")
    promised = func.coalesce(PurchaseOrderItem.schedule_date, PurchaseOrder.schedule_date)
    lines = (
        await db.execute(
            select(Supplier.supplier_name, func.coalesce(Item.item_name, "(unnamed item)"), Item.lead_time_days,
                   PurchaseReceipt.posting_date, PurchaseOrder.posting_date, promised)
            .select_from(PurchaseReceiptItem)
            .join(PurchaseReceipt, PurchaseReceipt.id == PurchaseReceiptItem.receipt_id)
            .join(PurchaseOrderItem, PurchaseOrderItem.id == PurchaseReceiptItem.purchase_order_item_id)
            .join(PurchaseOrder, PurchaseOrder.id == PurchaseOrderItem.order_id)
            .join(Supplier, Supplier.id == PurchaseReceipt.supplier_id)
            .join(Item, Item.id == PurchaseReceiptItem.item_id)
            .where(PurchaseReceipt.company_id == company_id, PurchaseReceipt.docstatus == 1, PurchaseReceipt.is_return.is_(False),
                   PurchaseReceipt.posting_date >= from_date, PurchaseReceipt.posting_date <= to_date)
        )
    ).all()
    groups: dict[str, dict] = defaultdict(
        lambda: {"lines": 0, "on_time": 0, "late": 0, "late_days": 0, "worst": 0, "no_promise": 0, "lead_days": 0, "lead_n": 0, "promised_lead": None}
    )
    for supplier, item, item_lead, received, ordered, due in lines:
        g = groups[supplier if group_by == "supplier" else item]
        g["lead_days"] += (received - ordered).days
        g["lead_n"] += 1
        if group_by == "item" and item_lead:
            g["promised_lead"] = item_lead
        if due is None:
            g["no_promise"] += 1
            continue
        g["lines"] += 1
        late = (received - due).days
        if late > 0:
            g["late"] += 1
            g["late_days"] += late
            g["worst"] = max(g["worst"], late)
        else:
            g["on_time"] += 1
    rows = [
        {
            "name": name, "lines": g["lines"], "on_time": g["on_time"], "late": g["late"],
            "on_time_pct": _round(common.pct(Decimal(g["on_time"]), Decimal(g["lines"]))),
            "avg_days_late": None if not g["late"] else money(Decimal(g["late_days"]) / g["late"]),
            "worst_days_late": g["worst"],
            "avg_lead_days": None if not g["lead_n"] else money(Decimal(g["lead_days"]) / g["lead_n"]),
            "item_lead_time": g["promised_lead"], "no_promise": g["no_promise"],
        }
        for name, g in groups.items()
    ]
    rows.sort(key=lambda r: (r["on_time_pct"] is None, r["on_time_pct"] or ZERO, r["name"]))
    all_lines = sum(g["lines"] for g in groups.values())
    all_on_time = sum(g["on_time"] for g in groups.values())
    columns = [
        Column(key="name", label="Supplier" if group_by == "supplier" else "Item"),
        Column(key="lines", label="Receipt lines", type="int"),
        Column(key="on_time", label="On time", type="int"),
        Column(key="late", label="Late", type="int"),
        Column(key="on_time_pct", label="% on time", type="percent"),
        Column(key="avg_days_late", label="Average days late", type="qty"),
        Column(key="worst_days_late", label="Worst (days late)", type="int"),
        Column(key="avg_lead_days", label="Average lead time (days)", type="qty"),
        Column(key="item_lead_time", label="Item's set lead time (days)", type="int"),
        Column(key="no_promise", label="No promised date", type="int"),
    ]
    return ReportResult(
        id="supplier-delivery-performance",
        title="Supplier Delivery Performance",
        from_date=from_date,
        to_date=to_date,
        filters={"group_by": group_by},
        columns=columns,
        rows=rows,
        totals={
            "receipt_lines": all_lines, "on_time": all_on_time, "late": all_lines - all_on_time,
            "on_time_pct": _round(common.pct(Decimal(all_on_time), Decimal(all_lines))),
        },
        total_types={"receipt_lines": "int", "on_time": "int", "late": "int", "on_time_pct": "percent"},
        notes=[
            "Each line of a submitted purchase receipt dated in the period that comes from a purchase order line is compared "
            "with that line's expected date (the order's date when the line has none). On time = received on or before it.",
            "Lead time = days from the purchase order date to the receipt date. The item's own lead time (set on the item "
            "master) is shown when you break down by item, for comparison. Receipts without an order and returns are not tested.",
            "Lines are counted, not quantities or values. Least punctual first.",
        ],
        chart=ChartHint(kind="bar", x="name", y=["on_time_pct"]),
    )


# --- C6 Goods Received Not Billed ------------------------------------------------------------


@register_report(
    id="goods-received-not-billed",
    title="Goods Received Not Billed",
    description="Stock you have received but not yet been billed for (the accrual to book), or the other way round: "
    "invoices for stock with no receipt linked.",
    category="Purchasing & suppliers",
    permission=("Purchase Receipt", "report"),
    params=(
        Param("as_of", "As on", "date"),
        Param("view", "Show", "str", default="received_not_billed", choices=("received_not_billed", "billed_not_received")),
    ),
)
async def goods_received_not_billed(
    db: AsyncSession, company_id: uuid.UUID, *, as_of: date | None = None, view: str = "received_not_billed"
) -> ReportResult:
    as_of = as_of or date.today()
    if view not in ("received_not_billed", "billed_not_received"):
        raise ValidationError("view must be one of: received_not_billed, billed_not_received")
    if view == "received_not_billed":
        unbilled = PurchaseReceiptItem.qty - PurchaseReceiptItem.billed_qty
        found = (
            await db.execute(
                select(PurchaseReceipt.name, PurchaseReceipt.posting_date, Supplier.supplier_name,
                       func.coalesce(Item.item_name, "(unnamed item)"), PurchaseReceiptItem.qty, PurchaseReceiptItem.billed_qty,
                       PurchaseReceiptItem.base_rate)
                .select_from(PurchaseReceiptItem)
                .join(PurchaseReceipt, PurchaseReceipt.id == PurchaseReceiptItem.receipt_id)
                .join(Supplier, Supplier.id == PurchaseReceipt.supplier_id)
                .join(Item, Item.id == PurchaseReceiptItem.item_id)
                .where(PurchaseReceipt.company_id == company_id, PurchaseReceipt.docstatus == 1,
                       PurchaseReceipt.is_return.is_(False), PurchaseReceipt.posting_date <= as_of, unbilled > _DUST)
                .order_by(PurchaseReceipt.posting_date, PurchaseReceipt.name)
            )
        ).all()
        rows = []
        for number, day, supplier, item, qty, billed, rate in found:
            open_qty = Decimal(qty) - Decimal(billed)
            rows.append(
                {
                    "document_no": number, "posting_date": day, "supplier": supplier, "item": item, "received_qty": Decimal(qty),
                    "billed_qty": Decimal(billed), "unbilled_qty": open_qty, "rate": money(Decimal(rate)),
                    "unbilled_value": money(open_qty * Decimal(rate)), "age_days": (as_of - day).days,
                }
            )
        columns = [
            Column(key="document_no", label="Receipt"),
            Column(key="posting_date", label="Date", type="date"),
            Column(key="supplier", label="Supplier"),
            Column(key="item", label="Item"),
            Column(key="received_qty", label="Received qty", type="qty"),
            Column(key="billed_qty", label="Billed qty", type="qty"),
            Column(key="unbilled_qty", label="Not billed qty", type="qty"),
            Column(key="rate", label="Rate", type="money"),
            Column(key="unbilled_value", label="Not billed value", type="money"),
            Column(key="age_days", label="Age (days)", type="int"),
        ]
        total = sum((r["unbilled_value"] for r in rows), ZERO)
        totals = {
            "lines": len(rows), "unbilled_value": money(total),
            "older_than_30_days": money(sum((r["unbilled_value"] for r in rows if r["age_days"] > 30), ZERO)),
            "oldest_days": max((r["age_days"] for r in rows), default=None),
        }
        notes = [
            "Not billed = the received quantity less the quantity covered by submitted purchase invoices linked to the "
            "receipt line, at the receipt rate in company currency. This is the liability to accrue for goods received before the bill.",
            "Linked means the invoice line points to the receipt line; an invoice entered without that link leaves the "
            "receipt looking unbilled. Balances are as they stand now; the 'as on' date selects receipts up to that date.",
        ]
    else:
        found = (
            await db.execute(
                select(PurchaseInvoice.name, PurchaseInvoice.posting_date, Supplier.supplier_name, Item.item_name,
                       PurchaseInvoiceItem.qty, PurchaseInvoiceItem.base_net_amount)
                .select_from(PurchaseInvoiceItem)
                .join(PurchaseInvoice, PurchaseInvoice.id == PurchaseInvoiceItem.invoice_id)
                .join(Supplier, Supplier.id == PurchaseInvoice.supplier_id)
                .join(Item, Item.id == PurchaseInvoiceItem.item_id)
                .where(PurchaseInvoice.company_id == company_id, PurchaseInvoice.docstatus == 1,
                       PurchaseInvoice.is_return.is_(False), PurchaseInvoice.is_opening.is_(False),
                       PurchaseInvoice.posting_date <= as_of,
                       Item.is_stock_item.is_(True), PurchaseInvoiceItem.purchase_receipt_item_id.is_(None))
                .order_by(PurchaseInvoice.posting_date, PurchaseInvoice.name)
            )
        ).all()
        rows = [
            {"document_no": number, "posting_date": day, "supplier": supplier, "item": item, "qty": Decimal(qty),
             "amount": money(Decimal(amount)), "age_days": (as_of - day).days}
            for number, day, supplier, item, qty, amount in found
        ]
        columns = [
            Column(key="document_no", label="Purchase invoice"),
            Column(key="posting_date", label="Date", type="date"),
            Column(key="supplier", label="Supplier"),
            Column(key="item", label="Item"),
            Column(key="qty", label="Billed qty", type="qty"),
            Column(key="amount", label="Billed value", type="money"),
            Column(key="age_days", label="Age (days)", type="int"),
        ]
        total = sum((r["amount"] for r in rows), ZERO)
        totals = {
            "lines": len(rows), "billed_value": money(total),
            "older_than_30_days": money(sum((r["amount"] for r in rows if r["age_days"] > 30), ZERO)),
            "oldest_days": max((r["age_days"] for r in rows), default=None),
        }
        notes = [
            "Lists lines of submitted purchase invoices for stock items that are not linked to any "
            "purchase receipt line: you have been billed, but no matching receipt of the goods is recorded.",
            "The goods may simply not have arrived yet, or may have been received without linking the invoice. Service and "
            "non-stock lines, returns and opening invoices are not listed.",
        ]
    return ReportResult(
        id="goods-received-not-billed",
        title="Goods Received Not Billed" if view == "received_not_billed" else "Billed Not Received",
        as_of=as_of,
        filters={"view": view},
        columns=columns,
        rows=rows,
        totals=totals,
        total_types={"lines": "int", "oldest_days": "int"},
        notes=notes,
    )


# --- C4 Purchase Price Variance --------------------------------------------------------------


@register_report(
    id="purchase-price-variance",
    title="Purchase Price Variance",
    description="For each item you buy: the lowest, highest, average and latest price paid, which suppliers charged what, "
    "and how much you would have saved buying everything at the lowest price.",
    category="Purchasing & suppliers",
    permission=("Purchase Invoice", "report"),
    params=(
        Param("from_date", "From", "date"),
        Param("to_date", "To", "date"),
        Param("top_n", "Show top", "int", default=50),
    ),
)
async def purchase_price_variance(
    db: AsyncSession, company_id: uuid.UUID, *, from_date: date | None = None, to_date: date | None = None, top_n: int = 50,
) -> ReportResult:
    from_date, to_date = _period(from_date, to_date)
    if top_n < 1:
        raise ValidationError("top_n must be at least 1")
    lines = (
        await db.execute(
            select(PurchaseInvoiceItem.item_id, Item.item_code, Item.item_name, Supplier.supplier_name, PurchaseInvoice.posting_date,
                   PurchaseInvoiceItem.qty, PurchaseInvoiceItem.base_net_amount)
            .select_from(PurchaseInvoiceItem)
            .join(PurchaseInvoice, PurchaseInvoice.id == PurchaseInvoiceItem.invoice_id)
            .join(Supplier, Supplier.id == PurchaseInvoice.supplier_id)
            .join(Item, Item.id == PurchaseInvoiceItem.item_id)
            .where(PurchaseInvoice.company_id == company_id, PurchaseInvoice.docstatus == 1, PurchaseInvoice.is_return.is_(False),
                   PurchaseInvoice.is_opening.is_(False), PurchaseInvoice.posting_date >= from_date,
                   PurchaseInvoice.posting_date <= to_date, PurchaseInvoiceItem.qty > 0)
            .order_by(PurchaseInvoice.posting_date, PurchaseInvoice.name)
        )
    ).all()
    by_item: dict[uuid.UUID, dict] = {}
    for item_id, code, name, supplier, day, qty, amount in lines:
        qty, amount = Decimal(qty), Decimal(amount)
        entry = by_item.setdefault(item_id, {"code": code, "name": name, "buys": []})
        entry["buys"].append((supplier, day, qty, amount, amount / qty))

    rows, total_saving, total_spend = [], ZERO, ZERO
    for entry in by_item.values():
        buys = entry["buys"]
        qty = sum((b[2] for b in buys), ZERO)
        spend = sum((b[3] for b in buys), ZERO)
        low = min(buys, key=lambda b: (b[4], b[0]))
        high = max(buys, key=lambda b: (b[4], b[0]))
        latest = buys[-1]  # ordered by date
        average = spend / qty
        saving = sum(((b[4] - low[4]) * b[2] for b in buys), ZERO)
        total_saving += saving
        total_spend += spend
        rows.append(
            {
                "item_code": entry["code"], "item_name": entry["name"], "suppliers": len({b[0] for b in buys}),
                "purchases": len(buys), "qty": qty, "lowest_rate": money(low[4]), "lowest_supplier": low[0],
                "highest_rate": money(high[4]), "highest_supplier": high[0], "average_rate": money(average),
                "latest_rate": money(latest[4]), "latest_date": latest[1],
                "spread_pct": _round(common.pct(high[4] - low[4], low[4])),
                "latest_vs_average_pct": _round(common.pct(latest[4] - average, average)),
                "potential_saving": money(saving),
            }
        )
    rows.sort(key=lambda r: (-r["potential_saving"], r["item_code"]))
    return ReportResult(
        id="purchase-price-variance",
        title="Purchase Price Variance",
        from_date=from_date,
        to_date=to_date,
        filters={"top_n": top_n},
        columns=[
            Column(key="item_code", label="Code"),
            Column(key="item_name", label="Item"),
            Column(key="suppliers", label="Suppliers", type="int"),
            Column(key="purchases", label="Purchase lines", type="int"),
            Column(key="qty", label="Qty bought", type="qty"),
            Column(key="lowest_rate", label="Lowest rate", type="money"),
            Column(key="lowest_supplier", label="Lowest from"),
            Column(key="highest_rate", label="Highest rate", type="money"),
            Column(key="highest_supplier", label="Highest from"),
            Column(key="average_rate", label="Average rate", type="money"),
            Column(key="latest_rate", label="Latest rate", type="money"),
            Column(key="latest_date", label="Latest on", type="date"),
            Column(key="spread_pct", label="Highest vs lowest", type="percent"),
            Column(key="latest_vs_average_pct", label="Latest vs average", type="percent"),
            Column(key="potential_saving", label="Saving at lowest rate", type="money"),
        ],
        rows=rows[:top_n],
        totals={"items": len(rows), "spend": money(total_spend), "potential_saving": money(total_saving),
                "potential_saving_pct": _round(common.pct(total_saving, total_spend))},
        total_types={"items": "int", "potential_saving_pct": "percent"},
        notes=[
            "Rates are the pre-tax rate per unit on submitted purchase invoice lines for items with an item record, in "
            "company currency; free-text lines have no item to compare. Debit notes and opening invoices are left out.",
            "Average rate = total spend ÷ total quantity. Latest = the most recent purchase line. Highest vs lowest and "
            "latest vs average are percentages of the lowest and average rate.",
            "Saving at lowest rate = what you would have saved if every unit had cost the lowest rate paid in the period. "
            "It ignores minimum order sizes, quality, delivery terms and price changes over time, so treat it as a pointer.",
            *([f"Showing the top {top_n} of {len(rows)}; the totals cover all items."] if len(rows) > top_n else []),
        ],
        chart=ChartHint(kind="bar", x="item_name", y=["lowest_rate", "average_rate", "highest_rate"]),
    )
