"""The invoice's status tracker: six questions answered from what the books record.

1. **Delivery**: are the goods on a delivery challan (or goods receipt)?
2. **Payment**: paid, partly paid, overdue? By which payments, deductions and credit notes?
3. **Bank**: is each payment matched to a bank statement line?
4. **GST**: sales: is the output GST for the period paid? Purchase: is the input credit used
   in a GST payment, or still to claim (and must it be reversed after 180 days unpaid)?
5. **TDS / TCS**: deducted or collected on it, deposited by challan, in full or in part, and on
   time? Kept back by the customer: claimed (seen in 26AS / credited on the GST portal)?
6. **Credit / debit notes** against it.

Each answer rests on a record: a line link, a payment allocation, a bank match, a tax deposit
whose period covers the invoice and that paid a head the invoice posted to, or a closed
settlement loop. Nothing is inferred from amounts or names. What the books cannot know (a
return filed on the portal, an e-invoice IRN) is not claimed.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.reports.export import indian_grouping
from app.models.accounts.masters import Account, BankAccount, TaxWithholdingCategory
from app.models.accounts.payments import (
    BankTransaction,
    BankTransactionMatch,
    PaymentEntry,
    PaymentEntryDeduction,
    TaxPayment,
)
from app.models.selling import Customer
from app.models.stock import Item
from app.schemas.document_links import GstPosition, TrackItem, TrackRef
from app.services.settlement import _already_paid, _paid_journal_ids, _period_net, tax_due_date

ZERO = Decimal(0)
CENT = Decimal("0.005")


def _m(x: Any) -> str:
    """Rupees the Indian way: ₹1,56,600.00."""
    return "₹" + indian_grouping(Decimal(x or 0))


def _d(x: date | None) -> str:
    return x.strftime("%d-%m-%Y") if x else "—"


def _month(d: date) -> tuple[date, date]:
    start = d.replace(day=1)
    end = (start + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    return start, end


def _roll(states: list[str]) -> str:
    """One state for a tile from its rows: any overdue → overdue; all done → done; some → partial."""
    live = [s for s in states if s != "na"]
    if not live:
        return "na"
    if "overdue" in live:
        return "overdue"
    if all(s == "done" for s in live):
        return "done"
    if any(s in ("done", "partial") for s in live):
        return "partial"
    return "pending"


@dataclass
class TrackerInput:
    """What invoice_links already gathered, handed over so nothing is queried twice."""

    doctype: str
    inv: Any
    sales: bool
    payments: list[PaymentEntry]
    allocated: dict[uuid.UUID, Decimal]
    deductions: list[PaymentEntryDeduction]
    delivery_docs: list[Any]  # LinkedDocument rows at the delivery stage
    returns: list[Any]  # credit / debit notes against it (ORM rows)
    original: Any | None  # for a return: the invoice it reverses
    tax_payments: list[TaxPayment]  # deposits covering the invoice period that paid one of its heads
    gst: GstPosition | None
    today: date = field(default_factory=date.today)


def _ref(doctype: str, doc: Any) -> TrackRef:
    return TrackRef(doctype=doctype, id=doc.id, name=doc.name)


# --- 1. delivery ---------------------------------------------------------------------------


async def _delivery(db: AsyncSession, t: TrackerInput) -> TrackItem:
    inv = t.inv
    label = "Delivery challan" if t.sales else "Goods receipt"
    if inv.is_return:
        return TrackItem(key="delivery", label=label, state="na",
                         headline="A return: the goods side is on the original invoice")
    if t.sales and getattr(inv, "update_stock", False):
        return TrackItem(key="delivery", label=label, state="done",
                         headline="Goods left the warehouse with this invoice itself (no separate challan)")
    item_ids = {li.item_id for li in inv.items if li.item_id}
    stock_ids = set((await db.execute(
        select(Item.id).where(Item.id.in_(item_ids), Item.is_stock_item.is_(True))
    )).scalars().all()) if item_ids else set()
    # goods: a stock item, or a free-text line whose HSN is a goods code (services are SAC 99xxxx)
    goods = [li for li in inv.items if li.item_id in stock_ids or (
        not li.item_id and li.hsn_sac_code and not str(li.hsn_sac_code).startswith("99"))]
    if not goods:
        return TrackItem(key="delivery", label=label, state="na",
                         headline="Services only: nothing to deliver" if t.sales else "Services only: nothing to receive")
    link = "delivery_note_item_id" if t.sales else "purchase_receipt_item_id"
    linked = [li for li in goods if getattr(li, link, None)]
    refs = [TrackRef(doctype=d.doctype, id=d.id, name=d.name) for d in t.delivery_docs]
    tied = [d for d in t.delivery_docs if "this" in d.relation]
    other = [d for d in t.delivery_docs if d not in tied]
    lines = [f"{d.name} · {_d(d.posting_date)} · {d.relation.lower()}" for d in t.delivery_docs]
    what = "challan" if t.sales else "goods receipt"
    if len(linked) == len(goods):
        names = ", ".join(d.name for d in tied) or "linked"
        return TrackItem(key="delivery", label=label, state="done",
                         headline=f"All {len(goods)} goods line{'s' if len(goods) > 1 else ''} on {what} {names}",
                         lines=lines, refs=refs)
    if linked:
        return TrackItem(key="delivery", label=label, state="partial",
                         headline=f"{len(linked)} of {len(goods)} goods lines on a {what}",
                         lines=lines, refs=refs)
    if other:
        return TrackItem(key="delivery", label=label, state="partial",
                         headline=f"A {what} exists against the order, but none is tied to this invoice's lines",
                         lines=lines, refs=refs)
    return TrackItem(key="delivery", label=label, state="pending",
                     headline="No delivery challan yet" if t.sales else "No goods receipt against this bill yet")


# --- 2. payment ----------------------------------------------------------------------------


def _payment(t: TrackerInput, can_see_payments: bool) -> TrackItem:
    inv = t.inv
    out = Decimal(inv.outstanding_amount or 0)
    if inv.docstatus == 0:
        return TrackItem(key="payment", label="Payment", state="na", headline="Draft: not submitted yet")
    if inv.docstatus == 2:
        return TrackItem(key="payment", label="Payment", state="na", headline="Cancelled")
    lines: list[str] = []
    refs: list[TrackRef] = []
    if can_see_payments:
        for pe in sorted(t.payments, key=lambda p: (p.posting_date, p.name)):
            amt = t.allocated.get(pe.id)
            verb = "received" if pe.payment_type == "Receive" else "paid"
            lines.append(f"{pe.name} · {_d(pe.posting_date)} · {verb} {_m(amt) if amt is not None else ''}".rstrip())
            refs.append(_ref("Payment Entry", pe))
        for d in t.deductions:
            if Decimal(d.amount or 0) and d.kind not in ("Round Off",):
                who = "kept back by the customer" if t.sales else "kept back by us"
                lines.append(f"{d.kind or 'Deduction'} {_m(d.amount)} {who}" + (f" ({d.section_code})" if d.section_code else ""))
    for r in t.returns:
        if r.docstatus == 1:
            lines.append(f"{r.name} · {_d(r.posting_date)} · {'credit' if t.sales else 'debit'} note {_m(abs(Decimal(r.rounded_total or r.grand_total or 0)))}")
            refs.append(_ref(t.doctype, r))

    if inv.is_return:
        if abs(out) < CENT:
            return TrackItem(key="payment", label="Payment", state="done",
                             headline="Fully adjusted against the original invoice or refunded", lines=lines, refs=refs)
        return TrackItem(key="payment", label="Payment", state="pending",
                         headline=f"{_m(abs(out))} still to refund or adjust", lines=lines, refs=refs)

    paid_any = bool(t.payments) or any(r.docstatus == 1 for r in t.returns)
    if out <= CENT:
        last = max((p.posting_date for p in t.payments), default=None)
        return TrackItem(key="payment", label="Payment", state="done",
                         headline="Paid in full" + (f", last payment {_d(last)}" if last else ""),
                         lines=lines, refs=refs)
    due = inv.due_date
    if due and due < t.today:
        days = (t.today - due).days
        return TrackItem(key="payment", label="Payment", state="overdue",
                         headline=f"{_m(out)} overdue by {days} day{'s' if days != 1 else ''} (due {_d(due)})"
                                  + ("; partly paid" if paid_any else ""),
                         lines=lines, refs=refs)
    if paid_any:
        return TrackItem(key="payment", label="Payment", state="partial",
                         headline=f"Partly paid: {_m(out)} outstanding" + (f", due {_d(due)}" if due else ""),
                         lines=lines, refs=refs)
    return TrackItem(key="payment", label="Payment", state="pending",
                     headline=f"Unpaid: {_m(out)}" + (f", due {_d(due)}" if due else ""), lines=lines, refs=refs)


# --- 3. bank reconciliation ----------------------------------------------------------------


async def _bank(db: AsyncSession, t: TrackerInput, can_see_lines: bool) -> TrackItem:
    if not t.payments:
        return TrackItem(key="bank", label="Bank reconciliation", state="na", headline="No payment to reconcile yet")
    money_acct = {pe.id: (pe.paid_to_id if pe.payment_type == "Receive" else pe.paid_from_id) for pe in t.payments}
    types = dict((await db.execute(
        select(Account.id, Account.account_type).where(Account.id.in_(set(money_acct.values())))
    )).all())
    matches = (await db.execute(
        select(BankTransactionMatch.voucher_id, BankTransaction, BankAccount.account_name)
        .join(BankTransaction, BankTransaction.id == BankTransactionMatch.bank_transaction_id)
        .outerjoin(BankAccount, BankAccount.id == BankTransaction.bank_account_id)
        .where(BankTransactionMatch.voucher_type == "Payment Entry",
               BankTransactionMatch.voucher_id.in_([p.id for p in t.payments]))
    )).all()
    by_pe: dict[uuid.UUID, list[tuple[Any, str | None]]] = {}
    for vid, txn, acct_name in matches:
        by_pe.setdefault(vid, []).append((txn, acct_name))

    lines: list[str] = []
    refs: list[TrackRef] = []
    states: list[str] = []
    for pe in sorted(t.payments, key=lambda p: (p.posting_date, p.name)):
        refs.append(_ref("Payment Entry", pe))
        if types.get(money_acct[pe.id]) == "Cash":
            lines.append(f"{pe.name}: cash, no bank line expected")
            states.append("na")
            continue
        hits = by_pe.get(pe.id)
        if hits:
            for txn, acct_name in hits:
                where = acct_name or "bank"
                what = txn.reference_number or txn.description or ""
                amount = txn.deposit if Decimal(txn.deposit or 0) else txn.withdrawal
                line = f"{pe.name} ↔ {where} statement line of {_d(txn.date)} · {_m(amount)}"
                lines.append(line + (f" · {what}" if can_see_lines and what else ""))
            states.append("done")
        elif pe.clearance_date:
            lines.append(f"{pe.name}: marked cleared on {_d(pe.clearance_date)}, no statement line matched")
            states.append("done")
        elif pe.docstatus == 0:
            lines.append(f"{pe.name}: draft, not posted yet")
            states.append("pending")
        else:
            lines.append(f"{pe.name} ({_m(pe.received_amount if pe.payment_type == 'Receive' else pe.paid_amount)}"
                         f" on {_d(pe.posting_date)}): not matched to a bank statement line yet")
            states.append("pending")
    state = _roll(states)
    bank_n = len([s for s in states if s != "na"])
    done_n = states.count("done")
    if state == "na":
        headline = "Paid in cash: no bank line to match"
    elif state == "done":
        headline = f"{'The payment is' if bank_n == 1 else f'All {bank_n} payments are'} reconciled with the bank"
    elif done_n:
        headline = f"{done_n} of {bank_n} payments reconciled with the bank"
    else:
        headline = "Not matched to a bank statement line yet"
    return TrackItem(key="bank", label="Bank reconciliation", state=state, headline=headline, lines=lines, refs=refs)


# --- 4. GST --------------------------------------------------------------------------------


def _gst(t: TrackerInput, deposit_refs: dict[uuid.UUID, TrackRef]) -> TrackItem:
    inv, g = t.inv, t.gst
    label = "GST" if t.sales else "GST input credit"
    if g is None or (Decimal(g.total_tax) == 0 and not inv.is_reverse_charge):
        cat = getattr(inv, "gst_category", None)
        why = "zero-rated under LUT / bond" if cat in ("SEZ", "Export") else "no GST on this invoice"
        return TrackItem(key="gst", label=label, state="na", headline=f"Nothing to pay or claim: {why}")
    start, end = _month(inv.posting_date)
    due = tax_due_date("GST", end)
    period = start.strftime("%b %Y")
    deps = [tp for tp in t.tax_payments if tp.kind == "GST" and tp.docstatus != 2]
    refs = [deposit_refs[tp.id] for tp in deps if tp.id in deposit_refs]
    dep_lines = [
        f"GST payment {_d(tp.payment_date)}" + (f" · CPIN/challan {tp.challan_no}" if tp.challan_no else "")
        + f" · {_m(tp.amount)} for {_d(tp.period_from)}–{_d(tp.period_to)}"
        for tp in deps
    ]
    lines = [g.reported_in, *dep_lines]
    pays_cash = t.sales or inv.is_reverse_charge
    if pays_cash:
        what = "Reverse-charge GST" if not t.sales else "Output GST"
        if deps:
            return TrackItem(key="gst", label=label, state="done",
                             headline=f"{what} {_m(g.total_tax)} for {period} paid in the GST payment of {_d(deps[-1].payment_date)}",
                             lines=lines, refs=refs)
        state = "overdue" if t.today > due else "pending"
        return TrackItem(key="gst", label=label, state=state,
                         headline=f"{what} {_m(g.total_tax)} for {period}: no GST payment recorded yet"
                                  f" ({'was ' if state == 'overdue' else ''}due {_d(due)} with GSTR-3B)",
                         lines=lines, refs=refs)
    # purchase, forward charge: input tax credit
    if not g.party_gstin or len(g.party_gstin) != 15:
        return TrackItem(key="gst", label=label, state="na",
                         headline="No input credit: the supplier is not GST-registered", lines=lines)
    unpaid_180 = Decimal(inv.outstanding_amount or 0) > CENT and t.today > inv.posting_date + timedelta(days=180)
    if unpaid_180:
        lines.append("Rule 37 / s.16(2): input credit on a bill unpaid for 180 days must be reversed with "
                     "interest, and is claimed again once it is paid.")
        return TrackItem(key="gst", label=label, state="overdue",
                         headline=f"Bill unpaid for over 180 days: reverse the {_m(g.total_tax)} input credit",
                         lines=lines, refs=refs)
    if deps:
        return TrackItem(key="gst", label=label, state="done",
                         headline=f"Input credit {_m(g.total_tax)} used in the {period} GST payment of {_d(deps[-1].payment_date)}",
                         lines=lines, refs=refs)
    lines.append("Claim only once the bill shows in your GSTR-2B (the supplier has filed it).")
    # s.16(4): the credit can be taken up to 30 November after the end of the financial year
    fy_end_year = inv.posting_date.year + 1 if inv.posting_date.month >= 4 else inv.posting_date.year
    last_day = date(fy_end_year, 11, 30)
    if t.today > last_day:
        return TrackItem(key="gst", label=label, state="overdue",
                         headline=f"Input credit {_m(g.total_tax)} not claimed and the time limit "
                                  f"({_d(last_day)}, s.16(4)) has passed", lines=lines, refs=refs)
    lines.append(f"Due in the GSTR-3B for {period} ({_d(due)}); it can still be claimed up to {_d(last_day)} (s.16(4)).")
    return TrackItem(key="gst", label=label, state="pending",
                     headline=f"Input credit {_m(g.total_tax)} to claim in GSTR-3B (bill of {period})",
                     lines=lines, refs=refs)


# --- 5. TDS / TCS --------------------------------------------------------------------------


async def _deposit_status(
    db: AsyncSession, t: TrackerInput, kind: str, account_id: uuid.UUID | None, on: date,
    deposit_refs: dict[uuid.UUID, TrackRef], refs: list[TrackRef],
) -> tuple[str, str]:
    """Is what was deducted/collected in ``on``'s month on ``account_id`` deposited, and in full?"""
    start, end = _month(on)
    due = tax_due_date(kind, end)
    deps = [tp for tp in (await db.execute(
        select(TaxPayment).where(
            TaxPayment.company_id == t.inv.company_id, TaxPayment.kind == kind, TaxPayment.docstatus == 1,
            TaxPayment.period_from <= on, TaxPayment.period_to >= on,
        ).order_by(TaxPayment.payment_date)
    )).scalars().all() if account_id is None or str(account_id) in {
        str(h.get("account_id")) for h in (tp.heads or []) if isinstance(h, dict)}]
    for tp in deps:
        if tp.id in deposit_refs:
            refs.append(deposit_refs[tp.id])
    if not deps:
        late = t.today > due
        return ("overdue" if late else "pending",
                f"not deposited yet ({'was ' if late else ''}due {_d(due)})")
    accrued = ZERO
    if account_id:
        net = await _period_net(db, [account_id], start, end, await _paid_journal_ids(db, t.inv.company_id))
        accrued = Decimal(net.get(account_id, ZERO))
        # what the challans paid on THIS head (a month can carry several TDS sections)
        paid = sum((Decimal(str(h.get("amount") or 0)) for tp in deps for h in (tp.heads or [])
                    if isinstance(h, dict) and str(h.get("account_id")) == str(account_id)), ZERO)
    else:
        paid = await _already_paid(db, t.inv.company_id, kind, start, end)
    tp = deps[-1]
    on_time = "" if tp.payment_date <= due else f", late (due {_d(due)})"
    challan = f"challan {tp.challan_no}" if tp.challan_no else "a challan"
    bank = " · matched to the bank" if tp.bank_transaction_id else ""
    if accrued > CENT and paid + CENT < accrued:
        return ("partial", f"partly deposited: {_m(paid)} of {_m(accrued)} for {start.strftime('%b %Y')} "
                           f"({challan}, {_d(tp.payment_date)}{on_time}{bank})")
    return ("done", f"deposited by {challan} on {_d(tp.payment_date)}{on_time}{bank}")


