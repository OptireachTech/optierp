"""Purchasing & supplier reports: open purchase orders and the payables due schedule."""

import uuid
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ValidationError
from app.models.accounts import PurchaseInvoice
from app.models.buying import PurchaseOrder, Supplier
from app.schemas.report_envelope import ChartHint, Column, DrillLink, ReportResult
from app.services.reports.common import HUNDRED, ZERO, money
from app.services.reports.registry import Param, register_report


# --- C3 Open Purchase Orders ------------------------------------------------------------


@register_report(
    id="open-purchase-orders",
    title="Open Purchase Orders",
    description="Submitted purchase orders still to receive or bill, by expected receipt date, "
    "with the value still to receive and which are overdue.",
    category="Purchasing & suppliers",
    permission=("Purchase Order", "report"),
    params=(
        Param("as_of", "As on", "date"),
        Param("only_overdue", "Only overdue orders", "bool", default=False),
    ),
)
async def open_purchase_orders(
    db: AsyncSession, company_id: uuid.UUID, *, as_of: date | None = None, only_overdue: bool = False
) -> ReportResult:
    as_of = as_of or date.today()
    orders = (
        await db.execute(
            select(PurchaseOrder, Supplier.supplier_name)
            .join(Supplier, Supplier.id == PurchaseOrder.supplier_id)
            .where(
                PurchaseOrder.company_id == company_id,
                PurchaseOrder.docstatus == 1,
                PurchaseOrder.status.notin_(("Closed", "Completed")),
            )
            .order_by(PurchaseOrder.schedule_date.asc().nulls_last(), PurchaseOrder.name)
        )
    ).all()

    out, to_receive, to_bill, overdue_value = [], ZERO, ZERO, ZERO
    for po, supplier_name in orders:
        pending_receipt = po.base_grand_total * (HUNDRED - po.per_received) / HUNDRED
        pending_billing = po.base_grand_total * (HUNDRED - po.per_billed) / HUNDRED
        days_overdue = (
            (as_of - po.schedule_date).days
            if po.schedule_date and po.schedule_date < as_of and po.per_received < HUNDRED
            else 0
        )
        if only_overdue and days_overdue <= 0:
            continue
        to_receive += pending_receipt
        to_bill += pending_billing
        if days_overdue > 0:
            overdue_value += pending_receipt
        out.append(
            {
                "order_id": str(po.id),
                "order_no": po.name,
                "supplier_name": supplier_name,
                "order_date": po.posting_date,
                "expected_date": po.schedule_date,
                "order_value": money(po.base_grand_total),
                "per_received": money(po.per_received),
                "per_billed": money(po.per_billed),
                "pending_receipt_value": money(pending_receipt),
                "pending_billing_value": money(pending_billing),
                "days_overdue": days_overdue,
                "status": po.status,
            }
        )
    return ReportResult(
        id="open-purchase-orders",
        title="Open Purchase Orders",
        as_of=as_of,
        filters={"only_overdue": only_overdue},
        columns=[
            Column(key="order_no", label="Order"),
            Column(key="supplier_name", label="Supplier"),
            Column(key="order_date", label="Order date", type="date"),
            Column(key="expected_date", label="Expected", type="date"),
            Column(key="order_value", label="Order value", type="money"),
            Column(key="per_received", label="Received", type="percent"),
            Column(key="per_billed", label="Billed", type="percent"),
            Column(key="pending_receipt_value", label="Still to receive", type="money"),
            Column(key="days_overdue", label="Days overdue", type="int"),
            Column(key="status", label="Status"),
        ],
        rows=out,
        totals={
            "open_orders": len(out),
            "still_to_receive": money(to_receive),
            "still_to_bill": money(to_bill),
            "overdue_orders": sum(1 for r in out if r["days_overdue"] > 0),
            "overdue_value_to_receive": money(overdue_value),
        },
        notes=[
            "Open = submitted and not closed or completed. Still to receive = order value × (100 − % received) ÷ 100; "
            "still to bill uses % billed.",
            "Overdue = expected receipt date has passed and the order is not fully received; days overdue counts "
            "from the expected date to the 'as on' date.",
            "Orders with no expected date are listed last and are never counted as overdue.",
        ],
        drill=[DrillLink(label="Purchase Order", doctype="Purchase Order", id_key="order_id")],
    )


