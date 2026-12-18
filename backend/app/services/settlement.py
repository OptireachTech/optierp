"""Settlement: an invoice taken apart into the parts that close separately, and the
difference between an invoice and its bank line explained as typed adjustments.

docs/BANK_RECONCILIATION_SETTLEMENT_PLAN.md. A sales invoice of ₹10,000 + ₹1,800 GST whose
customer deducts 10 % TDS is ₹10,800 through the bank, ₹1,000 TDS pending until Form 26AS
shows it, and ₹1,800 GST payable in GSTR-3B. Matching the bank line to the net is then easy,
and every part has a closing event.

Sign of an adjustment: ``amount`` > 0 means the bank shows *less* than what it settles
(TDS, discount, charges taken off); < 0 means it shows *more* (interest, charges added). On
a payment entry that becomes a deduction of ``amount`` for a receipt (Dr: TDS receivable,
discount allowed) and of ``-amount`` for a payment (Cr: discount received, TDS payable).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from itertools import combinations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ValidationError
from app.core.security import CurrentUser
from app.models.accounts import (
    Account, PaymentTermsTemplate, PurchaseInvoice, SalesInvoice, TaxWithholdingCategory,
)
from app.models.buying import Supplier
from app.models.selling import Customer
from app.schemas.accounts.payments import InvoiceSplit, SettlementAdjustmentOut
from app.services.accounts_common import base_payable_total, get_company

ZERO = Decimal("0")
CENT = Decimal("0.01")
RUPEE = Decimal("1")

# GST-TDS (s.51 CGST Act), e-commerce GST-TCS (s.52, 0.5 % from 10 July 2024) and 194-O
# TDS (0.1 % from 1 October 2024), all on the taxable value.
GST_TDS_RATE = Decimal("2")
GST_TCS_ECO_RATE = Decimal("0.5")
TDS_194O_RATE = Decimal("0.1")
# Rates tried when a customer's TDS section is not set: the difference is "guessed".
COMMON_TDS_RATES = (Decimal("10"), Decimal("2"), Decimal("1"), Decimal("5"), Decimal("0.1"), Decimal("20"))

KINDS = (
    "TDS", "GST TDS", "GST TCS", "Discount", "Interest", "Bank Charges",
    "Write Off", "Round Off", "Retention", "Other",
)

# The ledger each kind posts to when none is given: (name, root type, parent groups tried in
# order). Receipt and payment differ where the money goes the other way.
_LEDGERS: dict[tuple[str, str], tuple[str, str, tuple[str, ...], str | None]] = {
    ("TDS", "Receive"): ("TDS Receivable", "Asset", ("Tax Assets", "Loans and Advances (Assets)", "Current Assets"), None),
    ("TDS", "Pay"): ("TDS Payable", "Liability", ("Duties and Taxes", "Current Liabilities"), "Tax"),
    ("GST TDS", "Receive"): ("GST TDS Receivable", "Asset", ("Tax Assets", "Loans and Advances (Assets)", "Current Assets"), None),
    ("GST TCS", "Receive"): ("GST TCS Receivable", "Asset", ("Tax Assets", "Loans and Advances (Assets)", "Current Assets"), None),
    ("Discount", "Receive"): ("Discount Allowed", "Expense", ("Indirect Expenses",), None),
    ("Discount", "Pay"): ("Discount Received", "Income", ("Indirect Income",), None),
    ("Interest", "Receive"): ("Interest Income", "Income", ("Indirect Income",), None),
    ("Interest", "Pay"): ("Interest on Delayed Payments", "Expense", ("Indirect Expenses",), None),
    ("Bank Charges", "Receive"): ("Bank Charges", "Expense", ("Indirect Expenses",), None),
    ("Bank Charges", "Pay"): ("Bank Charges", "Expense", ("Indirect Expenses",), None),
    ("Write Off", "Receive"): ("Write Off", "Expense", ("Indirect Expenses",), None),
    ("Write Off", "Pay"): ("Write Off", "Expense", ("Indirect Expenses",), None),
    ("Round Off", "Receive"): ("Rounded Off", "Expense", ("Indirect Expenses",), "Round Off"),
    ("Round Off", "Pay"): ("Rounded Off", "Expense", ("Indirect Expenses",), "Round Off"),
    ("Retention", "Receive"): ("Retention Receivable", "Asset", ("Loans and Advances (Assets)", "Current Assets"), None),
    ("Retention", "Pay"): ("Retention Payable", "Liability", ("Current Liabilities",), None),
}
INPUT_GST = ("Input GST", "Liability", ("Duties and Taxes", "Current Liabilities"), "Tax")
GST_INTEREST_FEE = ("GST Interest and Late Fee", "Expense", ("Indirect Expenses",), None)

# Loops a deduction kind leaves open on a receipt until someone closes it.
OPEN_LOOP_KINDS = {"TDS", "GST TDS", "GST TCS", "Retention"}


def q2(x: Decimal) -> Decimal:
    return Decimal(x).quantize(CENT, rounding=ROUND_HALF_UP)


def pct(x: Decimal | None) -> str:
    """10.0000 -> "10", 0.1000 -> "0.1"."""
    return format(Decimal(x or 0).normalize(), "f")


def q_rupee(x: Decimal) -> Decimal:
    """TDS/TCS is rounded off to the nearest rupee (s.288B)."""
    return Decimal(x).quantize(RUPEE, rounding=ROUND_HALF_UP)


def deduction_sign(payment_type: str) -> int:
    """Turn an adjustment (> 0: bank shows less) into a deduction (Dr +, Cr -)."""
    return 1 if payment_type == "Receive" else -1


# --- ledgers ---------------------------------------------------------------------------------


async def _find_ledger(db: AsyncSession, company_id: uuid.UUID, name: str) -> Account | None:
    return await db.scalar(
        select(Account)
        .where(Account.company_id == company_id, Account.is_group.is_(False),
               Account.disabled.is_(False), func.lower(Account.account_name) == name.lower())
        .order_by(Account.creation)
        .limit(1)
    )


async def ensure_ledger(
    db: AsyncSession, company_id: uuid.UUID, spec: tuple[str, str, tuple[str, ...], str | None],
    user: CurrentUser,
) -> Account:
    """The ledger by name, created under the first group that exists when missing."""
    from app.services.accounts_masters import _slugify  # noqa: PLC0415
    from app.models.accounts import ROOT_TYPE_REPORT  # noqa: PLC0415

    name, root_type, groups, account_type = spec
    found = await _find_ledger(db, company_id, name)
    if found is not None:
        return found
    parent = None
    for group in groups:
        parent = await db.scalar(
            select(Account).where(Account.company_id == company_id, Account.is_group.is_(True),
                                  Account.root_type == root_type, Account.account_name == group).limit(1)
        )
        if parent is not None:
            break
    if parent is None:  # any group of the right root, the shallowest
        parent = await db.scalar(
            select(Account).where(Account.company_id == company_id, Account.is_group.is_(True),
                                  Account.root_type == root_type)
            .order_by(Account.creation).limit(1)
        )
    if parent is None:
        raise ValidationError(f"No {root_type} group to put a '{name}' ledger under: add one to the chart of accounts")
    account = Account(
        id=uuid.uuid4(), company_id=company_id, account_name=name, parent_account_id=parent.id,
        root_type=parent.root_type, report_type=ROOT_TYPE_REPORT[parent.root_type],
        account_type=account_type, is_group=False, account_currency=parent.account_currency,
        path=f"{parent.path}.{_slugify(name)}", owner=user.id,
    )
    db.add(account)
    await db.flush()
    return account


async def ledger_for(
    db: AsyncSession, company_id: uuid.UUID, kind: str, payment_type: str, user: CurrentUser,
) -> Account:
    company = await get_company(db, company_id)
    if kind == "Write Off" and company.write_off_account_id:
        return await db.get(Account, company.write_off_account_id)
    if kind == "Round Off" and company.round_off_account_id:
        return await db.get(Account, company.round_off_account_id)
    spec = _LEDGERS.get((kind, payment_type))
    if spec is None:
        raise ValidationError(f"Pick an account for '{kind}'", field="adjustments")
    return await ensure_ledger(db, company_id, spec, user)


async def input_gst_ledger(db: AsyncSession, company_id: uuid.UUID, user: CurrentUser) -> Account:
    found = await db.scalar(
        select(Account).where(Account.company_id == company_id, Account.is_group.is_(False),
                              Account.disabled.is_(False), Account.account_name.ilike("input%gst%"))
        .order_by(Account.creation).limit(1)
    )
    return found or await ensure_ledger(db, company_id, INPUT_GST, user)


# --- the split ---------------------------------------------------------------------------------


@dataclass
class PartySettings:
    tds_category: TaxWithholdingCategory | None
    deducts_gst_tds: bool
    is_eco: bool
    terms: PaymentTermsTemplate | None
    msme: str | None


def section_of(category_name: str | None) -> str | None:
    from app.services.tds_returns import _section_of  # noqa: PLC0415

    return _section_of(category_name)


async def party_settings(db: AsyncSession, party_type: str, party) -> PartySettings:
    if party_type == "Customer":
        cat_id = party.tds_category_id
        gst_tds, eco, msme = bool(party.deducts_gst_tds), bool(party.is_ecommerce_operator), None
    else:
        cat_id = party.tax_withholding_category_id
        gst_tds, eco, msme = False, False, party.msme_category
    cat = await db.get(TaxWithholdingCategory, cat_id) if cat_id else None
    terms = await load_terms(db, party.payment_terms_template_id)
    return PartySettings(cat, gst_tds, eco, terms, msme)


async def load_terms(db: AsyncSession, template_id: uuid.UUID | None) -> PaymentTermsTemplate | None:
    if template_id is None:
        return None
    from sqlalchemy.orm import selectinload  # noqa: PLC0415

    return await db.scalar(select(PaymentTermsTemplate).options(selectinload(PaymentTermsTemplate.terms))
                           .where(PaymentTermsTemplate.id == template_id))


async def _terms_for(db: AsyncSession, inv, settings: PartySettings) -> PaymentTermsTemplate | None:
    if inv.payment_terms_template_id:
        return await load_terms(db, inv.payment_terms_template_id)
    return settings.terms


async def split_invoice(
    db: AsyncSession, inv: SalesInvoice | PurchaseInvoice, party_name: str | None,
    settings: PartySettings, on: date,
) -> InvoiceSplit:
    """The open part of an invoice taken apart (pro rata when partly paid)."""
    is_sale = isinstance(inv, SalesInvoice)
    withholding = Decimal(inv.tax_withholding_amount or 0)
    initial = base_payable_total(inv) + (withholding if is_sale else -withholding)
    outstanding = Decimal(inv.outstanding_amount)
    ratio = min(outstanding / initial, Decimal(1)) if initial > ZERO else Decimal(1)
    taxable = q2(Decimal(inv.base_net_total) * ratio)
    gst = q2(Decimal(inv.base_total_taxes_and_charges) * ratio)
    split = InvoiceSplit(
        invoice_type="Sales Invoice" if is_sale else "Purchase Invoice", invoice_id=inv.id, name=inv.name,
        party_id=inv.customer_id if is_sale else inv.supplier_id, party_name=party_name,
        posting_date=inv.posting_date, due_date=inv.due_date, grand_total=q2(base_payable_total(inv)),
        outstanding_amount=q2(outstanding), taxable_open=taxable, gst_open=gst, expected_net=q2(outstanding),
    )
    if is_sale:
        split.tcs_open = q2(withholding * ratio)
        if settings.tds_category is not None and settings.tds_category.kind == "TDS":
            split.tds_rate = Decimal(settings.tds_category.rate)
            split.tds_section = section_of(settings.tds_category.category_name)
            split.expected_tds = q_rupee(taxable * split.tds_rate / 100)
        if settings.deducts_gst_tds:
            split.expected_gst_tds = q_rupee(taxable * GST_TDS_RATE / 100)
        if settings.is_eco:
            split.expected_gst_tcs = q2(taxable * GST_TCS_ECO_RATE / 100)
            split.expected_ecom_tds = q_rupee(taxable * TDS_194O_RATE / 100)
        split.expected_net = q2(outstanding - split.expected_tds - split.expected_gst_tds
                                - split.expected_gst_tcs - split.expected_ecom_tds)
    else:
        split.tds_booked = q2(withholding * ratio)
        if withholding:
            cat = await db.get(TaxWithholdingCategory, inv.tax_withholding_category_id) if inv.tax_withholding_category_id else None
            split.tds_section = section_of(cat.category_name) if cat else None
            split.tds_rate = Decimal(cat.rate) if cat else None
    terms = await _terms_for(db, inv, settings)
    split.terms_from_party = terms is not None and not inv.payment_terms_template_id
    if terms is not None and Decimal(terms.discount_percentage or 0) > ZERO:
        split.discount_until = inv.posting_date + timedelta(days=int(terms.discount_days or 0))
        split.discount_gst_mode = terms.discount_gst_mode
        if on <= split.discount_until:
            split.discount_amount = q2(outstanding * Decimal(terms.discount_percentage) / 100)
    due = inv.due_date
    if due is None:  # no due date stored: the terms' longest credit period, else the invoice date
        days = max((int(t.credit_days or 0) for t in (terms.terms if terms is not None else [])), default=0)
        due = inv.posting_date + timedelta(days=days)
    split.due_date = due
    grace = int(terms.interest_grace_days or 0) if terms is not None else 0
    split.days_late = max((on - due).days - grace, 0)
    if terms is not None and Decimal(terms.interest_rate or 0) > ZERO and split.days_late > 0:
        split.interest_due = q2(outstanding * Decimal(terms.interest_rate) / 100 * split.days_late / 365)
    return split


async def open_invoices(
    db: AsyncSession, company_id: uuid.UUID, party_type: str, party_id: uuid.UUID,
) -> list[SalesInvoice | PurchaseInvoice]:
    model = SalesInvoice if party_type == "Customer" else PurchaseInvoice
    fk = model.customer_id if party_type == "Customer" else model.supplier_id
    return list((await db.scalars(
        select(model).where(model.company_id == company_id, fk == party_id, model.docstatus == 1,
                            model.outstanding_amount > 0, model.is_return.is_(False))
        .order_by(model.posting_date, model.name)
    )).all())


# --- the explainer -----------------------------------------------------------------------------


def _tol(n: int) -> Decimal:
    """Rupee rounding of TDS per invoice, plus a paisa."""
    return Decimal(n) + CENT


def _adj(kind: str, amount: Decimal, split: InvoiceSplit | None, description: str, **kw) -> SettlementAdjustmentOut:
    return SettlementAdjustmentOut(
        kind=kind, amount=q2(amount), invoice_id=split.invoice_id if split else None,
        invoice_name=split.name if split else None, description=description, **kw,
    )


def _standard_adjustments(splits: list[InvoiceSplit]) -> list[SettlementAdjustmentOut]:
    """What the party's settings say it withholds, invoice by invoice."""
    out: list[SettlementAdjustmentOut] = []
    for s in splits:
        if s.expected_tds:
            out.append(_adj("TDS", s.expected_tds, s,
                            f"TDS {s.tds_section or ''} {pct(s.tds_rate)}% of taxable {s.taxable_open:,.2f} on {s.name}".replace("  ", " "),
                            section_code=s.tds_section, rate=s.tds_rate, base_amount=s.taxable_open))
        if s.expected_gst_tds:
            out.append(_adj("GST TDS", s.expected_gst_tds, s, f"GST-TDS 2% (s.51) of taxable {s.taxable_open:,.2f} on {s.name}",
                            rate=GST_TDS_RATE, base_amount=s.taxable_open))
        if s.expected_gst_tcs:
            out.append(_adj("GST TCS", s.expected_gst_tcs, s, f"GST-TCS 0.5% (s.52) on {s.name}",
                            rate=GST_TCS_ECO_RATE, base_amount=s.taxable_open))
        if s.expected_ecom_tds:
            out.append(_adj("TDS", s.expected_ecom_tds, s, f"TDS 194-O 0.1% on {s.name}",
                            section_code="194O", rate=TDS_194O_RATE, base_amount=s.taxable_open))
    return out