async def _withholding(
    db: AsyncSession, t: TrackerInput, deposit_refs: dict[uuid.UUID, TrackRef]
) -> TrackItem:
    inv = t.inv
    lines: list[str] = []
    states: list[str] = []
    refs: list[TrackRef] = []
    if Decimal(inv.tax_withholding_amount or 0) and inv.tax_withholding_category_id:
        cat = await db.get(TaxWithholdingCategory, inv.tax_withholding_category_id)
        kind = (cat.kind if cat else None) or ("TCS" if t.sales else "TDS")
        verb = "collected" if kind == "TCS" else "deducted"
        state, text = await _deposit_status(db, t, kind, cat.account_id if cat else None,
                                            inv.posting_date, deposit_refs, refs)
        section = f" ({cat.category_name})" if cat else ""
        lines.append(f"{kind} {_m(inv.tax_withholding_amount)}{section} {verb} on this invoice: {text}")
        states.append(state)

    tan = None
    if t.sales and any(d.kind == "TDS" for d in t.deductions):
        tan = await db.scalar(select(Customer.tan).where(Customer.id == inv.customer_id))
    for d in t.deductions:
        amt = Decimal(d.amount or 0)
        if not amt or d.kind not in ("TDS", "GST TDS", "GST TCS", "Retention"):
            continue
        sec = f" ({d.section_code})" if d.section_code else ""
        closed = f": {d.closure_ref}" if d.closure_ref else (f" on {_d(d.closed_on)}" if d.closed_on else "")
        if d.kind == "Retention":
            lines.append(f"Retention {_m(amt)} " + (f"released{closed}" if d.closed_on else "still held back"))
            states.append("done" if d.closed_on else "pending")
        elif t.sales and d.kind == "TDS":
            lines.append(f"TDS {_m(amt)}{sec} kept back by the customer: "
                         + (f"claimed, seen in Form 26AS{closed}" if d.closed_on
                            else "waiting to show in Form 26AS" + (f" under TAN {tan}" if tan else "")))
            states.append("done" if d.closed_on else "pending")
        elif t.sales:
            lines.append(f"{d.kind} {_m(amt)} kept back by the customer: "
                         + (f"credited to the electronic cash ledger{closed}" if d.closed_on
                            else "accept it on the GST portal to get the credit"))
            states.append("done" if d.closed_on else "pending")
        else:  # purchase: we deducted it when paying, so we must deposit it
            pe = next((p for p in t.payments if p.id == d.payment_entry_id), None)
            kind = "TDS" if d.kind == "TDS" else "GST"
            if kind == "TDS" and pe is not None:
                state, text = await _deposit_status(db, t, "TDS", d.account_id, pe.posting_date, deposit_refs, refs)
            else:
                state, text = ("done" if d.closed_on else "pending",
                               "deposited" + closed if d.closed_on else "to deposit with GSTR-7")
            lines.append(f"{d.kind} {_m(amt)}{sec} deducted by us at payment: {text}")
            states.append(state)

    state = _roll(states)
    label = "TDS / TCS"
    if state == "na":
        return TrackItem(key="withholding", label="TDS / TCS", state="na",
                         headline="No TDS or TCS on this invoice or its payments")
    headline = {
        "done": "All deposited or claimed",
        "partial": "Partly deposited or claimed",
        "pending": "Still to deposit or claim",
        "overdue": "A deposit is overdue",
    }[state]
    return TrackItem(key="withholding", label=label, state=state, headline=headline, lines=lines, refs=refs)