# --- C7 Payables Due Schedule -----------------------------------------------------------


@register_report(
    id="payables-due-schedule",
    title="Payables Due Schedule",
    description="What you owe suppliers, grouped by the week it falls due, with the overdue amount "
    "separate — for planning the payment run.",
    category="Purchasing & suppliers",
    permission=("Purchase Invoice", "report"),
    params=(
        Param("as_of", "As on", "date"),
        Param("weeks", "Weeks ahead", "int", default=8),
    ),
)
async def payables_due_schedule(
    db: AsyncSession, company_id: uuid.UUID, *, as_of: date | None = None, weeks: int = 8
) -> ReportResult:
    as_of = as_of or date.today()
    if not 1 <= weeks <= 52:
        raise ValidationError("weeks must be between 1 and 52")

    due = func.coalesce(PurchaseInvoice.due_date, PurchaseInvoice.posting_date)
    rows = (
        await db.execute(
            select(due, func.sum(PurchaseInvoice.outstanding_amount), func.count())
            .where(
                PurchaseInvoice.company_id == company_id,
                PurchaseInvoice.docstatus == 1,
                PurchaseInvoice.outstanding_amount > 0,
            )
            .group_by(due)
        )
    ).all()

    horizon_end = as_of + timedelta(days=7 * weeks - 1)
    buckets: list[dict] = [
        {"bucket": "Overdue", "from_date": None, "to_date": as_of - timedelta(days=1)}
    ]
    for k in range(weeks):
        start = as_of + timedelta(days=7 * k)
        buckets.append(
            {
                "bucket": "Due this week" if k == 0 else f"Week {k + 1}",
                "from_date": start,
                "to_date": start + timedelta(days=6),
            }
        )
    buckets.append({"bucket": "Later", "from_date": horizon_end + timedelta(days=1), "to_date": None})

    amounts: dict[int, Decimal] = defaultdict(Decimal)
    counts: dict[int, int] = defaultdict(int)
    for due_date, amount, n in rows:
        if due_date < as_of:
            i = 0
        elif due_date > horizon_end:
            i = len(buckets) - 1
        else:
            i = 1 + (due_date - as_of).days // 7
        amounts[i] += Decimal(amount)
        counts[i] += n

    out = [
        {**b, "invoices": counts[i], "amount": money(amounts[i])} for i, b in enumerate(buckets)
    ]
    total = sum(amounts.values(), ZERO)
    return ReportResult(
        id="payables-due-schedule",
        title="Payables Due Schedule",
        as_of=as_of,
        filters={"weeks": weeks},
        columns=[
            Column(key="bucket", label="Due"),
            Column(key="from_date", label="From", type="date"),
            Column(key="to_date", label="To", type="date"),
            Column(key="invoices", label="Invoices", type="int"),
            Column(key="amount", label="Amount", type="money"),
        ],
        rows=out,
        totals={
            "total_payable": money(total),
            "overdue": money(amounts[0]),
            "due_this_week": money(amounts[1]),
            "due_next_4_weeks": money(sum((amounts[i] for i in range(1, min(weeks, 4) + 1)), ZERO)),
        },
        notes=[
            "Amount = unpaid balance of submitted purchase invoices, grouped by due date "
            "(invoice date when no due date is set).",
            "Weeks run in 7-day blocks from the 'as on' date. Debit notes and unallocated payments are not "
            "netted off — see Unallocated / Advance Payments.",
            "Early-payment discounts are not tracked, so none are shown.",
            "Balances are as they stand now; the 'as on' date only moves the week boundaries.",
        ],
        chart=ChartHint(kind="bar", x="bucket", y=["amount"]),
    )