def _pick(splits: list[InvoiceSplit], line: Decimal) -> list[InvoiceSplit] | None:
    """Invoices whose net (or gross) adds up to the line: one, then 2-4 of the oldest 12."""
    pool = splits[:12]
    for size in range(1, min(4, len(pool)) + 1):
        for combo in combinations(pool, size):
            tol = _tol(size)
            if abs(sum((s.expected_net for s in combo), ZERO) - line) <= tol:
                return list(combo)
            if abs(sum((s.outstanding_amount for s in combo), ZERO) - line) <= CENT:
                return list(combo)
            disc = sum((s.discount_amount for s in combo), ZERO)
            if disc and abs(sum((s.expected_net for s in combo), ZERO) - disc - line) <= tol:
                return list(combo)
            interest = sum((s.interest_due for s in combo), ZERO)
            if interest and abs(sum((s.expected_net for s in combo), ZERO) + interest - line) <= max(tol, interest * Decimal("0.02")):
                return list(combo)
    return None


def _party_terms_notes(splits: list[InvoiceSplit], what: str) -> list[str]:
    """A discount or interest taken from terms the invoice itself does not carry."""
    names = [s.name for s in splits if s.terms_from_party]
    if not names:
        return []
    return [f"The {what} comes from {splits[0].party_name or 'the party'}'s default payment terms; "
            f"{', '.join(names)} does not state them. Check they were agreed before booking it."]