# --- 6. credit / debit notes ---------------------------------------------------------------


def _returns(t: TrackerInput) -> TrackItem:
    note = "Credit note" if t.sales else "Debit note"
    if t.inv.is_return:
        o = t.original
        return TrackItem(key="returns", label=f"{note}s", state="done",
                         headline=f"This is a {note.lower()}" + (f" against {o.name}" if o else ""),
                         refs=[_ref(t.doctype, o)] if o else [])
    live = [r for r in t.returns if r.docstatus != 2]
    if not live:
        return TrackItem(key="returns", label=f"{note}s", state="na", headline=f"No {note.lower()} against this invoice")
    total = sum((abs(Decimal(r.rounded_total or r.grand_total or 0)) for r in live), ZERO)
    lines = [
        f"{r.name} · {_d(r.posting_date)} · {_m(abs(Decimal(r.rounded_total or r.grand_total or 0)))}"
        + (" · draft" if r.docstatus == 0 else "") + (f" · {r.remarks}" if r.remarks else "")
        for r in live
    ]
    return TrackItem(key="returns", label=f"{note}s", state="done",
                     headline=f"{len(live)} {note.lower()}{'s' if len(live) > 1 else ''} for {_m(total)}",
                     lines=lines, refs=[_ref(t.doctype, r) for r in live])


# --- all of it -----------------------------------------------------------------------------


async def build_tracker(
    db: AsyncSession, t: TrackerInput, *, perms: dict[str, bool], deposit_refs: dict[uuid.UUID, TrackRef],
) -> list[TrackItem]:
    """``perms``: may read Payment Entry / Bank Transaction / Journal Entry. A tile whose evidence the
    reader may not see is left out rather than shown half-empty."""
    items: list[TrackItem] = [await _delivery(db, t), _payment(t, perms.get("Payment Entry", False))]
    if perms.get("Payment Entry"):
        items.append(await _bank(db, t, perms.get("Bank Transaction", False)))
    jrefs = deposit_refs if perms.get("Journal Entry") else {}
    items.append(_gst(t, jrefs))
    items.append(await _withholding(db, t, jrefs))
    items.append(_returns(t))
    allowed = {k for k, v in perms.items() if v}
    for it in items:  # never hand out a link the reader cannot open
        it.refs = [r for r in it.refs if r.doctype in allowed]
    return items
