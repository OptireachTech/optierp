"""Executive reports: the owner's morning snapshot."""

import uuid
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func, literal, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.accounts import PaymentEntry, SalesInvoice
from app.models.selling import SalesOrder
from app.models.stock import DeliveryNote
from app.schemas.report_envelope import Column, ReportResult
from app.services.reports.common import money
from app.services.reports.registry import Param, register_report


ONE = literal(1)  # counting rows: sum of 1 per row


def _windows(as_of: date) -> list[tuple[str, date, date]]:
    return [
        ("today", as_of, as_of),
        ("yesterday", as_of - timedelta(days=1), as_of - timedelta(days=1)),
        ("month_to_date", as_of.replace(day=1), as_of),
    ]


async def _by_window(db: AsyncSession, date_col, amount, where, as_of: date) -> dict[str, Decimal]:
    """One query, three answers: ``amount`` summed over today, yesterday and month-to-date."""
    cols = [
        func.coalesce(func.sum(amount).filter((date_col >= start) & (date_col <= end)), 0)
        for _, start, end in _windows(as_of)
    ]
    row = (await db.execute(select(*cols).where(*where, date_col >= as_of.replace(day=1) - timedelta(days=1),
                                                date_col <= as_of))).one()
    return {name: Decimal(value) for (name, _, _), value in zip(_windows(as_of), row)}


@register_report(
    id="daily-flash",
    title="Daily Flash",
    description="A 30-second snapshot: sales, invoices, orders, deliveries, collections and "
    "payments for today, yesterday and the month so far.",
    category="Executive",
    permission=("Sales Invoice", "report"),
    params=(Param("as_of", "Day", "date"),),
)
async def daily_flash(
    db: AsyncSession, company_id: uuid.UUID, *, as_of: date | None = None
) -> ReportResult:
    as_of = as_of or date.today()

    si = (
        SalesInvoice.company_id == company_id,
        SalesInvoice.docstatus == 1,
        SalesInvoice.is_opening.is_(False),
    )
    sales = await _by_window(db, SalesInvoice.posting_date, SalesInvoice.base_net_total, si, as_of)
    invoices = await _by_window(
        db, SalesInvoice.posting_date, ONE, (*si, SalesInvoice.is_return.is_(False)), as_of
    )
    orders_where = (SalesOrder.company_id == company_id, SalesOrder.docstatus == 1)
    order_count = await _by_window(db, SalesOrder.posting_date, ONE, orders_where, as_of)
    order_value = await _by_window(db, SalesOrder.posting_date, SalesOrder.base_net_total, orders_where, as_of)
    deliveries = await _by_window(
        db, DeliveryNote.posting_date, ONE, (DeliveryNote.company_id == company_id, DeliveryNote.docstatus == 1), as_of,
    )
    pe = (PaymentEntry.company_id == company_id, PaymentEntry.docstatus == 1)
    collected = await _by_window(
        db, PaymentEntry.posting_date, PaymentEntry.received_amount * PaymentEntry.target_exchange_rate,
        (*pe, PaymentEntry.payment_type == "Receive"), as_of,
    )
    paid = await _by_window(
        db, PaymentEntry.posting_date, PaymentEntry.paid_amount * PaymentEntry.source_exchange_rate,
        (*pe, PaymentEntry.payment_type == "Pay"), as_of,
    )

    def row(label: str, kind: str, values: dict[str, Decimal]) -> dict:
        shown = (lambda v: int(v)) if kind == "int" else money
        return {"metric": label, "kind": kind, **{k: shown(v) for k, v in values.items()}}

    net_cash = {k: collected[k] - paid[k] for k in collected}
    rows = [
        row("Sales booked", "money", sales),
        row("Invoices raised", "int", invoices),
        row("New sales orders", "int", order_count),
        row("Order value booked", "money", order_value),
        row("Deliveries made", "int", deliveries),
        row("Collections received", "money", collected),
        row("Payments made", "money", paid),
        row("Collections less payments", "money", net_cash),
    ]
    return ReportResult(
        id="daily-flash",
        title="Daily Flash",
        as_of=as_of,
        columns=[
            Column(key="metric", label="Measure"),
            Column(key="today", label=f"Today ({as_of:%d-%m})", type="money", type_key="kind"),
            Column(key="yesterday", label="Yesterday", type="money", type_key="kind"),
            Column(key="month_to_date", label="Month to date", type="money", type_key="kind"),
        ],
        rows=rows,
        totals={"sales_today": money(sales["today"]), "collections_today": money(collected["today"])},
        notes=[
            "Sales booked = pre-tax value of submitted sales invoices (less credit notes) on the day; invoices "
            "raised counts invoices only, not credit notes.",
            "New sales orders and order value count submitted orders by order date; deliveries count submitted "
            "delivery notes.",
            "Collections and payments are submitted payment entries in company currency; transfers between "
            "your own accounts are not counted.",
            "'Today' is the day you choose; the numbers are as the books stand now, so late entries change them.",
        ],
    )