@dataclass
class LineFit:
    """How one invoice can be made to agree with a bank amount."""

    net: Decimal  # what the bank shows when it agrees
    parts: list[tuple[str, Decimal]]  # ("TDS", 1000), ("discount", 236), ("interest", -174.58)
    matches: bool  # the amount equals net

    @property
    def label(self) -> str | None:
        return ", ".join(f"{k} {abs(v):,.2f}" for k, v in self.parts) or None

    @property
    def kinds(self) -> list[str]:
        return list(dict.fromkeys(k.split(" ")[0] for k, _ in self.parts))


def fit_line(split: InvoiceSplit, amount: Decimal, payment_type: str) -> LineFit:
    """Whether ``amount`` is ``split`` less what the party keeps back (TDS, GST-TDS, TCS), less
    an early-payment discount, plus late interest, or (no TDS section set) less TDS at a common
    rate. The same reasons the settlement worksheet explains, for one invoice."""
    withheld = [(label, v) for label, v in (
        ("TDS", split.expected_tds), ("GST-TDS", split.expected_gst_tds),
        ("GST-TCS", split.expected_gst_tcs), ("194-O", split.expected_ecom_tds)) if v]
    tol = _tol(1)
    base = LineFit(split.expected_net, withheld, abs(split.expected_net - amount) <= tol)
    if base.matches:
        return base
    if split.discount_amount:
        net = q2(split.expected_net - split.discount_amount)
        if abs(net - amount) <= tol:
            return LineFit(net, [*withheld, ("discount", split.discount_amount)], True)
    if split.interest_due:
        net = q2(split.expected_net + split.interest_due)
        if abs(net - amount) <= max(tol, split.interest_due * Decimal("0.02")):
            return LineFit(amount, [*withheld, ("interest", -split.interest_due)], True)
    if payment_type == "Receive" and not split.expected_tds and split.taxable_open:
        for rate in COMMON_TDS_RATES:
            tds = q_rupee(split.taxable_open * rate / 100)
            net = q2(split.expected_net - tds)
            if abs(net - amount) <= tol:
                return LineFit(net, [*withheld, (f"TDS {pct(rate)}%?", tds)], True)
    return base


def _gap_explained(chosen: list[InvoiceSplit], line: Decimal, payment_type: str) -> bool:
    """The line is short of the chosen invoices' net by a known difference (an early-payment
    discount, TDS at a common rate), not because it pays them only in part."""
    if len(chosen) == 1:
        return fit_line(chosen[0], line, payment_type).matches
    tol = _tol(len(chosen))
    net = sum((s.expected_net for s in chosen), ZERO)
    disc = sum((s.discount_amount for s in chosen), ZERO)
    if disc and abs(net - disc - line) <= tol:
        return True
    if payment_type == "Receive" and not any(s.expected_tds for s in chosen):
        for rate in COMMON_TDS_RATES:
            guess = sum((q_rupee(s.taxable_open * rate / 100) for s in chosen), ZERO)
            if abs(net - guess - line) <= tol:
                return True
    return False


