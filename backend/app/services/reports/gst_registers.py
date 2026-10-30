"""GST registers read from purchase invoices: the reverse-charge register."""

import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.exceptions import ValidationError
from app.core.gst_states import state_code_of
from app.models.accounts import Account, PurchaseInvoice
from app.models.core import Company
from app.schemas.report_envelope import Column, DrillLink, ReportResult
from app.services.gst_returns import _purchase_split
from app.services.reports import common
from app.services.reports.common import ZERO, money
from app.services.reports.itc import valid_gstin
from app.services.reports.registry import Param, register_report


@register_report(
    id="reverse-charge-register",
    title="Reverse Charge Register",
    description="Purchases where you pay the GST yourself (reverse charge): the tax you owe, the credit booked "
    "against it, and which suppliers are registered.",
    category="Statutory",
    permission=("Purchase Invoice", "report"),
    params=(Param("from_date", "From", "date"), Param("to_date", "To", "date")),
)
async def reverse_charge_register(
    db: AsyncSession, company_id: uuid.UUID, *, from_date: date | None = None, to_date: date | None = None
) -> ReportResult:
    to_date = to_date or date.today()
    from_date = from_date or common.indian_fy(to_date).from_date
    if from_date > to_date:
        raise ValidationError("from_date must be on or before to_date")

    company = await db.get(Company, company_id)
    company_code = state_code_of(company.tax_id) if company else None
    acct_names = dict((await db.execute(select(Account.id, Account.account_name).where(Account.company_id == company_id))).all())
    invoices = (
        await db.execute(
            select(PurchaseInvoice)
            .options(selectinload(PurchaseInvoice.taxes))
            .where(
                PurchaseInvoice.company_id == company_id,
                PurchaseInvoice.docstatus == 1,
                PurchaseInvoice.is_reverse_charge.is_(True),
                PurchaseInvoice.posting_date >= from_date,
                PurchaseInvoice.posting_date <= to_date,
            )
            .order_by(PurchaseInvoice.posting_date, PurchaseInvoice.name)
        )
    ).scalars().all()

    rows, totals = [], {"taxable": ZERO, "igst": ZERO, "cgst": ZERO, "sgst": ZERO, "cess": ZERO, "itc": ZERO}
    for inv in invoices:
        supplier = inv.supplier
        gstin = supplier.tax_id if supplier else None
        inter = bool(company_code and state_code_of(gstin) and company_code != state_code_of(gstin))
        inp, outp = _purchase_split(inv, acct_names, inter=inter)
        # The output-GST heads are the tax you owe; a bill booked with only an input head owes that same amount.
        owed = outp if (outp.tax or outp.cess) else inp
        taxable = Decimal(inv.base_net_total or 0)
        totals["taxable"] += taxable
        for head in ("igst", "cgst", "sgst", "cess"):
            totals[head] += getattr(owed, head)
        totals["itc"] += inp.tax + inp.cess
        rows.append(
            {
                "invoice_id": str(inv.id),
                "invoice_no": inv.name,
                "bill_no": inv.bill_no,
                "posting_date": inv.posting_date,
                "supplier_name": supplier.supplier_name if supplier else None,
                "supplier_gstin": gstin,
                "registration": "Registered" if valid_gstin(gstin) else "Unregistered / no valid GSTIN",
                "taxable_value": money(taxable),
                "igst": money(owed.igst),
                "cgst": money(owed.cgst),
                "sgst": money(owed.sgst),
                "cess": money(owed.cess),
                "tax_payable": money(owed.tax + owed.cess),
                "itc_booked": money(inp.tax + inp.cess),
            }
        )
    payable = totals["igst"] + totals["cgst"] + totals["sgst"] + totals["cess"]
    return ReportResult(
        id="reverse-charge-register",
        title="Reverse Charge Register",
        from_date=from_date,
        to_date=to_date,
        columns=[
            Column(key="posting_date", label="Date", type="date"),
            Column(key="invoice_no", label="Bill"),
            Column(key="bill_no", label="Supplier's bill no."),
            Column(key="supplier_name", label="Supplier"),
            Column(key="supplier_gstin", label="GSTIN"),
            Column(key="registration", label="Registration"),
            Column(key="taxable_value", label="Taxable value", type="money"),
            Column(key="igst", label="IGST", type="money"),
            Column(key="cgst", label="CGST", type="money"),
            Column(key="sgst", label="SGST", type="money"),
            Column(key="cess", label="Cess", type="money"),
            Column(key="tax_payable", label="Tax payable", type="money"),
            Column(key="itc_booked", label="Credit booked", type="money"),
        ],
        rows=rows,
        totals={
            "bills": len(rows),
            "taxable_value": money(totals["taxable"]),
            "tax_payable": money(payable),
            "igst": money(totals["igst"]),
            "cgst": money(totals["cgst"]),
            "sgst": money(totals["sgst"]),
            "cess": money(totals["cess"]),
            "credit_booked": money(totals["itc"]),
            "unregistered_suppliers": sum(1 for r in rows if r["registration"] != "Registered"),
        },
        total_types={"bills": "int", "unregistered_suppliers": "int"},
        notes=[
            "A reverse-charge bill is paid to the supplier without GST; you owe the GST yourself. Tax payable is read from "
            "the output-GST lines booked on the bill (reported in GSTR-3B table 3.1(d)); credit booked is the input-GST "
            "line (table 4(A)(3)).",
            "The credit can be claimed only after the tax has been paid in cash through GSTR-3B. This report does not "
            "see the payment, so it cannot say whether the tax has been paid.",
            "'Unregistered / no valid GSTIN' means the supplier's GSTIN is blank or not in the GSTIN format; the format is "
            "checked, not the live registration.",
        ],
        drill=[DrillLink(label="Purchase Invoice", doctype="Purchase Invoice", id_key="invoice_id")],
    )
