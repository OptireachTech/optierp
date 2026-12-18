"""Every document an invoice is linked to, end to end, for the invoice's Preview tab.

Walks the links the schema already records — nothing here is inferred from names or amounts:

- **Order / delivery** (upstream): invoice lines → Sales/Purchase Order lines → Quotation or
  Material Request lines; invoice lines → Delivery Note / Purchase Receipt lines; plus any other
  delivery or receipt made against the same order lines (a challan raised from the order
  before the invoice was).
- **Payment** (downstream): Payment Entry references to the invoice; Journal Entry rows that
  reference it; any other voucher whose GL lines are ``against`` it; credit/debit notes made
  against it (or, for a return, the original); Payment Requests; documents a settlement
  created for it (an early-payment credit note, an interest invoice).
- **Tax**: the GST the invoice charged and the return it is reported in; TDS/TCS withheld on
  it and TDS / GST-TDS / GST-TCS the party deducted when settling it; and the TDS/TCS/GST
  deposits (challans) for the period that cleared a liability this invoice posted to.

Every document is filtered by the reader's ``read`` permission on its doctype, so the trail
never shows a document the person could not open, and ``printable`` is set only when they may
also print it. Queries run on the tenant session, so RLS (company + own-document scopes)
applies as it does everywhere else.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.reports.export import indian_grouping
from app.core.gst_states import gst_state_label_of, state_code_of
from app.core.permissions import has_permission
from app.core.security import CurrentUser
from app.models.accounts.gl import GLEntry, JournalEntry, JournalEntryAccount
from app.models.accounts.invoicing import PurchaseInvoice, SalesInvoice
from app.models.accounts.masters import Account, PaymentRequest, TaxWithholdingCategory
from app.models.accounts.payments import (
    PaymentEntry,
    PaymentEntryDeduction,
    PaymentEntryReference,
    TaxPayment,
)
from app.models.buying import PurchaseOrder, PurchaseOrderItem, Supplier
from app.models.selling import Customer, Quotation, QuotationItem, SalesOrder, SalesOrderItem
from app.models.stock import (
    DeliveryNote,
    DeliveryNoteItem,
    MaterialRequest,
    MaterialRequestItem,
    PurchaseReceipt,
    PurchaseReceiptItem,
)
from app.schemas.document_links import (
    GstPosition,
    InvoiceLinks,
    LedgerLine,
    LinkedDocument,
    TaxDeposit,
    TrackRef,
    WithholdingRow,
)
from app.services.accounts_common import get_company
from app.services.gst_returns import B2CL_THRESHOLD, _split_invoice
from app.services.invoice_tracker import TrackerInput, build_tracker
from app.services.print_service import PRINT_REGISTRY

ZERO = Decimal(0)
_STAGE_ORDER = {"order": 0, "delivery": 1, "invoice": 2, "payment": 3, "tax": 4}
# Deduction kinds that are a tax the party withheld (the rest are commercial adjustments).
_TAX_DEDUCTIONS = {"TDS", "GST TDS", "GST TCS"}


def _money(x: Any) -> str:
    return indian_grouping(Decimal(x or 0))


def _ids(values: Iterable[uuid.UUID | None]) -> set[uuid.UUID]:
    return {v for v in values if v}


def _period_label(d: date) -> str:
    return d.strftime("%b %Y")


class _Trail:
    """Collects linked documents once each (first relation wins), in discovery order."""

    def __init__(self) -> None:
        self.docs: dict[tuple[str, uuid.UUID], LinkedDocument] = {}

    def add(
        self, doctype: str, doc: Any, *, stage: str, relation: str,
        amount: Any = None, detail: str | None = None,
    ) -> None:
        key = (doctype, doc.id)
        if key in self.docs:
            if detail and not self.docs[key].detail:
                self.docs[key].detail = detail
            return
        if getattr(doc, "docstatus", 1) == 2:  # cancelled: history, not the live trail
            return
        if amount is None:
            for attr in ("rounded_total", "grand_total", "paid_amount", "total_debit", "amount"):
                value = getattr(doc, attr, None)
                if value:
                    amount = value
                    break
        self.docs[key] = LinkedDocument(
            doctype=doctype,
            id=doc.id,
            name=doc.name,
            posting_date=getattr(doc, "posting_date", None),
            status=getattr(doc, "status", None),
            docstatus=getattr(doc, "docstatus", None),
            amount=amount,
            currency=getattr(doc, "currency", None),
            stage=stage,  # type: ignore[arg-type]
            relation=relation,
            detail=detail,
        )


async def _rows(db: AsyncSession, model: Any, ids: set[uuid.UUID]) -> list[Any]:
    if not ids:
        return []
    return list((await db.execute(select(model).where(model.id.in_(ids)))).scalars().unique().all())


async def _upstream_sales(db: AsyncSession, inv: SalesInvoice, trail: _Trail) -> None:
    so_item_ids = _ids(li.sales_order_item_id for li in inv.items)
    dn_item_ids = _ids(li.delivery_note_item_id for li in inv.items)

    so_ids: set[uuid.UUID] = set()
    quotation_item_ids: set[uuid.UUID] = set()
    if so_item_ids:
        for order_id, q_item_id in (
            await db.execute(
                select(SalesOrderItem.order_id, SalesOrderItem.quotation_item_id)
                .where(SalesOrderItem.id.in_(so_item_ids))
            )
        ).all():
            so_ids.add(order_id)
            if q_item_id:
                quotation_item_ids.add(q_item_id)
    quotation_ids: set[uuid.UUID] = set()
    if quotation_item_ids:
        quotation_ids = set(
            (await db.execute(
                select(QuotationItem.quotation_id).where(QuotationItem.id.in_(quotation_item_ids))
            )).scalars().all()
        )
    for so in await _rows(db, SalesOrder, so_ids):
        quotation_ids |= _ids([getattr(so, "quotation_id", None)])
    for q in await _rows(db, Quotation, quotation_ids):
        trail.add("Quotation", q, stage="order", relation="Quotation the order came from")
    for so in await _rows(db, SalesOrder, so_ids):
        trail.add("Sales Order", so, stage="order", relation="Sales Order this invoice bills")

    dn_ids: set[uuid.UUID] = set()
    if dn_item_ids:
        dn_ids = set((await db.execute(
            select(DeliveryNoteItem.delivery_note_id).where(DeliveryNoteItem.id.in_(dn_item_ids))
        )).scalars().all())
    for dn in await _rows(db, DeliveryNote, dn_ids):
        trail.add("Delivery Note", dn, stage="delivery", relation="Delivery challan this invoice bills")
    # challans raised from the same order lines but not pulled into the invoice
    if so_ids:
        same_order = set((await db.execute(
            select(DeliveryNoteItem.delivery_note_id)
            .join(SalesOrderItem, SalesOrderItem.id == DeliveryNoteItem.sales_order_item_id)
            .where(SalesOrderItem.order_id.in_(so_ids))
        )).scalars().all()) - dn_ids
        for dn in await _rows(db, DeliveryNote, same_order):
            trail.add("Delivery Note", dn, stage="delivery", relation="Delivery challan against the same order")


async def _upstream_purchase(db: AsyncSession, inv: PurchaseInvoice, trail: _Trail) -> None:
    po_item_ids = _ids(li.purchase_order_item_id for li in inv.items)
    pr_item_ids = _ids(li.purchase_receipt_item_id for li in inv.items)

    po_ids: set[uuid.UUID] = set()
    mr_item_ids: set[uuid.UUID] = set()
    if po_item_ids:
        for order_id, mr_item_id in (
            await db.execute(
                select(PurchaseOrderItem.order_id, PurchaseOrderItem.material_request_item_id)
                .where(PurchaseOrderItem.id.in_(po_item_ids))
            )
        ).all():
            po_ids.add(order_id)
            if mr_item_id:
                mr_item_ids.add(mr_item_id)
    mr_ids: set[uuid.UUID] = set()
    if mr_item_ids:
        mr_ids = set((await db.execute(
            select(MaterialRequestItem.material_request_id).where(MaterialRequestItem.id.in_(mr_item_ids))
        )).scalars().all())
    for mr in await _rows(db, MaterialRequest, mr_ids):
        trail.add("Material Request", mr, stage="order", relation="Material Request the order came from")
    for po in await _rows(db, PurchaseOrder, po_ids):
        trail.add("Purchase Order", po, stage="order", relation="Purchase Order this bill is against")

    pr_ids: set[uuid.UUID] = set()
    if pr_item_ids:
        pr_ids = set((await db.execute(
            select(PurchaseReceiptItem.receipt_id).where(PurchaseReceiptItem.id.in_(pr_item_ids))
        )).scalars().all())
    for pr in await _rows(db, PurchaseReceipt, pr_ids):
        trail.add("Purchase Receipt", pr, stage="delivery", relation="Goods receipt this bill covers")
    if po_ids:
        same_order = set((await db.execute(
            select(PurchaseReceiptItem.receipt_id)
            .join(PurchaseOrderItem, PurchaseOrderItem.id == PurchaseReceiptItem.purchase_order_item_id)
            .where(PurchaseOrderItem.order_id.in_(po_ids))
        )).scalars().all()) - pr_ids
        for pr in await _rows(db, PurchaseReceipt, same_order):
            trail.add("Purchase Receipt", pr, stage="delivery", relation="Goods receipt against the same order")


async def _downstream(
    db: AsyncSession, doctype: str, inv: Any, trail: _Trail, sales: bool, extra: dict[str, Any]
) -> tuple[list[PaymentEntryDeduction], dict[uuid.UUID, str]]:
    """Payments, journals, returns, requests. Returns this invoice's settlement deductions
    and the names of the payment entries they sit on."""
    model = SalesInvoice if sales else PurchaseInvoice

    # Payment entries allocated to it
    refs = (await db.execute(
        select(PaymentEntryReference.payment_entry_id, PaymentEntryReference.allocated_amount)
        .where(PaymentEntryReference.reference_doctype == doctype, PaymentEntryReference.reference_id == inv.id)
    )).all()
    allocated: dict[uuid.UUID, Decimal] = {}
    for pe_id, amt in refs:
        allocated[pe_id] = allocated.get(pe_id, ZERO) + Decimal(amt or 0)

    deductions = list((await db.execute(
        select(PaymentEntryDeduction)
        .where(PaymentEntryDeduction.reference_doctype == doctype, PaymentEntryDeduction.reference_id == inv.id)
        .order_by(PaymentEntryDeduction.idx)
    )).scalars().all())
    pe_ids = set(allocated) | {d.payment_entry_id for d in deductions}
    payments = [pe for pe in await _rows(db, PaymentEntry, pe_ids) if pe.docstatus != 2]
    # a cancelled receipt (an unmatched settlement) took its deductions with it
    live = {pe.id for pe in payments}
    deductions = [d for d in deductions if d.payment_entry_id in live]
    pe_names: dict[uuid.UUID, str] = {}
    for pe in sorted(payments, key=lambda p: (p.posting_date, p.name)):
        pe_names[pe.id] = pe.name
        bits = []
        if pe.id in allocated:
            bits.append(f"Allocated {_money(allocated[pe.id])}")
        for d in deductions:
            if d.payment_entry_id == pe.id and Decimal(d.amount or 0):
                bits.append(f"{d.kind or 'Deduction'} {_money(d.amount)}")
        if pe.reference_no:
            bits.append(f"Ref {pe.reference_no}")
        if pe.clearance_date:
            bits.append(f"Bank-reconciled {pe.clearance_date.isoformat()}")
        relation = (
            ("Payment received" if pe.payment_type == "Receive" else "Refund paid")
            if sales else ("Payment made" if pe.payment_type == "Pay" else "Refund received")
        )
        trail.add("Payment Entry", pe, stage="payment", relation=relation, detail=" · ".join(bits) or None)

    # Documents a settlement made for it (early-payment credit note, interest invoice)
    for d in deductions:
        if d.created_doctype in ("Sales Invoice", "Purchase Invoice") and d.created_id:
            created_model = SalesInvoice if d.created_doctype == "Sales Invoice" else PurchaseInvoice
            for doc in await _rows(db, created_model, {d.created_id}):
                trail.add(d.created_doctype, doc, stage="payment",
                          relation=f"{d.kind or 'Settlement'} document made at settlement")

    # Journal entries that name it on a row
    je_ids = set((await db.execute(
        select(JournalEntryAccount.journal_entry_id)
        .where(JournalEntryAccount.reference_type == doctype, JournalEntryAccount.reference_id == inv.id)
    )).scalars().all())
    for je in await _rows(db, JournalEntry, je_ids):
        trail.add("Journal Entry", je, stage="payment", relation=f"{je.voucher_type} adjusting this invoice")

    # Anything else whose ledger lines were booked against it (reconciliation, write-off)
    against = (await db.execute(
        select(GLEntry.voucher_type, GLEntry.voucher_id)
        .where(GLEntry.against_voucher_type == doctype, GLEntry.against_voucher_id == inv.id,
               GLEntry.voucher_id != inv.id, GLEntry.is_cancellation.is_(False))
        .distinct()
    )).all()
    for vtype, vid in against:
        if vtype == "Payment Entry":
            for pe in await _rows(db, PaymentEntry, {vid}):
                trail.add("Payment Entry", pe, stage="payment", relation="Payment booked against this invoice")
        elif vtype == "Journal Entry":
            for je in await _rows(db, JournalEntry, {vid}):
                trail.add("Journal Entry", je, stage="payment", relation=f"{je.voucher_type} booked against this invoice")

    # Returns: credit/debit notes against it, or the original if this is one
    note = "Credit Note" if sales else "Debit Note"
    returns = (await db.execute(
        select(model).where(model.return_against_id == inv.id).order_by(model.posting_date)
    )).scalars().unique().all()
    for r in returns:
        trail.add(doctype, r, stage="invoice", relation=f"{note} against this invoice")
    if inv.return_against_id:
        for orig in await _rows(db, model, {inv.return_against_id}):
            trail.add(doctype, orig, stage="order", relation="Original invoice this note reverses")

    original = None
    if inv.return_against_id:
        original = next(iter(await _rows(db, model, {inv.return_against_id})), None)
    extra["payments"] = payments
    extra["allocated"] = allocated
    extra["returns"] = list(returns)
    extra["original"] = original

    if sales:
        prs = (await db.execute(
            select(PaymentRequest).where(PaymentRequest.reference_invoice_id == inv.id)
            .order_by(PaymentRequest.posting_date)
        )).scalars().all()
        for pr in prs:
            trail.add("Payment Request", pr, stage="payment", relation="Payment request sent for this invoice")

    return deductions, pe_names


async def _gst_position(db: AsyncSession, inv: Any, company: Any, sales: bool) -> GstPosition | None:
    head_ids = _ids(t.account_head_id for t in inv.taxes)
    names = dict((await db.execute(
        select(Account.id, Account.account_name).where(Account.id.in_(head_ids))
    )).all()) if head_ids else {}
    party = inv.customer if sales else inv.supplier
    gstin = (getattr(party, "tax_id", None) or "").strip() or None
    pos = inv.place_of_supply if inv.place_of_supply and inv.place_of_supply[:2].isdigit() else (
        gst_state_label_of(gstin) or None
    )
    company_code = state_code_of(company.tax_id)
    pos_code = pos[:2] if pos and pos[:2].isdigit() else None
    supply = "Unknown" if not (company_code and pos_code) else (
        "Inter-state" if company_code != pos_code else "Intra-state"
    )
    split = _split_invoice(inv, names, inter=supply == "Inter-state")
    taxable = Decimal(inv.base_net_total or 0)
    if not split.tax and not split.cess and not company.tax_id:
        return None  # not a GST-registered company and no GST charged: nothing to say

    registered = bool(gstin and len(gstin) == 15)
    category = getattr(inv, "gst_category", None) or "Regular"
    if sales:
        if inv.is_return:
            section = "9B CDNR (credit note, registered)" if registered else "9B CDNUR (credit note, unregistered)"
        elif category == "Export":
            section = "6A Exports"
        elif registered:
            section = "4A B2B" if category == "Regular" else f"4A B2B ({category})"
        elif supply == "Inter-state" and Decimal(inv.base_grand_total or 0) > B2CL_THRESHOLD:
            section = "5 B2C Large"
        else:
            section = "7 B2C Small"
        reported_in = f"GSTR-1 · Table {section}"
    elif inv.is_reverse_charge:
        reported_in = "GSTR-3B · 3.1(d) inward supplies under reverse charge, ITC in 4(A)(3)"
    else:
        reported_in = "GSTR-3B · 4(A)(5) ITC" + (" — check it in GSTR-2B" if registered else "")
    return GstPosition(
        taxable_value=taxable.quantize(Decimal("0.01")),
        cgst=split.cgst.quantize(Decimal("0.01")),
        sgst=split.sgst.quantize(Decimal("0.01")),
        igst=split.igst.quantize(Decimal("0.01")),
        cess=split.cess.quantize(Decimal("0.01")),
        total_tax=(split.tax + split.cess).quantize(Decimal("0.01")),
        supply_type=supply,  # type: ignore[arg-type]
        place_of_supply=pos,
        party_gstin=gstin,
        reverse_charge=bool(inv.is_reverse_charge),
        return_period=_period_label(inv.posting_date),
        reported_in=reported_in,
    )


async def _withholding(
    db: AsyncSession, inv: Any, sales: bool,
    deductions: list[PaymentEntryDeduction], pe_names: dict[uuid.UUID, str],
) -> list[WithholdingRow]:
    rows: list[WithholdingRow] = []
    if Decimal(inv.tax_withholding_amount or 0) and inv.tax_withholding_category_id:
        cat = await db.get(TaxWithholdingCategory, inv.tax_withholding_category_id)
        kind = (cat.kind if cat else None) or ("TCS" if sales else "TDS")
        rows.append(WithholdingRow(
            kind=kind,
            source="Collected on this invoice" if kind == "TCS" else "Withheld on this invoice",
            section=cat.category_name if cat else None,
            rate=cat.rate if cat else None,
            base_amount=inv.base_net_total,
            amount=inv.tax_withholding_amount,
            status=None,
        ))
    for d in deductions:
        if not Decimal(d.amount or 0) and not d.created_id:
            continue
        open_loop = d.kind in _TAX_DEDUCTIONS or d.kind == "Retention"
        status = None
        if open_loop:
            status = f"Matched — {d.closure_ref}" if d.closed_on and d.closure_ref else (
                f"Matched on {d.closed_on.isoformat()}" if d.closed_on else "Open — awaiting credit"
            )
        who = "Deducted by customer" if sales else "Deducted by us"
        rows.append(WithholdingRow(
            kind=d.kind or "Other",
            source=f"{who} at {pe_names.get(d.payment_entry_id, 'settlement')}",
            payment_entry_id=d.payment_entry_id,
            section=d.section_code,
            rate=d.rate,
            base_amount=d.base_amount,
            amount=d.amount,
            status=status,
        ))
    return rows


async def _deposits(
    db: AsyncSession, inv: Any, ledger_accounts: set[uuid.UUID], trail: _Trail,
    found: list[TaxPayment], refs: dict[uuid.UUID, TrackRef],
) -> list[TaxDeposit]:
    """TDS/TCS/GST deposits for the period covering the invoice that paid a liability head the
    invoice itself posted to. A deposit covers the whole period, not this invoice alone."""
    if not ledger_accounts:
        return []
    candidates = (await db.execute(
        select(TaxPayment).where(
            TaxPayment.company_id == inv.company_id,
            TaxPayment.period_from <= inv.posting_date,
            TaxPayment.period_to >= inv.posting_date,
            TaxPayment.docstatus != 2,
        ).order_by(TaxPayment.payment_date)
    )).scalars().all()
    out: list[TaxDeposit] = []
    for tp in candidates:
        heads = {str(h.get("account_id")) for h in (tp.heads or []) if isinstance(h, dict)}
        if not heads & {str(a) for a in ledger_accounts}:
            continue
        found.append(tp)
        out.append(TaxDeposit(
            kind=tp.kind, payment_date=tp.payment_date, period_from=tp.period_from, period_to=tp.period_to,
            challan_no=tp.challan_no, section_code=tp.section_code, amount=tp.amount,
            journal_entry_id=tp.journal_entry_id,
        ))
        if tp.journal_entry_id:
            label = f"{tp.kind} deposit" + (f" · challan {tp.challan_no}" if tp.challan_no else "")
            for je in await _rows(db, JournalEntry, {tp.journal_entry_id}):
                refs[tp.id] = TrackRef(doctype="Journal Entry", id=je.id, name=je.name)
                trail.add(
                    "Journal Entry", je, stage="tax",
                    relation=f"{label} for {tp.period_from.strftime('%d %b')}–{tp.period_to.strftime('%d %b %Y')}",
                    detail=f"Covers the whole period · deposited {_money(tp.amount)} on {tp.payment_date.isoformat()}",
                )
    return out


async def _ledger(db: AsyncSession, inv: Any, doctype: str) -> tuple[list[LedgerLine], set[uuid.UUID]]:
    rows = (await db.execute(
        select(GLEntry.account_id, GLEntry.party_type, GLEntry.party_id, GLEntry.debit, GLEntry.credit)
        .where(GLEntry.voucher_type == doctype, GLEntry.voucher_id == inv.id, GLEntry.is_cancellation.is_(False))
        .order_by(GLEntry.creation)
    )).all()
    acct_ids = {r.account_id for r in rows}
    names = dict((await db.execute(
        select(Account.id, Account.account_name).where(Account.id.in_(acct_ids))
    )).all()) if acct_ids else {}
    party_names: dict[uuid.UUID, str] = {}
    cust_ids = {r.party_id for r in rows if r.party_type == "Customer" and r.party_id}
    supp_ids = {r.party_id for r in rows if r.party_type == "Supplier" and r.party_id}
    if cust_ids:
        party_names.update(dict((await db.execute(
            select(Customer.id, Customer.customer_name).where(Customer.id.in_(cust_ids)))).all()))
    if supp_ids:
        party_names.update(dict((await db.execute(
            select(Supplier.id, Supplier.supplier_name).where(Supplier.id.in_(supp_ids)))).all()))
    # one line per account+party: an invoice posts a line per item/tax row to the same head
    merged: dict[tuple, list[Decimal]] = {}
    for r in rows:
        key = (r.account_id, r.party_id)
        acc = merged.setdefault(key, [ZERO, ZERO])
        acc[0] += Decimal(r.debit or 0)
        acc[1] += Decimal(r.credit or 0)
    lines = [
        LedgerLine(account=names.get(a, "—"), party=party_names.get(p) if p else None, debit=dr, credit=cr)
        for (a, p), (dr, cr) in merged.items()
    ]
    return lines, acct_ids


async def invoice_links(
    db: AsyncSession, doctype: str, invoice_id: uuid.UUID, user: CurrentUser
) -> InvoiceLinks:
    from app.services.purchase_invoice import get_purchase_invoice  # noqa: PLC0415
    from app.services.sales_invoice import get_sales_invoice  # noqa: PLC0415

    sales = doctype == "Sales Invoice"
    inv = await (get_sales_invoice if sales else get_purchase_invoice)(db, invoice_id, user.company_id)
    company = await get_company(db, user.company_id)
    trail = _Trail()

    if sales:
        await _upstream_sales(db, inv, trail)
    else:
        await _upstream_purchase(db, inv, trail)
    extra: dict[str, Any] = {}
    deductions, pe_names = await _downstream(db, doctype, inv, trail, sales, extra)
    ledger, ledger_accounts = await _ledger(db, inv, doctype)
    tax_payments: list[TaxPayment] = []
    deposit_refs: dict[uuid.UUID, TrackRef] = {}
    deposits = await _deposits(db, inv, ledger_accounts, trail, tax_payments, deposit_refs)
    gst = await _gst_position(db, inv, company, sales)
    withholding = await _withholding(db, inv, sales, deductions, pe_names)

    # permission filter: only what the reader may open; print flag where they may also print
    can_read: dict[str, bool] = {}
    can_print: dict[str, bool] = {}
    documents: list[LinkedDocument] = []
    for d in trail.docs.values():
        if d.doctype == doctype and d.id == inv.id:
            continue
        if d.doctype not in can_read:
            can_read[d.doctype] = await has_permission(db, user, d.doctype, "read")
            can_print[d.doctype] = d.doctype in PRINT_REGISTRY and await has_permission(db, user, d.doctype, "print")
        if not can_read[d.doctype]:
            continue
        d.printable = can_print[d.doctype]
        documents.append(d)
    documents.sort(key=lambda d: (_STAGE_ORDER[d.stage], d.posting_date or date.min, d.name))

    if any(w.payment_entry_id for w in withholding) and not await has_permission(
        db, user, "Payment Entry", "read"
    ):
        # deduction rows name the payment entry; without access, keep the figures, drop the link
        for w in withholding:
            w.payment_entry_id = None
    # the ledger lines are what the General Ledger report shows; deposits are journal entries
    if ledger and not await has_permission(db, user, "GL Entry", "report"):
        ledger = []
    if deposits and not await has_permission(db, user, "Journal Entry", "read"):
        deposits = []

    perms = dict(can_read)
    for dt in ("Payment Entry", "Bank Transaction", "Journal Entry", "Delivery Note", "Purchase Receipt", doctype):
        if dt not in perms:
            perms[dt] = await has_permission(db, user, dt, "read")
    tracker = await build_tracker(db, TrackerInput(
        doctype=doctype, inv=inv, sales=sales,
        payments=extra["payments"], allocated=extra["allocated"], deductions=deductions,
        delivery_docs=[d for d in trail.docs.values() if d.stage == "delivery"],
        returns=extra["returns"], original=extra["original"],
        tax_payments=tax_payments, gst=gst,
    ), perms=perms, deposit_refs=deposit_refs)
    return InvoiceLinks(
        doctype=doctype, id=inv.id, name=inv.name, documents=documents, gst=gst,
        withholding=withholding, deposits=deposits, ledger=ledger, tracker=tracker,
    )


__all__ = ["invoice_links"]