def explain(
    splits: list[InvoiceSplit], line: Decimal, payment_type: str, *, fifo: bool, has_gst: dict[uuid.UUID, bool],
) -> tuple[list[SettlementAdjustmentOut], Decimal, list[str]]:
    """Adjustments that make ``line`` agree with the selected invoices. Returns
    (adjustments, unexplained, notes); unexplained > 0 short, < 0 excess."""
    notes: list[str] = []
    selected = [s for s in splits if s.selected]
    if not selected:
        return [], ZERO, notes
    adjustments = _standard_adjustments(selected) if payment_type == "Receive" else []
    gross = sum((s.outstanding_amount for s in selected), ZERO)
    explained = sum((a.amount for a in adjustments), ZERO)
    rest = q2(gross - explained - line)
    tol = _tol(len(selected))

    if fifo and rest > tol:
        # The line pays only part of what was picked: the last invoice stays partly open.
        return adjustments, ZERO, notes

    if rest > tol:
        disc = sum((s.discount_amount for s in selected), ZERO)
        if disc and abs(rest - disc) <= tol:
            for s in selected:
                if s.discount_amount:
                    adjustments.append(_adj(
                        "Discount", s.discount_amount, s,
                        f"Early-payment discount on {s.name} (paid by {s.discount_until:%d %b %Y})",
                        gst_mode="Credit Note" if has_gst.get(s.invoice_id) and s.discount_gst_mode != "Financial" else "None",
                    ))
            rest = q2(rest - disc)
            notes += _party_terms_notes([s for s in selected if s.discount_amount], "discount")
        elif payment_type == "Receive" and not any(a.kind == "TDS" for a in adjustments):
            taxable = sum((s.taxable_open for s in selected), ZERO)
            for rate in COMMON_TDS_RATES:
                guess = sum((q_rupee(s.taxable_open * rate / 100) for s in selected), ZERO)
                if taxable and abs(guess - rest) <= tol:
                    for s in selected:
                        amt = q_rupee(s.taxable_open * rate / 100)
                        adjustments.append(_adj(
                            "TDS", amt, s, f"Looks like TDS {pct(rate)}% of taxable {s.taxable_open:,.2f} on {s.name}",
                            rate=rate, base_amount=s.taxable_open, guessed=True,
                        ))
                    notes.append(f"The shortfall is {pct(rate)}% of the taxable value: set the TDS section on the customer "
                                 "so it is expected next time.")
                    rest = q2(rest - guess)
                    break
    elif rest < -tol:
        interest = sum((s.interest_due for s in selected), ZERO)
        if interest and abs(-rest - interest) <= max(tol, interest * Decimal("0.02")):
            share = -rest
            for i, s in enumerate(selected):
                if not s.interest_due:
                    continue
                amt = share if i == len(selected) - 1 else q2(-rest * s.interest_due / interest)
                share -= amt
                adjustments.append(_adj(
                    "Interest", -amt, s, f"Late-payment interest on {s.name} ({s.days_late} days late)",
                    gst_mode=("Invoice" if has_gst.get(s.invoice_id) else "None"),
                ))
            rest = ZERO
            notes += _party_terms_notes([s for s in selected if s.interest_due], "interest")
        elif any(s.days_late > 0 for s in selected):
            notes.append(f"{-rest:,.2f} more than the invoices: interest for late payment? Add it as Interest, "
                         "or leave it on account as an advance.")

    if rest and abs(rest) <= tol:
        adjustments.append(_adj("Round Off", rest, None, "Rounding"))
        rest = ZERO
    elif rest > tol:
        notes.append(f"{rest:,.2f} short and not explained: bank charges, a discount, a write-off or "
                     "retention? Add it below, or leave it outstanding on the invoice.")
    return adjustments, rest, notes


def allocations_for(
    selected: list[InvoiceSplit], line: Decimal, adjustments: list[SettlementAdjustmentOut], *, fifo: bool,
) -> None:
    """Each invoice gets its bank share plus its own adjustments; the line is used oldest
    first. The party's side is the line plus every adjustment (interest, < 0, comes off)."""
    party_side = line + sum((a.amount for a in adjustments), ZERO)
    left = party_side
    for s in selected:
        take = s.outstanding_amount if not fifo else min(s.outstanding_amount, left)
        take = max(min(take, left), ZERO)
        s.allocate = q2(take)
        left -= take


# --- the proposal for a bank line ---------------------------------------------------------------


async def _has_gst(inv) -> bool:
    return Decimal(inv.base_total_taxes_and_charges or 0) > ZERO


async def propose(
    db: AsyncSession, company_id: uuid.UUID, *, line: Decimal, line_date: date, is_deposit: bool,
    party_id: uuid.UUID | None, invoice_ids: list[uuid.UUID] | None,
):
    """Which invoices of the party the line settles, each taken apart, and why the amounts differ."""
    from app.schemas.accounts.payments import SettlementProposal  # noqa: PLC0415

    party_type = "Customer" if is_deposit else "Supplier"
    payment_type = "Receive" if is_deposit else "Pay"
    if party_id is None:
        return SettlementProposal(
            line_amount=line, party_type=party_type, party_id=None, party_name=None, invoices=[],
            adjustments=[], settles=ZERO, on_account=line, unexplained=ZERO, explained=False,
            notes=[f"Pick the {party_type.lower()} this line is from." if is_deposit else
                   f"Pick the {party_type.lower()} this line pays."],
        )
    party = await db.get(Customer if is_deposit else Supplier, party_id)
    if party is None or party.company_id != company_id:
        raise ValidationError(f"{party_type} not found", field="party_id")
    party_name = party.customer_name if is_deposit else party.supplier_name
    settings = await party_settings(db, party_type, party)
    invoices = await open_invoices(db, company_id, party_type, party_id)
    splits = [await split_invoice(db, inv, party_name, settings, line_date) for inv in invoices]
    has_gst = {inv.id: await _has_gst(inv) for inv in invoices}
    notes: list[str] = []

    fifo = False
    if invoice_ids is not None:
        wanted = set(invoice_ids)
        for s in splits:
            s.selected = s.invoice_id in wanted
        chosen = [s for s in splits if s.selected]
        fifo = (sum((s.expected_net for s in chosen), ZERO) > line + _tol(len(chosen))
                and not _gap_explained(chosen, line, payment_type))
    else:
        picked = _pick(splits, line)
        if picked is not None:
            ids = {s.invoice_id for s in picked}
            for s in splits:
                s.selected = s.invoice_id in ids
        else:  # oldest first until the line is used up
            left = line
            for s in splits:
                if left <= ZERO:
                    break
                s.selected = True
                left -= s.expected_net
            fifo = left < -_tol(1)
            if splits:
                notes.append("No invoice or set of invoices adds up to this line: the oldest are settled first.")

    adjustments, unexplained, more = explain(splits, line, payment_type, fifo=fifo, has_gst=has_gst)
    notes += more
    selected = [s for s in splits if s.selected]
    allocations_for(selected, line, adjustments, fifo=fifo)
    if fifo and selected:
        last = selected[-1]
        if last.allocate < last.outstanding_amount:
            notes.append(f"{last.name} is paid in part: {last.outstanding_amount - last.allocate:,.2f} stays outstanding.")
    # name the ledger each adjustment will post to
    for a in adjustments:
        spec = _LEDGERS.get((a.kind, payment_type))
        a.account_name = spec[0] if spec else None
    if settings.msme in ("Micro", "Small") and not is_deposit and any((line_date - s.posting_date).days > 45 for s in selected):
        notes.append(f"{party_name} is a {settings.msme} enterprise: interest under s.16 MSMED Act is due after 45 days "
                     "and is not deductible for income tax (s.23).")
    settles = sum((s.allocate for s in selected), ZERO)
    party_side = line + sum((a.amount for a in adjustments), ZERO)
    on_account = q2(party_side - settles)
    if on_account > CENT and not unexplained:
        notes.append(f"{on_account:,.2f} is left on account (an advance) after the invoices.")
    return SettlementProposal(
        line_amount=line, party_type=party_type, party_id=party_id, party_name=party_name,
        invoices=splits, adjustments=adjustments, settles=q2(settles), on_account=on_account,
        unexplained=q2(unexplained), explained=bool(selected) and abs(unexplained) <= CENT,
        notes=notes,
    )


