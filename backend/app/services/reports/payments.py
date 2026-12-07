"""D6 Unallocated / Advance Payments: money received or paid that has not been matched to an invoice.

These are advances in practice: a customer who paid before invoicing, or a supplier paid ahead of the bill. Until they are
allocated, the customer's invoices still look unpaid and the supplier's bills still look due.
"""

import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ValidationError
from app.models.accounts import PaymentEntry
from app.models.buying import Supplier
from app.models.selling import Customer
from app.schemas.report_envelope import Column, ReportResult
from app.services.reports.common import ZERO, money
from app.services.reports.registry import Param, register_report

_DUST = Decimal("0.005")
_SIDES = {"all": ("Receive", "Pay"), "received": ("Receive",), "paid": ("Pay",)}


@register_report(
    id="unallocated-payments",
    title="Unallocated / Advance Payments",
    description="Payments received from customers or paid to suppliers that are not yet matched to an invoice, with how "
    "long they have been waiting.",
    category="Cash & liquidity",
    permission=("Payment Entry", "report"),
    params=(
        Param("as_of", "As on", "date"),
        Param("side", "Show", "str", default="all", choices=tuple(_SIDES)),
    ),
)
async def unallocated_payments(
    db: AsyncSession, company_id: uuid.UUID, *, as_of: date | None = None, side: str = "all"
) -> ReportResult:
    as_of = as_of or date.today()
    if side not in _SIDES:
        raise ValidationError(f"side must be one of: {', '.join(_SIDES)}")
    entries = (
        await db.execute(
            select(PaymentEntry)
            .where(
                PaymentEntry.company_id == company_id,
                PaymentEntry.docstatus == 1,
                PaymentEntry.payment_type.in_(_SIDES[side]),
                PaymentEntry.unallocated_amount > _DUST,
                PaymentEntry.posting_date <= as_of,
            )
            .order_by(PaymentEntry.posting_date, PaymentEntry.name)
        )
    ).scalars().all()

    customers = {
        i: n for i, n in (await db.execute(select(Customer.id, Customer.customer_name).where(Customer.company_id == company_id))).all()
    }
    suppliers = {
        i: n for i, n in (await db.execute(select(Supplier.id, Supplier.supplier_name).where(Supplier.company_id == company_id))).all()
    }
    rows = []
    totals = {"Receive": ZERO, "Pay": ZERO}
    for e in entries:
        received = e.payment_type == "Receive"
        names = customers if received else suppliers
        amount = Decimal(e.received_amount if received else e.paid_amount)
        unallocated = Decimal(e.unallocated_amount)
        totals[e.payment_type] += unallocated
        rows.append(
            {
                "payment_id": str(e.id),
                "posting_date": e.posting_date,
                "payment_no": e.name,
                "direction": "Received from customer" if received else "Paid to supplier",
                "party": names.get(e.party_id) if e.party_id else None,
                "amount": money(amount),
                "allocated": money(Decimal(e.total_allocated_amount)),
                "unallocated": money(unallocated),
                "age_days": (as_of - e.posting_date).days,
            }
        )
    rows.sort(key=lambda r: (-r["age_days"], r["payment_no"]))
    return ReportResult(
        id="unallocated-payments",
        title="Unallocated / Advance Payments",
        as_of=as_of,
        filters={"side": side},
        columns=[
            Column(key="posting_date", label="Date", type="date"),
            Column(key="payment_no", label="Payment"),
            Column(key="direction", label="Direction"),
            Column(key="party", label="Party"),
            Column(key="amount", label="Payment amount", type="money"),
            Column(key="allocated", label="Matched to invoices", type="money"),
            Column(key="unallocated", label="Not matched", type="money"),
            Column(key="age_days", label="Waiting (days)", type="int"),
        ],
        rows=rows,
        totals={
            "payments": len(rows),
            "received_not_matched": money(totals["Receive"]),
            "paid_not_matched": money(totals["Pay"]),
            "oldest_days": max((r["age_days"] for r in rows), default=None),
        },
        total_types={"payments": "int", "oldest_days": "int"},
        notes=[
            "Not matched = the part of a submitted payment entry not allocated to any invoice. Received amounts are "
            "customer advances (you owe the customer an invoice or a refund); paid amounts are supplier advances (the "
            "supplier owes you goods or a refund).",
            "Waiting (days) counts from the payment date to the 'as on' date. Balances are as they stand now: a payment "
            "matched later still shows here if you ask for an earlier date. Internal transfers between your own accounts "
            "are not listed.",
            "Amounts are in the payment's own currency; there is no conversion to company currency here.",
        ],
    )
