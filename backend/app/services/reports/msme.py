"""C8 MSME 45-day Payment Tracker.

Micro and Small suppliers must be paid within 45 days of the day the bill is accepted (MSMED Act),
and s.43B(h) of the Income-tax Act disallows the expense in the year if it is paid later. The
tracker lists their unpaid bills against that deadline and the bills already paid late.
"""

import uuid
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.accounts import PaymentEntry, PaymentEntryReference, PurchaseInvoice
from app.models.buying import Supplier
from app.schemas.report_envelope import Column, DrillLink, ReportResult
from app.services.reports import common
from app.services.reports.common import ZERO, money
from app.services.reports.registry import Param, register_report

LIMIT_DAYS = 45
COVERED = ("Micro", "Small")
_SOON_DAYS = 7


def _deadline(accepted: date, due_date: date | None) -> date:
    """45 days from acceptance, or the bill's own due date when that is sooner (an agreed shorter term)."""
    limit = accepted + timedelta(days=LIMIT_DAYS)
    return min(limit, due_date) if due_date else limit


@register_report(
    id="msme-payment-tracker",
    title="MSME 45-day Payment Tracker",
    description="Unpaid bills from Micro and Small suppliers against the 45-day payment deadline, plus bills "
    "already paid late this financial year — the amounts s.43B(h) puts at risk.",
    category="Purchasing & suppliers",
    permission=("Purchase Invoice", "report"),
    params=(
        Param("as_of", "As on", "date"),
        Param("include_paid_late", "Include bills paid late this year", "bool", default=True),
    ),
)
async def msme_payment_tracker(
    db: AsyncSession, company_id: uuid.UUID, *, as_of: date | None = None, include_paid_late: bool = True
) -> ReportResult:
    as_of = as_of or date.today()
    year = common.indian_fy(as_of)

    covered = (
        await db.execute(
            select(func.count()).where(
                Supplier.company_id == company_id,
                Supplier.disabled.is_(False),
                Supplier.msme_category.in_(COVERED),
            )
        )
    ).scalar_one()
    uncategorised = (
        await db.execute(
            select(func.count()).where(
                Supplier.company_id == company_id, Supplier.disabled.is_(False), Supplier.msme_category.is_(None)
            )
        )
    ).scalar_one()

    last_paid = (
        select(
            PaymentEntryReference.reference_id.label("invoice_id"),
            func.max(PaymentEntry.posting_date).label("paid_on"),
        )
        .join(PaymentEntry, PaymentEntry.id == PaymentEntryReference.payment_entry_id)
        .where(
            PaymentEntryReference.reference_doctype == "Purchase Invoice",
            PaymentEntry.docstatus == 1,
            PaymentEntry.payment_type == "Pay",
        )
        .group_by(PaymentEntryReference.reference_id)
        .subquery()
    )
    bills = (
        await db.execute(
            select(PurchaseInvoice, Supplier, last_paid.c.paid_on)
            .join(Supplier, Supplier.id == PurchaseInvoice.supplier_id)
            .outerjoin(last_paid, last_paid.c.invoice_id == PurchaseInvoice.id)
            .where(
                PurchaseInvoice.company_id == company_id,
                PurchaseInvoice.docstatus == 1,
                PurchaseInvoice.is_return.is_(False),
                PurchaseInvoice.is_opening.is_(False),
                PurchaseInvoice.posting_date <= as_of,
                Supplier.msme_category.in_(COVERED),
            )
        )
    ).all()

    rows, overdue_amount, soon_amount, late_amount = [], ZERO, ZERO, ZERO
    open_count = overdue_count = late_count = 0
    for inv, supplier, paid_on in bills:
        accepted = inv.bill_date or inv.posting_date
        deadline = _deadline(accepted, inv.due_date)
        base = {
            "invoice_id": str(inv.id),
            "supplier_name": supplier.supplier_name,
            "msme_category": supplier.msme_category,
            "udyam_number": supplier.udyam_number,
            "invoice_no": inv.name,
            "bill_no": inv.bill_no,
            "accepted_on": accepted,
            "deadline": deadline,
        }
        if inv.outstanding_amount > 0:
            left = (deadline - as_of).days
            open_count += 1
            if left < 0:
                status, overdue_count = "Overdue", overdue_count + 1
                overdue_amount += inv.outstanding_amount
            elif left <= _SOON_DAYS:
                status = f"Due within {_SOON_DAYS} days"
                soon_amount += inv.outstanding_amount
            else:
                status = "Within limit"
            rows.append({**base, "amount": money(inv.outstanding_amount), "days_left": left, "status": status})
        elif include_paid_late and paid_on and paid_on > deadline and year.from_date <= paid_on <= year.to_date:
            late_count += 1
            late_amount += inv.base_grand_total
            rows.append({
                **base, "amount": money(inv.base_grand_total), "days_left": -(paid_on - deadline).days,
                "status": f"Paid late on {paid_on:%d-%m-%Y}",
            })
    # Overdue first (worst first), then by how soon the deadline falls; paid-late bills last.
    rank = {"Overdue": 0}
    rows.sort(key=lambda r: (r["status"].startswith("Paid late"), rank.get(r["status"], 1), r["days_left"], r["supplier_name"]))

    return ReportResult(
        id="msme-payment-tracker",
        title="MSME 45-day Payment Tracker",
        as_of=as_of,
        filters={"include_paid_late": include_paid_late, "financial_year_from": year.from_date, "financial_year_to": year.to_date},
        columns=[
            Column(key="supplier_name", label="Supplier"),
            Column(key="msme_category", label="Category"),
            Column(key="invoice_no", label="Bill"),
            Column(key="bill_no", label="Supplier's bill no."),
            Column(key="accepted_on", label="Accepted on", type="date"),
            Column(key="deadline", label="Pay by", type="date"),
            Column(key="amount", label="Amount", type="money"),
            Column(key="days_left", label="Days left", type="int"),
            Column(key="status", label="Status"),
        ],
        rows=rows,
        totals={
            "msme_suppliers": covered,
            "open_bills": open_count,
            "overdue_bills": overdue_count,
            "overdue_amount": money(overdue_amount),
            "due_soon_amount": money(soon_amount),
            "paid_late_bills": late_count,
            "paid_late_amount": money(late_amount),
        },
        total_types={
            "msme_suppliers": "int", "open_bills": "int", "overdue_bills": "int", "paid_late_bills": "int",
        },
        notes=[
            f"Covers suppliers marked Micro or Small on the supplier master ({covered} active). Medium suppliers are "
            f"not covered by the 45-day rule. {uncategorised} active supplier(s) have no MSME category set and are "
            "not checked — mark them on the supplier master.",
            f"Pay by = {LIMIT_DAYS} days after the supplier's bill date (the posting date if no bill date is entered), "
            "or the bill's own due date when that is sooner. The shorter 15-day limit that applies when there is no "
            "written agreement is not applied.",
            "Overdue = pay-by date has passed and a balance is unpaid; amounts unpaid past the date at year-end are "
            "the amounts s.43B(h) disallows until they are paid. Days left is negative once late.",
            f"Paid late = fully paid by a payment entry after the pay-by date, with the last payment in the financial "
            f"year {year.from_date:%d-%m-%Y} to {year.to_date:%d-%m-%Y}. Bills settled by journal or debit note have no "
            "payment date and are not listed.",
            "Interest on delayed payment (three times the RBI bank rate, compounded monthly, under s.16 of the Act) is "
            "not calculated.",
        ],
        drill=[DrillLink(label="Purchase Invoice", doctype="Purchase Invoice", id_key="invoice_id")],
    )