# --- documents the settlement makes -------------------------------------------------------------


async def value_document(
    db: AsyncSession, user: CurrentUser, *, original, amount: Decimal, posting_date: date,
    is_return: bool, label: str, account_id: uuid.UUID,
):
    """A value-only invoice at the original's GST: a credit note for a discount (``is_return``,
    against ``original``) or a new invoice for interest. ``amount`` includes GST. Returns the
    submitted document."""
    from app.schemas.accounts import InvoiceItemIn, TaxRowIn  # noqa: PLC0415
    from app.schemas.accounts.invoicing import PurchaseInvoiceCreate, SalesInvoiceCreate  # noqa: PLC0415

    is_sale = isinstance(original, SalesInvoice)
    net = Decimal(original.base_net_total or 0)
    rows = []
    rate_total = ZERO
    if net > ZERO:
        for t in original.taxes:
            share = Decimal(t.base_tax_amount or 0)
            if share == ZERO:
                continue
            if getattr(t, "add_deduct_tax", "Add") == "Deduct":
                continue
            rate = (share / net * 100).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
            rate_total += rate
            rows.append(TaxRowIn(charge_type="On Net Total", rate=rate, account_head_id=t.account_head_id,
                                 description=t.description))
    taxable = q2(amount / (1 + rate_total / 100))
    hsn = next((i.hsn_sac_code for i in original.items if i.hsn_sac_code), None)
    common = dict(
        posting_date=posting_date, due_date=posting_date,
        items=[InvoiceItemIn(item_name=label[:140], qty=Decimal(1), rate=taxable, account_id=account_id, hsn_sac_code=hsn)],
        taxes=rows, is_return=is_return, return_against_id=original.id if is_return else None,
        place_of_supply=original.place_of_supply, remarks=label,
    )
    if is_sale:
        from app.services import sales_invoice as svc  # noqa: PLC0415

        doc = await svc.create_sales_invoice(db, SalesInvoiceCreate(
            customer_id=original.customer_id, gst_category=original.gst_category or "Regular", **common), user)
        return await svc.submit_sales_invoice(db, doc.id, user)
    from app.services import purchase_invoice as svc  # noqa: PLC0415

    doc = await svc.create_purchase_invoice(db, PurchaseInvoiceCreate(supplier_id=original.supplier_id, **common), user)
    return await svc.submit_purchase_invoice(db, doc.id, user)


async def build_settlement(
    db: AsyncSession, company_id: uuid.UUID, user: CurrentUser, *, payment_type: str, line: Decimal,
    line_date: date, party_id: uuid.UUID, allocations: list[tuple[str, uuid.UUID, Decimal]], adjustments: list,
):
    """Turn allocations + adjustments into what a payment entry needs: (allocations, deductions,
    party amount). Discounts booked with a GST credit note and taxable interest make their
    documents here (the credit note lowers the invoice's outstanding; the interest invoice is
    settled by the same payment)."""
    from app.schemas.accounts.payments import PaymentDeductionIn  # noqa: PLC0415
    from app.services.purchase_invoice import get_purchase_invoice  # noqa: PLC0415
    from app.services.sales_invoice import get_sales_invoice  # noqa: PLC0415

    is_receive = payment_type == "Receive"
    itype = "Sales Invoice" if is_receive else "Purchase Invoice"
    sign = deduction_sign(payment_type)
    alloc = {iid: Decimal(amt) for _t, iid, amt in allocations}
    order = [iid for _t, iid, _a in allocations]
    deductions: list[PaymentDeductionIn] = []
    party_amount = line

    async def original(iid: uuid.UUID):
        if iid not in alloc:
            raise ValidationError("An adjustment names an invoice that is not being settled", field="adjustments")
        return await (get_sales_invoice if is_receive else get_purchase_invoice)(db, iid, company_id)

    for adj in adjustments:
        kind, amount = adj.kind, Decimal(adj.amount)
        if amount == ZERO:
            continue
        if kind == "Discount" and adj.gst_mode == "Credit Note":
            if amount < ZERO or adj.invoice_id is None:
                raise ValidationError("A discount credit note is against one invoice, for a positive amount", field="adjustments")
            inv = await original(adj.invoice_id)
            ledger = adj.account_id or (await ledger_for(db, company_id, "Discount", payment_type, user)).id
            doc = await value_document(db, user, original=inv, amount=amount, posting_date=line_date, is_return=True,
                                       label=adj.description or f"Early-payment discount on {inv.name}", account_id=ledger)
            made = q2(-Decimal(base_payable_total(doc)))  # the credit note's own total (positive)
            alloc[adj.invoice_id] = q2(alloc[adj.invoice_id] - amount)
            deductions.append(PaymentDeductionIn(
                account_id=ledger, amount=ZERO, kind="Discount", reference_doctype=itype, reference_id=inv.id,
                created_doctype=itype, created_id=doc.id,
                description=f"{'Credit' if is_receive else 'Debit'} note {doc.name} for the discount on {inv.name}",
            ))
            if made != q2(amount):  # rounding of the credit note to the rupee
                diff = q2(amount - made)
                alloc[adj.invoice_id] = q2(alloc[adj.invoice_id] + diff)
                party_amount += diff
                acc = await ledger_for(db, company_id, "Round Off", payment_type, user)
                deductions.append(PaymentDeductionIn(account_id=acc.id, amount=diff * sign, kind="Round Off",
                                                     description="Rounding of the discount note"))
            continue
        if kind == "Interest" and adj.gst_mode == "Invoice":
            if amount > ZERO:
                raise ValidationError("Interest is money on top of the invoices (a negative adjustment)", field="adjustments")
            base_inv = await original(adj.invoice_id) if adj.invoice_id else None
            if base_inv is None:
                ids = [i for i in order if i in alloc]
                if not ids:
                    raise ValidationError("Interest with GST needs the invoice it is charged on", field="adjustments")
                base_inv = await original(ids[0])
            ledger = adj.account_id or (await ledger_for(db, company_id, "Interest", payment_type, user)).id
            doc = await value_document(db, user, original=base_inv, amount=-amount, posting_date=line_date,
                                       is_return=False, account_id=ledger,
                                       label=adj.description or f"Interest for late payment of {base_inv.name}")
            due = Decimal(doc.outstanding_amount)
            alloc[doc.id] = q2(due)  # all of it: a rounding row below covers the paise
            order.append(doc.id)
            if q2(-amount) != q2(due):  # the interest invoice rounded to the rupee
                diff = q2(-amount - due)  # > 0: more came in than the invoice
                acc = await ledger_for(db, company_id, "Round Off", payment_type, user)
                deductions.append(PaymentDeductionIn(account_id=acc.id, amount=-diff * sign, kind="Round Off",
                                                     description="Rounding of the interest invoice"))
                party_amount -= diff
            deductions.append(PaymentDeductionIn(
                account_id=ledger, amount=ZERO, kind="Interest", reference_doctype=itype, reference_id=base_inv.id,
                created_doctype=itype, created_id=doc.id,
                description=f"Interest invoice {doc.name} for late payment of {base_inv.name}",
            ))
            continue
        # an ordinary deduction
        if adj.account_id:
            account_id = adj.account_id
        elif kind == "TDS" and not is_receive:
            supplier = await db.get(Supplier, party_id)
            cat = await db.get(TaxWithholdingCategory, supplier.tax_withholding_category_id) if supplier and supplier.tax_withholding_category_id else None
            account_id = cat.account_id if cat else (await ledger_for(db, company_id, kind, payment_type, user)).id
        elif kind == "Other":
            raise ValidationError("Pick the account for 'Other'", field="adjustments")
        else:
            account_id = (await ledger_for(db, company_id, kind, payment_type, user)).id
        gst_amount, gst_account = ZERO, None
        if adj.gst_rate and Decimal(adj.gst_rate) > ZERO and kind in ("Bank Charges", "Other", "Interest") and amount * sign > ZERO:
            gst_amount = q2(abs(amount) - abs(amount) / (1 + Decimal(adj.gst_rate) / 100)) * (1 if amount * sign > 0 else -1)
            gst_account = (await input_gst_ledger(db, company_id, user)).id
        ref_type = itype if adj.invoice_id else None
        deductions.append(PaymentDeductionIn(
            account_id=account_id, amount=q2(amount * sign), kind=kind, reference_doctype=ref_type,
            reference_id=adj.invoice_id, section_code=adj.section_code, rate=adj.rate, base_amount=adj.base_amount,
            gst_amount=gst_amount, gst_account_id=gst_account, description=adj.description or kind,
        ))
        party_amount += amount
    out = [(itype, iid, q2(alloc[iid])) for iid in order if alloc.get(iid, ZERO) > ZERO]
    return out, deductions, q2(party_amount)


