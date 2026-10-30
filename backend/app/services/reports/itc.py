"""I2 ITC at Risk: input tax credit booked on purchase bills that may have to be given back or never claimed.

Two risks can be read from the books alone:

* **Supplier GSTIN missing or invalid** — credit is only allowed on documents that appear in the
  recipient's GSTR-2B, and a supplier without a valid GSTIN cannot appear there. (Reverse-charge
  bills are different: credit is claimed on the recipient's own payment of tax.)
* **Unpaid after 180 days** — Rule 37 of the CGST Rules: the credit on a bill not paid to the supplier
  within 180 days of the invoice date must be reversed in proportion to the unpaid part.

Credit that is booked but missing from the supplier's GSTR-2B needs the portal file; that comparison is
the GSTR-2B Reconciliation screen.
"""

import uuid
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.exceptions import ValidationError
from app.models.accounts import Account, PurchaseInvoice
from app.schemas.report_envelope import Column, DrillLink, ReportResult
from app.services.gstr2b_recon import _books_itc
from app.services.reports.common import ZERO, money, safe_div
from app.services.reports.registry import Param, register_report

RULE_37_DAYS = 180
_WARN_DAYS = 30


def valid_gstin(value: str | None) -> bool:
    """15 characters is the portal's format; the checksum is not verified here."""
    g = (value or "").strip()
    return len(g) == 15 and g.isalnum()


@register_report(
    id="itc-at-risk",
    title="ITC at Risk",
    description="Input tax credit on purchase bills that may have to be reversed or cannot be claimed: "
    "suppliers without a valid GSTIN, and bills unpaid for more than 180 days.",
    category="Statutory",
    permission=("Purchase Invoice", "report"),
    params=(
        Param("as_of", "As on", "date"),
        Param("lookback_days", "Look back (days)", "int", default=730),
    ),
)
async def itc_at_risk(
    db: AsyncSession, company_id: uuid.UUID, *, as_of: date | None = None, lookback_days: int = 730
) -> ReportResult:
    as_of = as_of or date.today()
    if lookback_days < 1:
        raise ValidationError("lookback_days must be at least 1")

    acct_names = dict(
        (await db.execute(select(Account.id, Account.account_name).where(Account.company_id == company_id))).all()
    )
    invoices = (
        (
            await db.execute(
                select(PurchaseInvoice)
                .options(selectinload(PurchaseInvoice.taxes))
                .where(
                    PurchaseInvoice.company_id == company_id,
                    PurchaseInvoice.docstatus == 1,
                    PurchaseInvoice.is_return.is_(False),
                    PurchaseInvoice.is_opening.is_(False),
                    PurchaseInvoice.posting_date <= as_of,
                    PurchaseInvoice.posting_date >= as_of - timedelta(days=lookback_days),
                )
            )
        )
        .scalars()
        .all()
    )

    rows, total_itc = [], ZERO
    at_risk = {"gstin": ZERO, "unpaid": ZERO}
    reverse_soon = ZERO
    for inv in invoices:
        itc = _books_itc(inv, acct_names)
        if itc <= ZERO:
            continue
        total_itc += itc
        age = (as_of - inv.posting_date).days
        supplier = inv.supplier
        risk = amount = None
        if not inv.is_reverse_charge and not valid_gstin(supplier.tax_id if supplier else None):
            risk, amount = "Supplier GSTIN missing or invalid", itc
            at_risk["gstin"] += amount
        elif inv.outstanding_amount > 0 and age > RULE_37_DAYS:
            share = safe_div(inv.outstanding_amount, inv.base_grand_total) or ZERO
            risk, amount = f"Unpaid {age} days (over {RULE_37_DAYS})", itc * min(share, Decimal(1))
            at_risk["unpaid"] += amount
        elif inv.outstanding_amount > 0 and age > RULE_37_DAYS - _WARN_DAYS:
            share = safe_div(inv.outstanding_amount, inv.base_grand_total) or ZERO
            risk, amount = f"Reaches {RULE_37_DAYS} days unpaid in {RULE_37_DAYS - age} days", itc * min(share, Decimal(1))
            reverse_soon += amount
        if risk is None:
            continue
        rows.append(
            {
                "invoice_id": str(inv.id),
                "supplier_name": supplier.supplier_name if supplier else None,
                "supplier_gstin": supplier.tax_id if supplier else None,
                "invoice_no": inv.name,
                "bill_no": inv.bill_no,
                "invoice_date": inv.posting_date,
                "age_days": age,
                "outstanding": money(inv.outstanding_amount),
                "itc_booked": money(itc),
                "itc_at_risk": money(amount),
                "risk": risk,
            }
        )
    rows.sort(key=lambda r: (-r["itc_at_risk"], r["invoice_no"]))
    must_reverse = at_risk["unpaid"]
    return ReportResult(
        id="itc-at-risk",
        title="ITC at Risk",
        as_of=as_of,
        filters={"lookback_days": lookback_days},
        columns=[
            Column(key="supplier_name", label="Supplier"),
            Column(key="supplier_gstin", label="GSTIN"),
            Column(key="invoice_no", label="Bill"),
            Column(key="bill_no", label="Supplier's bill no."),
            Column(key="invoice_date", label="Date", type="date"),
            Column(key="age_days", label="Age (days)", type="int"),
            Column(key="outstanding", label="Unpaid", type="money"),
            Column(key="itc_booked", label="ITC booked", type="money"),
            Column(key="itc_at_risk", label="ITC at risk", type="money"),
            Column(key="risk", label="Why"),
        ],
        rows=rows,
        totals={
            "itc_booked": money(total_itc),
            "itc_at_risk": money(at_risk["gstin"] + at_risk["unpaid"]),
            "gstin_missing_or_invalid": money(at_risk["gstin"]),
            "reverse_now": money(must_reverse),
            "reverse_within_30_days": money(reverse_soon),
            "bills_listed": len(rows),
        },
        total_types={"bills_listed": "int"},
        notes=[
            f"ITC booked = input GST on submitted purchase bills of the last {lookback_days} days (returns and "
            "opening bills excluded). For reverse-charge bills only the input-tax head counts.",
            "Supplier GSTIN missing or invalid = no 15-character GSTIN on the supplier master, so the bill cannot "
            "appear in GSTR-2B and the full credit is at risk. Reverse-charge bills are not tested this way. The "
            "GSTIN checksum is not verified.",
            f"Unpaid over {RULE_37_DAYS} days (Rule 37) = bill dated more than {RULE_37_DAYS} days ago with a balance "
            "unpaid; the credit to reverse is ITC × unpaid ÷ bill total. Bills within 30 days of that limit are "
            "listed as a warning and counted separately.",
            "A bill with both problems is shown once, under the missing GSTIN. Credit held back because the supplier "
            "did not file (absent from GSTR-2B) is not visible here — use the GSTR-2B Reconciliation screen.",
            "Whether the credit has already been claimed or reversed in a return is not tracked, so this is credit "
            "exposed to the rules, not a statement of what has been wrongly claimed.",
        ],
        drill=[DrillLink(label="Purchase Invoice", doctype="Purchase Invoice", id_key="invoice_id")],
    )