# --- tax deposits -----------------------------------------------------------------------------


def tax_due_date(kind: str, period_to: date) -> date:
    """TDS/TCS by the 7th of the next month (30 April for March, Rule 30/37CA); GSTR-3B by the 20th."""
    nxt = (period_to.replace(day=1) + timedelta(days=32)).replace(day=1)
    if kind in ("TDS", "TCS"):
        return date(nxt.year, 4, 30) if period_to.month == 3 else nxt.replace(day=7)
    return nxt.replace(day=20)


async def _tax_accounts(db: AsyncSession, company_id: uuid.UUID, kind: str) -> list[Account]:
    if kind in ("TDS", "TCS"):
        ids = set((await db.scalars(
            select(TaxWithholdingCategory.account_id).where(TaxWithholdingCategory.company_id == company_id,
                                                            TaxWithholdingCategory.kind == kind)
        )).all())
        if kind == "TDS":
            payable = await _find_ledger(db, company_id, "TDS Payable")
            if payable is not None:
                ids.add(payable.id)
        if not ids:
            return []
        return list((await db.scalars(select(Account).where(Account.id.in_(ids)).order_by(Account.account_name))).all())
    return list((await db.scalars(
        select(Account).where(Account.company_id == company_id, Account.is_group.is_(False),
                              Account.account_type == "Tax",
                              (Account.account_name.ilike("output%")) | (Account.account_name.ilike("input%")))
        .order_by(Account.account_name)
    )).all())


async def _paid_journal_ids(db: AsyncSession, company_id: uuid.UUID) -> set[uuid.UUID]:
    from app.models.accounts import TaxPayment  # noqa: PLC0415

    return {jid for jid in (await db.scalars(
        select(TaxPayment.journal_entry_id).where(TaxPayment.company_id == company_id)
    )).all() if jid}


async def _period_net(db: AsyncSession, account_ids: list[uuid.UUID], frm: date, to: date,
                      exclude: set[uuid.UUID]) -> dict[uuid.UUID, Decimal]:
    """Credit - debit on each account in the period, leaving out the tax deposits themselves."""
    from app.models.accounts import GLEntry  # noqa: PLC0415

    if not account_ids:
        return {}
    stmt = (select(GLEntry.account_id, func.coalesce(func.sum(GLEntry.credit - GLEntry.debit), 0))
            .where(GLEntry.account_id.in_(account_ids), GLEntry.posting_date >= frm, GLEntry.posting_date <= to)
            .group_by(GLEntry.account_id))
    if exclude:
        stmt = stmt.where(GLEntry.voucher_id.notin_(exclude))
    return {aid: Decimal(v) for aid, v in (await db.execute(stmt)).all()}


async def _already_paid(db: AsyncSession, company_id: uuid.UUID, kind: str, frm: date, to: date) -> Decimal:
    from app.models.accounts import TaxPayment  # noqa: PLC0415

    return Decimal(await db.scalar(
        select(func.coalesce(func.sum(TaxPayment.amount), 0)).where(
            TaxPayment.company_id == company_id, TaxPayment.kind == kind, TaxPayment.docstatus == 1,
            TaxPayment.period_from <= to, TaxPayment.period_to >= frm)
    ) or 0)


async def tax_dues(db: AsyncSession, company_id: uuid.UUID, kind: str, frm: date, to: date, user: CurrentUser):
    """What a deposit for the period should pay, head by head. TDS/TCS: what was deducted or
    collected in the period. GST: the period's output tax per head, less the input credit
    used (negative heads), with a head for interest and late fee."""
    from app.schemas.accounts.payments import TaxDueHead, TaxDues  # noqa: PLC0415

    accounts = await _tax_accounts(db, company_id, kind)
    net = await _period_net(db, [a.id for a in accounts], frm, to, await _paid_journal_ids(db, company_id))
    heads: list[TaxDueHead] = []
    notes: list[str] = []
    if kind in ("TDS", "TCS"):
        for a in accounts:
            amt = q2(net.get(a.id, ZERO))
            if amt > ZERO:
                heads.append(TaxDueHead(account_id=a.id, label=a.account_name, amount=amt))
        if not heads:
            notes.append(f"No {kind} was {'deducted' if kind == 'TDS' else 'collected'} in this period.")
    else:
        outputs = [(a, q2(net.get(a.id, ZERO))) for a in accounts if a.account_name.lower().startswith("output")]
        inputs = [(a, q2(-net.get(a.id, ZERO))) for a in accounts if a.account_name.lower().startswith("input")]
        out_total = sum((v for _a, v in outputs if v > ZERO), ZERO)
        itc_left = out_total
        for a, v in outputs:
            if v > ZERO:
                heads.append(TaxDueHead(account_id=a.id, label=f"{a.account_name} (output tax)", amount=v))
        for a, v in inputs:
            use = min(v, itc_left)
            if use > ZERO:
                heads.append(TaxDueHead(account_id=a.id, label=f"{a.account_name} (input credit used)", amount=-use))
                itc_left -= use
        fee = await ensure_ledger(db, company_id, GST_INTEREST_FEE, user)
        heads.append(TaxDueHead(account_id=fee.id, label="Interest and late fee", amount=ZERO))
        notes.append("Input credit is set off against output tax here in one total; the portal's order "
                     "(IGST first, then CGST/SGST) decides the head split. Adjust the heads to the challan.")
    paid = await _already_paid(db, company_id, kind, frm, to)
    if paid and kind in ("TDS", "TCS"):
        # what earlier challans for the period paid comes off, head by head
        left = paid
        for h in heads:
            take = min(h.amount, left)
            h.amount = q2(h.amount - take)
            left -= take
        heads = [h for h in heads if h.amount > ZERO]
        notes.append(f"{paid:,.2f} was already deposited for this period and is left out."
                     + ("" if heads else " Nothing more is due."))
    elif paid:
        notes.append(f"{paid:,.2f} was already deposited for this period: lower the heads by it.")
    if kind in ("TDS", "TCS") and not heads and accounts:
        # Nothing open for the period: offer the heads at zero so a challan for another period
        # (or TDS booked elsewhere) can still be typed in, instead of a dead end.
        heads = [TaxDueHead(account_id=a.id, label=a.account_name, amount=ZERO) for a in accounts]
    total = q2(sum((h.amount for h in heads), ZERO))
    return TaxDues(kind=kind, period_from=frm, period_to=to, due_date=tax_due_date(kind, to),
                   heads=heads, total=total, already_paid=q2(paid), notes=notes)


# --- open items: every loop that has not closed -------------------------------------------------


_LOOP_TEXT = {
    "TDS deducted by customers": "TDS customers kept back from your invoices. Claim it once Form 26AS shows it "
                                 "under their TAN; follow up with customers whose TDS is missing.",
    "GST-TDS / GST-TCS to be credited": "GST-TDS (s.51) and e-commerce GST-TCS (s.52) withheld from receipts. "
                                        "Accept it on the GST portal; it is then credited to the electronic cash ledger.",
    "Retention to recover": "Money a customer is holding back until the contract's retention is released.",
    "TDS to deposit": "TDS you deducted from suppliers, by month. Deposit by the 7th of the next month "
                      "(30 April for March); late deposit costs 1.5% a month (s.201(1A)).",
    "TCS to deposit": "TCS you collected on sales, by month, due by the 7th of the next month.",
    "Supplier credit notes to receive": "Discounts you took for paying early, booked with a GST debit note: "
                                        "get the supplier's credit note and enter its number.",
    "Invoices paid in part": "Invoices with a payment against them and a balance still open: collect it, "
                             "write it off, or issue a credit note.",
    "Supplier bills unpaid 180+ days": "Input GST on a bill not paid within 180 days must be reversed "
                                       "(s.16(2), Rule 37) and is claimed again on payment.",
    "MSME bills past 45 days": "Micro and small suppliers must be paid within 45 days (MSMED Act s.15); "
                               "the expense is disallowed until paid (s.43B(h)).",
    "Advances not adjusted": "Receipts and payments left on account: adjust them to invoices.",
    "Bank lines not reconciled": "Statement lines with nothing in the books yet.",
}


async def open_items(db: AsyncSession, company_id: uuid.UUID, as_of: date | None = None):
    from app.models.accounts import (  # noqa: PLC0415
        BankTransaction, PaymentEntry, PaymentEntryDeduction, PaymentEntryReference, TaxPayment,
    )
    from app.schemas.accounts.payments import OpenItem, OpenItemsGroup, OpenItemsReport  # noqa: PLC0415

    as_of = as_of or date.today()
    groups: dict[str, list[OpenItem]] = {k: [] for k in _LOOP_TEXT}

    # receipts' deductions that leave a loop open
    rows = (await db.execute(
        select(PaymentEntryDeduction, PaymentEntry, Customer.customer_name, Customer.tan)
        .join(PaymentEntry, PaymentEntry.id == PaymentEntryDeduction.payment_entry_id)
        .outerjoin(Customer, Customer.id == PaymentEntry.party_id)
        .where(PaymentEntry.company_id == company_id, PaymentEntry.docstatus == 1,
               PaymentEntry.payment_type == "Receive", PaymentEntryDeduction.closed_on.is_(None),
               PaymentEntryDeduction.kind.in_(OPEN_LOOP_KINDS), PaymentEntryDeduction.amount != 0)
        .order_by(PaymentEntry.posting_date)
    )).all()
    for ded, pe, cname, tan in rows:
        loop = {"TDS": "TDS deducted by customers", "Retention": "Retention to recover"}.get(
            ded.kind, "GST-TDS / GST-TCS to be credited")
        detail = " · ".join(x for x in (
            ded.kind, ded.section_code, tan and f"TAN {tan}",
            ded.base_amount is not None and f"on {Decimal(ded.base_amount):,.2f}") if x)
        groups[loop].append(OpenItem(
            loop=loop, reference=pe.name, reference_type="Payment Entry", reference_id=pe.id, deduction_id=ded.id,
            party_name=cname, detail=detail, posting_date=pe.posting_date, amount=q2(ded.amount),
            age_days=(as_of - pe.posting_date).days,
            action={"TDS": "Mark seen in 26AS", "Retention": "Mark released"}.get(ded.kind, "Mark credited"),
        ))
    # bank interest TDS has no payment entry: it shows in the TDS Receivable ledger only

    # supplier credit notes expected for discounts taken
    rows = (await db.execute(
        select(PaymentEntryDeduction, PaymentEntry, Supplier.supplier_name, PurchaseInvoice)
        .join(PaymentEntry, PaymentEntry.id == PaymentEntryDeduction.payment_entry_id)
        .join(PurchaseInvoice, PurchaseInvoice.id == PaymentEntryDeduction.created_id)
        .outerjoin(Supplier, Supplier.id == PaymentEntry.party_id)
        .where(PaymentEntry.company_id == company_id, PaymentEntry.docstatus == 1,
               PaymentEntry.payment_type == "Pay", PaymentEntryDeduction.kind == "Discount",
               PaymentEntryDeduction.closed_on.is_(None), PurchaseInvoice.is_return.is_(True),
               PurchaseInvoice.bill_no.is_(None), PurchaseInvoice.docstatus == 1)
    )).all()
    for ded, pe, sname, note in rows:
        loop = "Supplier credit notes to receive"
        groups[loop].append(OpenItem(
            loop=loop, reference=note.name, reference_type="Purchase Invoice", reference_id=note.id,
            deduction_id=ded.id, party_name=sname, detail=f"from {pe.name}", posting_date=note.posting_date,
            amount=q2(-Decimal(base_payable_total(note))), age_days=(as_of - note.posting_date).days,
            action="Mark received",
        ))

    # TDS / TCS to deposit, month by month over the last 12 months
    paid_jes = await _paid_journal_ids(db, company_id)
    month = as_of.replace(day=1)
    for _ in range(12):
        frm = month
        to = (month + timedelta(days=32)).replace(day=1) - timedelta(days=1)
        for kind in ("TDS", "TCS"):
            accounts = await _tax_accounts(db, company_id, kind)
            net = await _period_net(db, [a.id for a in accounts], frm, to, paid_jes)
            owed = q2(sum((v for v in net.values() if v > ZERO), ZERO))
            if owed <= ZERO:
                continue
            paid = await _already_paid(db, company_id, kind, frm, to)
            left = q2(owed - paid)
            if left <= CENT:
                continue
            loop = f"{kind} to deposit"
            due = tax_due_date(kind, to)
            groups[loop].append(OpenItem(
                loop=loop, reference=f"{frm:%b %Y}", detail=f"{kind} for {frm:%B %Y}", posting_date=to,
                due_date=due, amount=left, age_days=max((as_of - due).days, 0), overdue=as_of > due,
                action="Tax payment from the bank line",
            ))
        month = (month - timedelta(days=1)).replace(day=1)

    # invoices paid in part
    for model, label, party_model, fk, pname in (
        (SalesInvoice, "Sales Invoice", Customer, SalesInvoice.customer_id, Customer.customer_name),
        (PurchaseInvoice, "Purchase Invoice", Supplier, PurchaseInvoice.supplier_id, Supplier.supplier_name),
    ):
        paid_ids = select(PaymentEntryReference.reference_id).join(
            PaymentEntry, PaymentEntry.id == PaymentEntryReference.payment_entry_id
        ).where(PaymentEntry.docstatus == 1, PaymentEntryReference.reference_doctype == label)
        for inv, name in (await db.execute(
            select(model, pname).join(party_model, party_model.id == fk)
            .where(model.company_id == company_id, model.docstatus == 1, model.is_return.is_(False),
                   model.outstanding_amount > 0, model.id.in_(paid_ids))
            .order_by(model.posting_date)
        )).all():
            groups["Invoices paid in part"].append(OpenItem(
                loop="Invoices paid in part", reference=inv.name, reference_type=label, reference_id=inv.id,
                party_name=name, detail=f"of {Decimal(base_payable_total(inv)):,.2f}", posting_date=inv.posting_date,
                due_date=inv.due_date, amount=q2(inv.outstanding_amount),
                age_days=(as_of - (inv.due_date or inv.posting_date)).days,
                overdue=bool(inv.due_date and as_of > inv.due_date), action="Collect, write off or credit note",
            ))

    # supplier bills: ITC at risk after 180 days; MSME after 45 days
    for inv, sup in (await db.execute(
        select(PurchaseInvoice, Supplier).join(Supplier, Supplier.id == PurchaseInvoice.supplier_id)
        .where(PurchaseInvoice.company_id == company_id, PurchaseInvoice.docstatus == 1,
               PurchaseInvoice.is_return.is_(False), PurchaseInvoice.outstanding_amount > 0,
               PurchaseInvoice.posting_date <= as_of - timedelta(days=45))
        .order_by(PurchaseInvoice.posting_date)
    )).all():
        age = (as_of - (inv.bill_date or inv.posting_date)).days
        if age > 180 and Decimal(inv.base_total_taxes_and_charges or 0) > ZERO:
            groups["Supplier bills unpaid 180+ days"].append(OpenItem(
                loop="Supplier bills unpaid 180+ days", reference=inv.name, reference_type="Purchase Invoice",
                reference_id=inv.id, party_name=sup.supplier_name,
                detail=f"GST {Decimal(inv.base_total_taxes_and_charges):,.2f} on the bill",
                posting_date=inv.posting_date, amount=q2(inv.outstanding_amount), age_days=age, overdue=True,
                action="Pay the supplier, or reverse the input credit",
            ))
        if sup.msme_category in ("Micro", "Small") and age > 45:
            groups["MSME bills past 45 days"].append(OpenItem(
                loop="MSME bills past 45 days", reference=inv.name, reference_type="Purchase Invoice",
                reference_id=inv.id, party_name=sup.supplier_name, detail=f"{sup.msme_category} enterprise",
                posting_date=inv.posting_date, due_date=(inv.bill_date or inv.posting_date) + timedelta(days=45),
                amount=q2(inv.outstanding_amount), age_days=age, overdue=True, action="Pay the supplier",
            ))

    # advances left on account
    for pe, cname, sname in (await db.execute(
        select(PaymentEntry, Customer.customer_name, Supplier.supplier_name)
        .outerjoin(Customer, Customer.id == PaymentEntry.party_id)
        .outerjoin(Supplier, Supplier.id == PaymentEntry.party_id)
        .where(PaymentEntry.company_id == company_id, PaymentEntry.docstatus == 1,
               PaymentEntry.payment_type.in_(("Receive", "Pay")), PaymentEntry.unallocated_amount > CENT)
        .order_by(PaymentEntry.posting_date)
    )).all():
        groups["Advances not adjusted"].append(OpenItem(
            loop="Advances not adjusted", reference=pe.name, reference_type="Payment Entry", reference_id=pe.id,
            party_name=cname or sname, detail="received" if pe.payment_type == "Receive" else "paid",
            posting_date=pe.posting_date, amount=q2(pe.unallocated_amount),
            age_days=(as_of - pe.posting_date).days, action="Adjust against invoices",
        ))

    # bank lines with nothing in the books
    for txn in (await db.scalars(
        select(BankTransaction).where(BankTransaction.company_id == company_id,
                                      BankTransaction.status != "Reconciled", BankTransaction.date <= as_of)
        .order_by(BankTransaction.date)
    )).all():
        open_amt = Decimal(txn.unallocated_amount or 0) or (Decimal(txn.deposit) + Decimal(txn.withdrawal))
        groups["Bank lines not reconciled"].append(OpenItem(
            loop="Bank lines not reconciled", reference=txn.name, reference_type="Bank Transaction", reference_id=txn.id,
            detail=txn.description, posting_date=txn.date,
            amount=q2(open_amt if Decimal(txn.deposit) > ZERO else -open_amt),
            age_days=(as_of - txn.date).days, action="Reconcile",
        ))

    _ = TaxPayment
    return OpenItemsReport(as_of=as_of, groups=[
        OpenItemsGroup(loop=k, explanation=_LOOP_TEXT[k], count=len(v), total=q2(sum((i.amount for i in v), ZERO)), items=v)
        for k, v in groups.items()
    ])


async def close_deduction(db: AsyncSession, company_id: uuid.UUID, deduction_id: uuid.UUID,
                          closed_on: date, closure_ref: str | None, user: CurrentUser):
    """Close the loop a deduction opened: TDS seen in 26AS, GST-TDS credited, retention released,
    a supplier's credit note received."""
    from app.models.accounts import PaymentEntry, PaymentEntryDeduction  # noqa: PLC0415
    from app.services.audit import log_audit  # noqa: PLC0415

    ded = await db.get(PaymentEntryDeduction, deduction_id)
    pe = await db.get(PaymentEntry, ded.payment_entry_id) if ded else None
    if ded is None or pe is None or pe.company_id != company_id:
        from app.core.exceptions import NotFoundError  # noqa: PLC0415

        raise NotFoundError("Deduction not found")
    ded.closed_on = closed_on
    ded.closure_ref = closure_ref
    await log_audit(db, doctype="Payment Entry", document_id=pe.id, action="CLOSE_DEDUCTION",
                    user_id=user.id, company_id=company_id)
    await db.commit()
    return ded
