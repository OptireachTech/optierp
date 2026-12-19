"""GST returns — GSTR-1 (outward supplies) and GSTR-3B (summary) — India Compliance Phase 2.

Read-only monthly returns computed from **submitted** Sales/Purchase Invoices, reusing the
existing GST fields (place_of_supply, per-line HSN, the Output/Input GST tax rows). All figures
are base currency (INR) and **net of credit notes** (returns carry negative amounts), the way
the GST portal expects.

Design notes / deliberate simplifications (v1):
- Tax amounts come from the invoices' **actual tax rows** (join to the Account name to bucket
  CGST / SGST / IGST / Cess), so the totals tie to the Output GST ledger.
- Every line gets a **GST rate**: its Item Tax Template rate (for the invoice's own GST heads),
  else the HSN master rate (``_hsn_rates``), snapped to a valid GST slab. The invoice's real tax
  is allocated to its lines by ``taxable × rate`` weight, so nil/exempt lines get zero and the
  allocation still sums to the ledger tax. A document that carries no GST at all (an export or
  SEZ supply under LUT) reports its lines at 0%.
- B2B / B2CL / CDN / export rows carry **one item per rate** (never a blended rate), the way the
  portal requires. The HSN summary (Table 12, split B2B/B2C), the nil/exempt/non-GST table
  (Table 8) and the 3.1 taxable/exempt split are all built from the same line allocation.
- **ITC** (GSTR-3B §4) reads Purchase-Invoice tax rows; an unlabelled "Input GST" head is split to
  IGST vs CGST+SGST by the purchase's inter/intra state, matching the auto-GST posting.
"""

import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.gst_states import gst_state_label_of, state_code_of
from app.models.accounts import AdvanceGstAdjustment, Account, PaymentEntry, PurchaseInvoice, SalesInvoice
from app.models.core import Company
from app.models.selling import Customer
from app.models.stock import Item
from app.schemas.compliance import (
    Cmp08Report,
    CompositionTaxRow,
    Gstr1Advance,
    Gstr1B2B,
    Gstr1B2CS,
    Gstr1DocSummary,
    Gstr1Eco,
    Gstr1Export,
    Gstr1Hsn,
    Gstr1Invoice,
    Gstr1Nil,
    Gstr1RateLine,
    Gstr1Report,
    Gstr1Totals,
    Gstr3bInterStateRow,
    Gstr3bItcRow,
    Gstr3bPaymentRow,
    Gstr3bReport,
    Gstr3bTaxRow,
    Gstr4Report,
    IffReport,
    composition_rate_for,
)
from app.services.accounts_common import _hsn_rates, item_tax_rates
from app.services.gst_settings import get_gst_settings
from app.services.gst_uqc import is_service, uqc_for

ZERO = Decimal("0")
Q2 = Decimal("0.01")

# Inter-state B2C invoices above this value are reported invoice-wise (B2CL); the
# rest are consolidated (B2CS). Reduced from ₹2.5L to ₹1L (Notf. 12/2024).
B2CL_THRESHOLD = Decimal("100000")

# GST rates the portal accepts on a return line (incl. the 2025 40% slab and the special
# 0.1% / 0.25% / 1.5% / 3% / 6% / 7.5% rates).
VALID_RATES = tuple(
    Decimal(r) for r in ("0", "0.1", "0.25", "1", "1.5", "3", "5", "6", "7.5", "12", "18", "28", "40")
)

# GSTR-1 document-summary (Table 13) codes for the document kinds this ERP issues.
DOC_OUTWARD_INVOICE = 1
DOC_CREDIT_NOTE = 5
_DOC_NATURE = {DOC_OUTWARD_INVOICE: "Invoices for outward supply", DOC_CREDIT_NOTE: "Credit Note"}

GSTR1_JSON_VERSION = "GST3.1.6"


def _q(x: Decimal) -> Decimal:
    return Decimal(x or 0).quantize(Q2)


def _snap_rate(rate: Decimal) -> Decimal:
    """The nearest valid GST slab, when within half a percent (paise rounding, a 9+9 split
    summed as 17.99…); otherwise the rate rounded to 2 places (a data problem to surface)."""
    rate = Decimal(rate or 0)
    best = min(VALID_RATES, key=lambda v: abs(v - rate))
    return best if abs(best - rate) <= Decimal("0.5") else rate.quantize(Q2)


def _component(name: str | None) -> str | None:
    """Bucket a tax account/description into a GST component (or None if not GST)."""
    u = (name or "").upper()
    if "IGST" in u:
        return "igst"
    if "CGST" in u:
        return "cgst"
    if "UTGST" in u or "SGST" in u:
        return "sgst"
    if "CESS" in u:
        return "cess"
    return None


def _filing_period(to_date: date) -> str:
    """Portal filing period 'MMYYYY'. Derived from the window's LAST month so a monthly
    return reads as that month and a **quarterly** (QRMP) return reads as the quarter's
    last month — the GST portal's convention for a quarterly GSTR-1/GSTR-3B."""
    return f"{to_date.month:02d}{to_date.year}"


def _fy_quarter(d: date) -> int:
    """Indian financial-year quarter (Q1 Apr–Jun … Q4 Jan–Mar) of a date."""
    return {1: 4, 2: 4, 3: 4, 4: 1, 5: 1, 6: 1, 7: 2, 8: 2, 9: 2, 10: 3, 11: 3, 12: 3}[d.month]


def _fy_start_year(d: date) -> int:
    """Starting calendar year of the Indian FY (Apr–Mar) a date falls in."""
    return d.year if d.month >= 4 else d.year - 1


def _quarter_label(d: date) -> str:
    """CMP-08 quarter label, e.g. 'Q1-2026' (FY starting-year based)."""
    return f"Q{_fy_quarter(d)}-{_fy_start_year(d)}"


def _fy_label(d: date) -> str:
    """Financial-year label, e.g. '2026-27'."""
    start = _fy_start_year(d)
    return f"{start}-{(start + 1) % 100:02d}"


@dataclass
class _Split:
    cgst: Decimal = ZERO
    sgst: Decimal = ZERO
    igst: Decimal = ZERO
    cess: Decimal = ZERO

    @property
    def tax(self) -> Decimal:
        return self.cgst + self.sgst + self.igst

    def add(self, other: "_Split") -> None:
        self.cgst += other.cgst
        self.sgst += other.sgst
        self.igst += other.igst
        self.cess += other.cess


@dataclass
class _Doc:
    """A per-invoice computed record used across the GSTR-1 sections."""

    inv: SalesInvoice
    gstin: str | None
    party_name: str | None
    pos: str  # "NN-State" label
    pos_code: str | None
    inter: bool
    taxable: Decimal
    invoice_value: Decimal
    split: _Split
    rate: Decimal
    is_return: bool
    line_tax: list = field(default_factory=list)  # [(line, treatment, rate, _Split), ...]
    original_value: Decimal | None = None  # a credit note's original invoice value (B2CL test)
    uoms: dict = field(default_factory=dict)  # item_id → item-master UOM (when a line has none)
    expected: list = field(default_factory=list)  # [(treatment, template/HSN rate)] per line
    ecommerce_gstin: str | None = None  # ECO GSTIN this supply was made through (Table 14a)
    # SEZ / Export (zero-rated u/s 16 IGST Act) classification, driving GSTR-1 routing +
    # GSTR-3B 3.1(b). ``zero_rated`` = {SEZ, Export} only (Deemed Export is taxed normally).
    gst_category: str = "Regular"
    export_with_payment: bool = False
    shipping_bill_no: str | None = None
    shipping_bill_date: date | None = None
    port_code: str | None = None

    @property
    def zero_rated(self) -> bool:
        return self.gst_category in ("SEZ", "Export")

    def _reportable(self) -> list:
        """Lines reported in the rate-wise sections (B2B/B2CL/B2CS/CDN/EXP). Nil-rated, exempt
        and non-GST lines go to Table 8 instead — except on a zero-rated (SEZ/export) document,
        which is reported whole in its own section."""
        if self.zero_rated:
            return self.line_tax
        return [lt for lt in self.line_tax if lt[1] == "Taxable"]

    @property
    def has_rate_lines(self) -> bool:
        return bool(self._reportable())

    @property
    def rate_lines(self) -> list[Gstr1RateLine]:
        """The document's reportable lines grouped by GST rate, rounded to paise so the
        rate lines add up exactly to the rounded document totals."""
        groups: dict[Decimal, dict] = {}
        for li, _treatment, rate, s in self._reportable():
            g = groups.setdefault(_q(rate), {"taxable": ZERO, "s": _Split()})
            g["taxable"] += Decimal(li.base_net_amount or 0)
            g["s"].add(s)
        if not groups:
            return []
        rates = sorted(groups, key=lambda r: (-abs(groups[r]["taxable"]), r))
        totals = {
            "taxable": _q(sum((g["taxable"] for g in groups.values()), ZERO)),
            "cgst": _q(self.split.cgst), "sgst": _q(self.split.sgst),
            "igst": _q(self.split.igst), "cess": _q(self.split.cess),
        }
        # nil/exempt lines carry no tax, so the tax totals are the document's own
        out: list[Gstr1RateLine] = []
        used = {k: ZERO for k in totals}
        for i, r in enumerate(rates):
            g = groups[r]
            vals = {
                "taxable": _q(g["taxable"]), "cgst": _q(g["s"].cgst), "sgst": _q(g["s"].sgst),
                "igst": _q(g["s"].igst), "cess": _q(g["s"].cess),
            }
            if i == len(rates) - 1:  # the last slice takes the paise remainder
                vals = {k: totals[k] - used[k] for k in totals}
            for k in used:
                used[k] += vals[k]
            out.append(
                Gstr1RateLine(
                    rate=r, taxable_value=vals["taxable"], cgst=vals["cgst"], sgst=vals["sgst"],
                    igst=vals["igst"], cess=vals["cess"],
                )
            )
        return sorted(out, key=lambda x: x.rate)

    @property
    def main_rate(self) -> Decimal:
        """The rate of the largest slice (the single rate on an ordinary invoice)."""
        lines = self.rate_lines
        if not lines:
            return ZERO
        return max(lines, key=lambda x: (abs(x.taxable_value), x.rate)).rate

    @property
    def reportable_taxable(self) -> Decimal:
        return sum((Decimal(li.base_net_amount or 0) for li, *_ in self._reportable()), ZERO)


def _split_invoice(inv, acct_names: dict, *, inter: bool) -> _Split:
    """Bucket an invoice's actual tax rows into CGST/SGST/IGST/Cess. An unlabelled
    'Input GST' head (purchases) is allocated by the supply's inter/intra split."""
    s = _Split()
    unclassified = ZERO
    for t in inv.taxes:
        amt = Decimal(t.base_tax_amount or 0)
        comp = _component(acct_names.get(t.account_head_id)) or _component(t.description)
        if comp:
            setattr(s, comp, getattr(s, comp) + amt)
        else:
            unclassified += amt
    if unclassified:
        if inter:
            s.igst += unclassified
        else:
            s.cgst += unclassified / 2
            s.sgst += unclassified / 2
    return s


def _expected_rate(li, treatment: str, hsn_rate: dict, tmpl: dict, gst_heads: set) -> Decimal:
    """A line's GST rate before allocation: its Item Tax Template's rate on the invoice's own
    GST heads (a per-item slab override), else the HSN master rate; 0 when not Taxable."""
    if treatment != "Taxable":
        return ZERO
    t = tmpl.get(li.item_id) if li.item_id else None
    if t:
        r = sum((rate for acct, rate in t.items() if acct in gst_heads), ZERO)
        if r > ZERO:
            return r
    return hsn_rate.get(li.hsn_sac_code or "", ZERO)


def _allocate_lines(inv, split: _Split, expected: list[tuple[str, Decimal]]) -> list:
    """Attribute the invoice's real tax to its lines by ``taxable × rate`` weight so
    nil/exempt lines get zero and the allocation sums back to the invoice tax.
    ``expected`` is ``[(treatment, rate), ...]`` aligned with ``inv.items``.
    Returns [(line, treatment, rate, _Split), ...] with each rate a valid GST slab."""
    infos = []
    total_w = ZERO
    for li, (treatment, rate) in zip(inv.items, expected):
        base = Decimal(li.base_net_amount or 0)
        w = abs(base) * rate
        infos.append([li, treatment, rate, w])
        total_w += w
    has_tax = bool(split.tax or split.cess)
    # Fallback: a taxed invoice whose lines carry no known rate — spread the tax over its
    # taxable lines by value so the ledger tax is never lost (rates are then derived below).
    if total_w == ZERO and has_tax:
        taxable = [i for i in infos if i[1] == "Taxable"] or infos
        for i in taxable:
            i[3] = abs(Decimal(i[0].base_net_amount or 0))
        total_w = sum((i[3] for i in taxable), ZERO)

    out = []
    for li, treatment, rate, w in infos:
        frac = (w / total_w) if total_w else ZERO
        s = _Split(
            cgst=split.cgst * frac, sgst=split.sgst * frac, igst=split.igst * frac, cess=split.cess * frac
        )
        if treatment == "Taxable":
            base = Decimal(li.base_net_amount or 0)
            if not has_tax:
                rate = ZERO  # the document carries no GST (e.g. export/SEZ under LUT)
            elif rate == ZERO and s.tax and base:
                rate = abs(s.tax / base * 100)  # no known rate: what the books actually charged
            rate = _snap_rate(rate)
        else:
            rate = ZERO
        out.append((li, treatment, rate, s))
    return out


async def _hsn_treatments(db: AsyncSession, codes: set[str]) -> dict[str, str]:
    """HSN → GST treatment from the master, for free-text lines (no item to read it from).
    A code listed with more than one treatment counts as Taxable."""
    from app.models.core import HsnCode

    if not codes:
        return {}
    found: dict[str, set] = {}
    for code, treatment in (
        await db.execute(select(HsnCode.hsn_code, HsnCode.gst_treatment).where(HsnCode.hsn_code.in_(codes)))
    ).all():
        found.setdefault(code, set()).add(treatment or "Taxable")
    return {c: next(iter(t)) if len(t) == 1 else "Taxable" for c, t in found.items()}


async def _load_docs(
    db: AsyncSession, company: Company, from_date: date, to_date: date
) -> tuple[list[_Doc], dict, dict]:
    """Load submitted sales invoices in the window as computed `_Doc`s, plus the
    account-name map and per-item gst_treatment map."""
    acct_names = dict(
        (
            await db.execute(select(Account.id, Account.account_name).where(Account.company_id == company.id))
        ).all()
    )
    rows = (
        (
            await db.execute(
                select(SalesInvoice)
                .options(selectinload(SalesInvoice.items), selectinload(SalesInvoice.taxes))
                .where(
                    SalesInvoice.company_id == company.id,
                    SalesInvoice.docstatus == 1,
                    SalesInvoice.is_opening.is_(False),
                    SalesInvoice.posting_date >= from_date,
                    SalesInvoice.posting_date <= to_date,
                )
                .order_by(SalesInvoice.posting_date, SalesInvoice.name)
            )
        )
        .scalars()
        .all()
    )
    item_ids = {li.item_id for inv in rows for li in inv.items if li.item_id}
    treat: dict = {}
    item_uom: dict = {}
    if item_ids:
        for iid, treatment, stock_uom in (
            await db.execute(select(Item.id, Item.gst_treatment, Item.stock_uom).where(Item.id.in_(item_ids)))
        ).all():
            treat[iid] = treatment
            item_uom[iid] = stock_uom  # a line without a UOM is counted in stock units
    hsn_codes = {li.hsn_sac_code for inv in rows for li in inv.items if li.hsn_sac_code}
    hsn_rate = await _hsn_rates(db, hsn_codes)
    hsn_treat = await _hsn_treatments(db, {li.hsn_sac_code for inv in rows for li in inv.items
                                           if li.hsn_sac_code and not li.item_id})
    tmpl_rates = await item_tax_rates(db, [li for inv in rows for li in inv.items])

    # A credit note's original invoice value decides B2CL (CDNUR) vs B2C-Small netting.
    orig_ids = {inv.return_against_id for inv in rows if inv.is_return and inv.return_against_id}
    orig_value = (
        dict(
            (
                await db.execute(
                    select(SalesInvoice.id, SalesInvoice.base_grand_total).where(SalesInvoice.id.in_(orig_ids))
                )
            ).all()
        )
        if orig_ids
        else {}
    )

    company_code = state_code_of(company.tax_id)
    docs: list[_Doc] = []
    for inv in rows:
        gstin = inv.customer.tax_id if inv.customer else None
        gstin = gstin.strip() if gstin else None
        registered = bool(gstin and len(gstin) == 15)
        pos = (
            inv.place_of_supply
            if inv.place_of_supply and inv.place_of_supply[:2].isdigit()
            else gst_state_label_of(gstin) or gst_state_label_of(company.tax_id) or ""
        )
        pos_code = pos[:2] if pos[:2].isdigit() else None
        inter = bool(company_code and pos_code and company_code != pos_code)
        eco_gstin = (inv.ecommerce_gstin or "").strip()
        eco_gstin = eco_gstin if len(eco_gstin) == 15 else None
        split = _split_invoice(inv, acct_names, inter=inter)
        taxable = Decimal(inv.base_net_total or 0)
        rate = (split.tax / taxable * 100) if taxable else ZERO
        gst_heads = {
            t.account_head_id
            for t in inv.taxes
            if _component(acct_names.get(t.account_head_id)) or _component(t.description)
        }
        expected = []
        for li in inv.items:
            treatment = (treat.get(li.item_id, "Taxable") if li.item_id
                         else hsn_treat.get(li.hsn_sac_code or "", "Taxable"))
            expected.append((treatment, _expected_rate(li, treatment, hsn_rate, tmpl_rates, gst_heads)))
        ov = orig_value.get(inv.return_against_id) if inv.return_against_id else None
        docs.append(
            _Doc(
                inv=inv,
                gstin=gstin if registered else None,
                party_name=inv.customer.customer_name if inv.customer else None,
                pos=pos,
                pos_code=pos_code,
                inter=inter,
                taxable=taxable,
                invoice_value=Decimal(inv.base_grand_total or 0),
                split=split,
                rate=rate,
                is_return=bool(inv.is_return),
                line_tax=_allocate_lines(inv, split, expected),
                expected=expected,
                original_value=Decimal(ov) if ov is not None else None,
                uoms=item_uom,
                ecommerce_gstin=eco_gstin,
                gst_category=(inv.gst_category or "Regular"),
                export_with_payment=bool(inv.export_with_payment),
                shipping_bill_no=inv.shipping_bill_no,
                shipping_bill_date=inv.shipping_bill_date,
                port_code=inv.port_code,
            )
        )
    return docs, hsn_rate, treat


def _eco_table14(docs: list[_Doc]) -> list[Gstr1Eco]:
    """GSTR-1 Table 14(a): supplies made through each e-commerce operator (u/s 52),
    aggregated per operator GSTIN (net of returns)."""
    agg: dict[str, dict] = {}
    for d in docs:
        if not d.ecommerce_gstin:
            continue
        e = agg.setdefault(d.ecommerce_gstin, {"s": _Split(), "taxable": ZERO, "count": 0})
        e["s"].add(d.split)
        e["taxable"] += d.taxable
        e["count"] += 1
    return [
        Gstr1Eco(
            ecommerce_gstin=gstin,
            taxable_value=_q(e["taxable"]),
            cgst=_q(e["s"].cgst),
            sgst=_q(e["s"].sgst),
            igst=_q(e["s"].igst),
            cess=_q(e["s"].cess),
            invoice_count=e["count"],
        )
        for gstin, e in sorted(agg.items())
    ]


def _advance_rows(agg: dict) -> list[Gstr1Advance]:
    """Build sorted Table-11 rows from a {(pos, supply_type, rate): {"s", "taxable"}} map."""
    return [
        Gstr1Advance(
            place_of_supply=pos,
            supply_type=sply,
            rate=rate,
            gross_advance=_q(e["taxable"]),
            cgst=_q(e["s"].cgst),
            sgst=_q(e["s"].sgst),
            igst=_q(e["s"].igst),
            cess=_q(e["s"].cess),
        )
        for (pos, sply, rate), e in sorted(agg.items(), key=lambda kv: (kv[0][0], str(kv[0][2])))
    ]


async def _load_advances(
    db: AsyncSession, company: Company, from_date: date, to_date: date
) -> tuple[list[Gstr1Advance], list[Gstr1Advance]]:
    """GSTR-1 Table 11: (11A advances received, 11B advances adjusted) for the window.

    11A comes from submitted Receive Payment Entries carrying advance GST; 11B from the
    AdvanceGstAdjustment ledger (joined to a live payment so a cancelled advance drops out).
    Both are consolidated by place-of-supply × rate; the advance is GST-inclusive, so the
    net taxable value backing the tax = tax × 100 / rate."""
    company_state = gst_state_label_of(company.tax_id) or ""

    pes = (
        (
            await db.execute(
                select(PaymentEntry).where(
                    PaymentEntry.company_id == company.id,
                    PaymentEntry.payment_type == "Receive",
                    PaymentEntry.docstatus == 1,
                    PaymentEntry.advance_gst_amount > 0,
                    PaymentEntry.posting_date >= from_date,
                    PaymentEntry.posting_date <= to_date,
                )
            )
        )
        .scalars()
        .all()
    )
    cust_ids = {p.party_id for p in pes if p.party_id}
    cust_gstin = (
        dict((await db.execute(select(Customer.id, Customer.tax_id).where(Customer.id.in_(cust_ids)))).all())
        if cust_ids
        else {}
    )
    received: dict[tuple, dict] = {}
    for p in pes:
        rate = Decimal(p.advance_gst_rate or 0)
        if rate <= ZERO:
            continue
        inter = bool(p.advance_is_inter_state)
        pos = gst_state_label_of(cust_gstin.get(p.party_id)) or company_state
        amt = Decimal(p.advance_gst_amount)
        if inter:
            s = _Split(igst=amt)
        else:
            c = _q(amt / 2)
            s = _Split(cgst=c, sgst=amt - c)
        key = (pos, "INTER" if inter else "INTRA", _q(rate))
        e = received.setdefault(key, {"s": _Split(), "taxable": ZERO})
        e["s"].add(s)
        e["taxable"] += amt * 100 / rate

    adjs = (
        (
            await db.execute(
                select(AdvanceGstAdjustment)
                .join(PaymentEntry, PaymentEntry.id == AdvanceGstAdjustment.payment_entry_id)
                .where(
                    AdvanceGstAdjustment.company_id == company.id,
                    AdvanceGstAdjustment.posting_date >= from_date,
                    AdvanceGstAdjustment.posting_date <= to_date,
                    PaymentEntry.docstatus == 1,
                )
            )
        )
        .scalars()
        .all()
    )
    adjusted: dict[tuple, dict] = {}
    for a in adjs:
        rate = Decimal(a.rate or 0)
        inter = bool(a.igst and a.igst > 0)
        pos = a.place_of_supply or company_state
        tax = Decimal(a.cgst) + Decimal(a.sgst) + Decimal(a.igst)
        key = (pos, "INTER" if inter else "INTRA", _q(rate))
        e = adjusted.setdefault(key, {"s": _Split(), "taxable": ZERO})
        e["s"].add(_Split(cgst=Decimal(a.cgst), sgst=Decimal(a.sgst), igst=Decimal(a.igst), cess=Decimal(a.cess)))
        e["taxable"] += (tax * 100 / rate) if rate else ZERO

    return _advance_rows(received), _advance_rows(adjusted)


def _to_invoice(d: _Doc) -> Gstr1Invoice:
    return Gstr1Invoice(
        invoice_id=d.inv.id,
        name=d.inv.name,
        posting_date=d.inv.posting_date,
        counterparty_gstin=d.gstin,
        invoice_value=_q(d.invoice_value),
        place_of_supply=d.pos,
        reverse_charge=bool(d.inv.is_reverse_charge),
        rate=d.main_rate,
        taxable_value=_q(d.reportable_taxable),
        cgst=_q(d.split.cgst),
        sgst=_q(d.split.sgst),
        igst=_q(d.split.igst),
        cess=_q(d.split.cess),
        items=d.rate_lines,
        is_return=d.is_return,
        gst_category=d.gst_category,
        export_with_payment=d.export_with_payment,
    )


def _to_export(d: _Doc) -> Gstr1Export:
    """GSTR-1 Table 6A row for an export invoice (WPAY = IGST paid, WOPAY = LUT/bond)."""
    return Gstr1Export(
        invoice_id=d.inv.id,
        name=d.inv.name,
        posting_date=d.inv.posting_date,
        export_type="WPAY" if d.export_with_payment else "WOPAY",
        shipping_bill_no=d.shipping_bill_no,
        shipping_bill_date=d.shipping_bill_date,
        port_code=d.port_code,
        invoice_value=_q(d.invoice_value),
        rate=d.main_rate,
        taxable_value=_q(d.reportable_taxable),
        igst=_q(d.split.igst),  # WOPAY → 0
        cess=_q(d.split.cess),
        items=d.rate_lines,
    )


def _is_b2cl_note(d: _Doc) -> bool:
    """A credit note to an unregistered buyer is reported invoice-wise (CDNUR, type B2CL) only
    when it amends a B2C-Large invoice: inter-state and above the threshold. Every other
    unregistered note is netted into B2C-Small instead."""
    value = d.original_value if d.original_value is not None else abs(d.invoice_value)
    return d.inter and abs(value) > B2CL_THRESHOLD


async def gstr1(db: AsyncSession, company: Company, *, from_date: date, to_date: date) -> Gstr1Report:
    """GSTR-1 outward-supply return: B2B, B2C-Large, B2C-Small, credit/debit notes,
    HSN summary and the document-issued summary."""
    docs, _hsn_rate, _treat = await _load_docs(db, company, from_date, to_date)

    b2b_map: dict[str, list[_Doc]] = defaultdict(list)
    b2cl: list[Gstr1Invoice] = []
    b2cs_map: dict[tuple, _Split] = defaultdict(_Split)
    b2cs_taxable: dict[tuple, Decimal] = defaultdict(lambda: ZERO)
    cdnr: list[Gstr1Invoice] = []
    cdnur: list[Gstr1Invoice] = []
    exp: list[Gstr1Export] = []

    def _to_b2cs(d: _Doc) -> None:
        sply = "INTER" if d.inter else "INTRA"
        for rl in d.rate_lines:
            key = (d.pos, sply, rl.rate)
            b2cs_map[key].add(_Split(cgst=rl.cgst, sgst=rl.sgst, igst=rl.igst, cess=rl.cess))
            b2cs_taxable[key] += rl.taxable_value

    for d in docs:
        # A document (or note) with only nil/exempt/non-GST lines lives in Table 8 alone.
        if not d.has_rate_lines:
            continue
        if d.is_return:
            if d.gstin:
                cdnr.append(_to_invoice(d))
            elif d.gst_category == "Export" or _is_b2cl_note(d):
                cdnur.append(_to_invoice(d))
            else:
                _to_b2cs(d)  # a small/intra-state B2C note reduces B2C-Small (negative values)
            continue
        # Exports → Table 6A (an export has no recipient GSTIN and must NOT fall into
        # B2C-Large/Small). SEZ / Deemed Export keep their GSTIN → B2B, tagged at JSON time.
        if d.gst_category == "Export":
            exp.append(_to_export(d))
            continue
        if d.gstin:
            b2b_map[d.gstin].append(d)
        elif d.inter and d.invoice_value > B2CL_THRESHOLD:
            b2cl.append(_to_invoice(d))
        else:
            _to_b2cs(d)

    b2b = []
    for gstin, ds in sorted(b2b_map.items()):
        invoices = [_to_invoice(d) for d in ds]
        b2b.append(
            Gstr1B2B(
                gstin=gstin,
                party_name=ds[0].party_name,
                invoices=invoices,
                taxable_value=_q(sum((d.reportable_taxable for d in ds), ZERO)),
                total_tax=_q(sum((d.split.tax + d.split.cess for d in ds), ZERO)),
            )
        )

    b2cs = [
        Gstr1B2CS(
            place_of_supply=pos,
            supply_type=sply,
            rate=rate,
            taxable_value=_q(b2cs_taxable[(pos, sply, rate)]),
            cgst=_q(s.cgst),
            sgst=_q(s.sgst),
            igst=_q(s.igst),
            cess=_q(s.cess),
        )
        for (pos, sply, rate), s in sorted(b2cs_map.items(), key=lambda kv: (kv[0][0], kv[0][1], kv[0][2]))
        if b2cs_taxable[(pos, sply, rate)] or s.tax or s.cess  # a sale fully returned nets to nothing
    ]

    hsn = _hsn_summary(docs)
    report_docs = _doc_summary(docs, await _cancelled_docs(db, company, from_date, to_date))
    nil = _nil_table(docs)
    eco = _eco_table14(docs)
    advances, advances_adjusted = await _load_advances(db, company, from_date, to_date)

    tx = _Split()
    taxable_total = ZERO
    count = 0
    for d in docs:
        tx.add(d.split)
        taxable_total += d.taxable
        count += 1

    return Gstr1Report(
        gstin=company.tax_id or None,
        filing_period=_filing_period(to_date),
        from_date=from_date,
        to_date=to_date,
        b2b=b2b,
        b2cl=sorted(b2cl, key=lambda i: i.name),
        b2cs=b2cs,
        cdnr=cdnr,
        cdnur=cdnur,
        exp=sorted(exp, key=lambda e: e.name),
        hsn=hsn,
        docs=report_docs,
        nil=nil,
        eco=eco,
        advances=advances,
        advances_adjusted=advances_adjusted,
        totals=Gstr1Totals(
            taxable_value=_q(taxable_total),
            cgst=_q(tx.cgst),
            sgst=_q(tx.sgst),
            igst=_q(tx.igst),
            cess=_q(tx.cess),
            invoice_count=count,
        ),
    )


def _hsn_summary(docs: list[_Doc]) -> list[Gstr1Hsn]:
    """Table 12, split into the B2B tab (registered recipients) and the B2C tab (everyone
    else, exports included), per HSN × rate. Units are portal UQCs; services carry ``NA``
    and no quantity."""
    agg: dict[tuple, dict] = {}
    for d in docs:
        section = "B2B" if d.gstin else "B2C"
        for li, _treatment, rate, s in d.line_tax:
            hsn = (li.hsn_sac_code or "").strip()
            key = (section, hsn, _q(rate))
            service = is_service(hsn)
            e = agg.setdefault(
                key,
                {
                    "desc": li.item_name,
                    "uqc": "NA" if service else uqc_for(li.uom or d.uoms.get(li.item_id)),
                    "qty": ZERO,
                    "taxable": ZERO,
                    "s": _Split(),
                },
            )
            if not service:
                e["qty"] += Decimal(li.qty or 0)  # return lines already carry negative qty
            e["taxable"] += Decimal(li.base_net_amount or 0)
            e["s"].add(s)
    rows = []
    for (section, hsn, rate), e in sorted(agg.items(), key=lambda kv: (kv[0][0], kv[0][1], kv[0][2])):
        rows.append(
            Gstr1Hsn(
                section=section,
                hsn_code=hsn or None,
                description=e["desc"],
                uqc=e["uqc"],
                qty=_q(e["qty"]),
                rate=rate,
                taxable_value=_q(e["taxable"]),
                cgst=_q(e["s"].cgst),
                sgst=_q(e["s"].sgst),
                igst=_q(e["s"].igst),
                cess=_q(e["s"].cess),
            )
        )
    return rows


async def _cancelled_docs(db: AsyncSession, company: Company, from_date: date, to_date: date) -> list:
    """Sales invoices / credit notes dated in the window that were issued and then cancelled
    — the document summary must count them."""
    return (
        await db.execute(
            select(SalesInvoice.name, SalesInvoice.is_return).where(
                SalesInvoice.company_id == company.id,
                SalesInvoice.docstatus == 2,
                SalesInvoice.is_opening.is_(False),
                SalesInvoice.posting_date >= from_date,
                SalesInvoice.posting_date <= to_date,
            )
        )
    ).all()


_SERIES = re.compile(r"^(.*?)(\d+)$")


def _series_of(name: str) -> tuple[str, int]:
    """(series prefix, running number) of a document name like ``SINV/26-27/00042``."""
    m = _SERIES.match(name or "")
    return (m.group(1), int(m.group(2))) if m else (name or "", 0)


def _doc_summary(docs: list[_Doc], cancelled: list) -> list[Gstr1DocSummary]:
    """Table 13 — documents issued, by document type (1 = outward invoices, 5 = credit notes)
    and numbering series, counting cancelled documents."""
    groups: dict[tuple[int, str], dict] = {}

    def _add(name: str, is_return: bool, was_cancelled: bool) -> None:
        prefix, num = _series_of(name)
        kind = DOC_CREDIT_NOTE if is_return else DOC_OUTWARD_INVOICE
        g = groups.setdefault((kind, prefix), {"names": [], "cancelled": 0})
        g["names"].append((num, name))
        if was_cancelled:
            g["cancelled"] += 1

    for d in docs:
        _add(d.inv.name, d.is_return, False)
    for name, is_return in cancelled:
        _add(name, bool(is_return), True)

    out = []
    for (kind, _prefix), g in sorted(groups.items()):
        names = sorted(g["names"])
        total = len(names)
        out.append(
            Gstr1DocSummary(
                doc_num=kind,
                nature=_DOC_NATURE[kind],
                from_no=names[0][1],
                to_no=names[-1][1],
                total_count=total,
                cancelled=g["cancelled"],
                net_issued=total - g["cancelled"],
            )
        )
    return out


_NIL_LABELS = {
    "INTRB2B": "Inter-state supplies to registered persons",
    "INTRAB2B": "Intra-state supplies to registered persons",
    "INTRB2C": "Inter-state supplies to unregistered persons",
    "INTRAB2C": "Intra-state supplies to unregistered persons",
}


def _nil_table(docs: list[_Doc]) -> list[Gstr1Nil]:
    """Table 8 — nil-rated, exempt and non-GST outward supplies, net of credit notes, by
    inter/intra-state × registered/unregistered recipient. Zero-rated (SEZ/export) documents
    are reported in their own sections, not here."""
    agg: dict[str, dict] = {}
    for d in docs:
        if d.zero_rated:
            continue
        for li, treatment, _rate, _s in d.line_tax:
            if treatment == "Taxable":
                continue
            typ = ("INTR" if d.inter else "INTRA") + ("B2B" if d.gstin else "B2C")
            e = agg.setdefault(typ, {"Nil-Rated": ZERO, "Exempt": ZERO, "Non-GST": ZERO})
            e[treatment if treatment in e else "Exempt"] += Decimal(li.base_net_amount or 0)
    return [
        Gstr1Nil(
            supply_type=typ,
            label=_NIL_LABELS[typ],
            nil_rated=_q(agg[typ]["Nil-Rated"]),
            exempt=_q(agg[typ]["Exempt"]),
            non_gst=_q(agg[typ]["Non-GST"]),
        )
        for typ in _NIL_LABELS
        if typ in agg
    ]


def _sum_advances(rows: list[Gstr1Advance]) -> tuple[_Split, Decimal]:
    """Aggregate Table-11 rows into a (_Split, net taxable value)."""
    s = _Split()
    taxable = ZERO
    for r in rows:
        s.cgst += r.cgst
        s.sgst += r.sgst
        s.igst += r.igst
        s.cess += r.cess
        taxable += r.gross_advance
    return s, taxable


HEADS = ("igst", "cgst", "sgst", "cess")


def set_off(liability: dict, rcm: dict, credit: dict) -> tuple[list[Gstr3bPaymentRow], dict]:
    """GSTR-3B Table 6.1: pay each head's liability from credit, then cash (s.49(5), rule 88A).

    * IGST credit goes first, all of it, before any CGST/SGST credit: against IGST, then
      against CGST/SGST — first where their own credit falls short, then anywhere.
    * CGST credit: against CGST, then IGST. Never SGST (and SGST likewise never CGST).
    * SGST credit: against SGST, then IGST, only once the CGST credit is used up for IGST.
    * Cess credit only against cess. Reverse-charge tax is always paid in cash.

    ``liability``/``rcm``/``credit`` map head → amount (negative amounts count as nil).
    Returns the rows and the credit left to carry forward."""
    due = {h: max(Decimal(liability.get(h) or 0), ZERO) for h in HEADS}
    left = {h: max(Decimal(credit.get(h) or 0), ZERO) for h in HEADS}
    paid = {h: {c: ZERO for c in HEADS} for h in HEADS}  # paid[liability head][credit head]

    def use(credit_head: str, liab_head: str, cap: Decimal | None = None) -> None:
        amt = min(left[credit_head], due[liab_head], cap if cap is not None else due[liab_head])
        if amt > 0:
            left[credit_head] -= amt
            due[liab_head] -= amt
            paid[liab_head][credit_head] += amt

    use("igst", "igst")
    for head in ("cgst", "sgst"):  # where the head's own credit won't cover it
        use("igst", head, cap=max(due[head] - left[head], ZERO))
    for head in ("cgst", "sgst"):
        use("igst", head)
    use("cgst", "cgst")
    use("sgst", "sgst")
    use("cgst", "igst")
    use("sgst", "igst")
    use("cess", "cess")

    rows = [
        Gstr3bPaymentRow(
            head=h.upper() if h != "cess" else "Cess",
            liability=_q(Decimal(liability.get(h) or 0)),
            rcm_liability=_q(Decimal(rcm.get(h) or 0)),
            paid_igst_itc=_q(paid[h]["igst"]), paid_cgst_itc=_q(paid[h]["cgst"]),
            paid_sgst_itc=_q(paid[h]["sgst"]), paid_cess_itc=_q(paid[h]["cess"]),
            paid_cash=_q(due[h] + max(Decimal(rcm.get(h) or 0), ZERO)),
        )
        for h in HEADS
    ]
    return rows, left


async def gstr3b(db: AsyncSession, company: Company, *, from_date: date, to_date: date) -> Gstr3bReport:
    """GSTR-3B summary: §3.1 outward tax liability, §3.2 inter-state to unregistered,
    §4 eligible ITC (from Purchase Invoices)."""
    docs, _hsn_rate, _treat = await _load_docs(db, company, from_date, to_date)

    taxable = _Split()  # 3.1(a) tax
    taxable_value = ZERO
    zero_rated = _Split()  # 3.1(b) tax (IGST only, with-payment exports/SEZ)
    zero_rated_value = ZERO
    nil_exempt_value = ZERO
    non_gst_value = ZERO
    inter_unreg: dict[str, dict] = {}

    for d in docs:
        # Zero-rated (SEZ / Export u/s 16 IGST Act) is a DOCUMENT-level category, not a per-line
        # treatment: the whole document → 3.1(b), and is excluded from 3.1(a)/(c)/(e) and the 3.2
        # memo. Under LUT d.split is empty (no tax); with payment it carries IGST. Returns net in
        # via their negative d.taxable/d.split. (Deemed Export is NOT zero-rated → falls through.)
        if d.zero_rated:
            zero_rated_value += d.taxable
            zero_rated.add(d.split)
            continue
        for li, treatment, _rate, s in d.line_tax:
            val = Decimal(li.base_net_amount or 0)
            if treatment in ("Nil-Rated", "Exempt"):
                nil_exempt_value += val
            elif treatment == "Non-GST":
                non_gst_value += val
            else:  # Taxable
                taxable_value += val
                taxable.add(s)
                # 3.2: inter-state, unregistered recipient
                if d.inter and not d.gstin:
                    e = inter_unreg.setdefault(d.pos, {"val": ZERO, "igst": ZERO})
                    e["val"] += val
                    e["igst"] += s.igst

    # 3.1(a) also carries the NET tax on advances: advances received this period add
    # liability, advances adjusted (against invoices that now carry their own output GST)
    # subtract it — so the tax is never counted twice. GSTR-3B then ties to GSTR-1 Table 11.
    advances, advances_adjusted = await _load_advances(db, company, from_date, to_date)
    adv_recv, adv_recv_val = _sum_advances(advances)
    adv_adj, adv_adj_val = _sum_advances(advances_adjusted)
    taxable.cgst += adv_recv.cgst - adv_adj.cgst
    taxable.sgst += adv_recv.sgst - adv_adj.sgst
    taxable.igst += adv_recv.igst - adv_adj.igst
    taxable.cess += adv_recv.cess - adv_adj.cess
    taxable_value += adv_recv_val - adv_adj_val

    # 3.1(d) inward reverse charge + §4 ITC — from purchase invoices.
    rcm, itc_rcm, itc_other = await _purchase_itc(db, company, from_date, to_date)

    outward = [
        Gstr3bTaxRow(
            label="(a) Outward taxable supplies (other than zero-rated, nil, exempt)",
            taxable_value=_q(taxable_value),
            igst=_q(taxable.igst),
            cgst=_q(taxable.cgst),
            sgst=_q(taxable.sgst),
            cess=_q(taxable.cess),
        ),
        Gstr3bTaxRow(
            label="(b) Outward taxable supplies (zero-rated)",
            taxable_value=_q(zero_rated_value),
            # zero-rated supplies are always inter-state → IGST only (never CGST/SGST)
            igst=_q(zero_rated.igst), cgst=ZERO, sgst=ZERO, cess=_q(zero_rated.cess),
        ),
        Gstr3bTaxRow(
            label="(c) Other outward supplies (nil-rated, exempt)",
            taxable_value=_q(nil_exempt_value), igst=ZERO, cgst=ZERO, sgst=ZERO, cess=ZERO,
        ),
        Gstr3bTaxRow(
            label="(d) Inward supplies (liable to reverse charge)",
            taxable_value=_q(rcm["val"]),
            igst=_q(rcm["s"].igst), cgst=_q(rcm["s"].cgst), sgst=_q(rcm["s"].sgst), cess=_q(rcm["s"].cess),
        ),
        Gstr3bTaxRow(
            label="(e) Non-GST outward supplies",
            taxable_value=_q(non_gst_value), igst=ZERO, cgst=ZERO, sgst=ZERO, cess=ZERO,
        ),
    ]

    itc = [
        Gstr3bItcRow(
            label="(A)(3) Inward supplies liable to reverse charge",
            igst=_q(itc_rcm.igst), cgst=_q(itc_rcm.cgst), sgst=_q(itc_rcm.sgst), cess=_q(itc_rcm.cess),
        ),
        Gstr3bItcRow(
            label="(A)(5) All other ITC",
            igst=_q(itc_other.igst), cgst=_q(itc_other.cgst), sgst=_q(itc_other.sgst), cess=_q(itc_other.cess),
        ),
    ]

    # net payable = output tax (3.1a + 3.1b zero-rated-with-payment IGST + 3.1d reverse-charge
    # liability) − eligible ITC. With-payment export IGST is a genuine liability discharged then
    # separately refunded, so it is added here; under LUT zero_rated.igst is 0 (no effect).
    net = Gstr3bTaxRow(
        label="Net tax payable",
        taxable_value=ZERO,
        igst=_q(taxable.igst + zero_rated.igst + rcm["s"].igst - itc_rcm.igst - itc_other.igst),
        cgst=_q(taxable.cgst + rcm["s"].cgst - itc_rcm.cgst - itc_other.cgst),
        sgst=_q(taxable.sgst + rcm["s"].sgst - itc_rcm.sgst - itc_other.sgst),
        cess=_q(taxable.cess + zero_rated.cess + rcm["s"].cess - itc_rcm.cess - itc_other.cess),
    )
    payment, carried = set_off(
        {"igst": taxable.igst + zero_rated.igst, "cgst": taxable.cgst, "sgst": taxable.sgst,
         "cess": taxable.cess + zero_rated.cess},
        {h: getattr(rcm["s"], h) for h in HEADS},
        {h: getattr(itc_rcm, h) + getattr(itc_other, h) for h in HEADS},
    )

    return Gstr3bReport(
        gstin=company.tax_id or None,
        filing_period=_filing_period(to_date),
        from_date=from_date,
        to_date=to_date,
        outward=outward,
        inter_state_unreg=[
            Gstr3bInterStateRow(place_of_supply=pos, taxable_value=_q(e["val"]), igst=_q(e["igst"]))
            for pos, e in sorted(inter_unreg.items())
        ],
        itc=itc,
        net_tax_payable=net,
        payment=payment,
        itc_carried_forward=Gstr3bItcRow(label="Credit carried forward", **{h: _q(carried[h]) for h in HEADS}),
        cash_payable=_q(sum((r.paid_cash for r in payment), ZERO)),
    )


async def _purchase_itc(
    db: AsyncSession, company: Company, from_date: date, to_date: date
) -> tuple[dict, _Split, _Split]:
    """Read Purchase-Invoice tax rows → (reverse-charge liability+base, RCM ITC, other ITC)."""
    acct_names = dict(
        (
            await db.execute(select(Account.id, Account.account_name).where(Account.company_id == company.id))
        ).all()
    )
    rows = (
        (
            await db.execute(
                select(PurchaseInvoice)
                .options(selectinload(PurchaseInvoice.taxes))
                .where(
                    PurchaseInvoice.company_id == company.id,
                    PurchaseInvoice.docstatus == 1,
                    PurchaseInvoice.is_opening.is_(False),
                    PurchaseInvoice.posting_date >= from_date,
                    PurchaseInvoice.posting_date <= to_date,
                )
            )
        )
        .scalars()
        .all()
    )
    company_code = state_code_of(company.tax_id)
    rcm = {"val": ZERO, "s": _Split()}
    itc_rcm = _Split()
    itc_other = _Split()
    for inv in rows:
        sup_gstin = inv.supplier.tax_id if inv.supplier else None
        sup_code = state_code_of(sup_gstin)
        inter = bool(company_code and sup_code and company_code != sup_code)
        inp, outp = _purchase_split(inv, acct_names, inter=inter)
        if inv.is_reverse_charge:
            # RCM: the Input-GST head is the ITC (4A3); the Output-GST heads are the
            # self-assessed liability (3.1d). A legacy RCM bill with only an Input head
            # falls back to using it for both sides (they net to zero, which is correct).
            rcm["val"] += Decimal(inv.base_net_total or 0)
            liability = outp if (outp.tax or outp.cess) else inp
            rcm["s"].add(liability)
            itc_rcm.add(inp)
        else:
            itc_other.add(inp)
    return rcm, itc_rcm, itc_other


def _purchase_split(inv, acct_names: dict, *, inter: bool) -> tuple[_Split, _Split]:
    """Split a purchase invoice's tax rows into (input-tax-credit heads, output/RCM-liability
    heads). An unlabelled 'Input GST' head is treated as ITC and allocated by inter/intra."""
    inp = _Split()
    outp = _Split()
    inp_unclassified = ZERO
    for t in inv.taxes:
        amt = Decimal(t.base_tax_amount or 0)
        name = acct_names.get(t.account_head_id) or ""
        comp = _component(name) or _component(t.description)
        if "INPUT" in name.upper() or "INPUT" in (t.description or "").upper():
            if comp:
                setattr(inp, comp, getattr(inp, comp) + amt)
            else:
                inp_unclassified += amt
        elif comp:  # an Output GST head → liability side
            setattr(outp, comp, getattr(outp, comp) + amt)
        else:
            inp_unclassified += amt
    if inp_unclassified:
        if inter:
            inp.igst += inp_unclassified
        else:
            inp.cgst += inp_unclassified / 2
            inp.sgst += inp_unclassified / 2
    return inp, outp


# --------------------------------------------------------------------------------------
# IFF — Invoice Furnishing Facility (QRMP months 1 & 2 of a quarter).
#
# A QRMP filer furnishes B2B (+ B2CL + credit/debit notes) monthly via IFF, then the full
# quarterly GSTR-1 (with B2CS/HSN/docs) at quarter end. IFF is therefore GSTR-1 restricted
# to the invoice-wise sections, so it is derived from `gstr1()` — no duplicated bucketing.
# --------------------------------------------------------------------------------------


async def iff(db: AsyncSession, company: Company, *, from_date: date, to_date: date) -> IffReport:
    """IFF for a month: the B2B / B2C-Large / credit-debit-note sections of GSTR-1, with
    totals over only those furnished documents."""
    g1 = await gstr1(db, company, from_date=from_date, to_date=to_date)

    tx = _Split()
    taxable = ZERO
    count = 0

    def _acc(inv: Gstr1Invoice) -> None:
        nonlocal taxable, count
        tx.cgst += inv.cgst
        tx.sgst += inv.sgst
        tx.igst += inv.igst
        tx.cess += inv.cess
        taxable += inv.taxable_value
        count += 1

    for blk in g1.b2b:
        for inv in blk.invoices:
            _acc(inv)
    for inv in g1.b2cl:
        _acc(inv)
    for inv in g1.cdnr:
        _acc(inv)
    for inv in g1.cdnur:
        _acc(inv)

    return IffReport(
        gstin=g1.gstin,
        filing_period=g1.filing_period,
        from_date=from_date,
        to_date=to_date,
        b2b=g1.b2b,
        b2cl=g1.b2cl,
        cdnr=g1.cdnr,
        cdnur=g1.cdnur,
        totals=Gstr1Totals(
            taxable_value=_q(taxable),
            cgst=_q(tx.cgst),
            sgst=_q(tx.sgst),
            igst=_q(tx.igst),
            cess=_q(tx.cess),
            invoice_count=count,
        ),
    )


def iff_json(report: IffReport) -> dict:
    """Serialise IFF to the portal JSON — the GSTR-1 schema with only the furnished
    (b2b / b2cl / cdnr / cdnur) sections."""
    shell = Gstr1Report(
        gstin=report.gstin,
        filing_period=report.filing_period,
        from_date=report.from_date,
        to_date=report.to_date,
        b2b=report.b2b,
        b2cl=report.b2cl,
        b2cs=[],
        cdnr=report.cdnr,
        cdnur=report.cdnur,
        hsn=[],
        docs=[],
        totals=report.totals,
    )
    return gstr1_json(shell)


# --------------------------------------------------------------------------------------
# Composition scheme — CMP-08 (quarterly) + GSTR-4 (annual).
#
# A composition dealer's outward supplies carry NO output GST (Bill of Supply — the tax
# engine suppresses it). Their liability is a flat composite tax on turnover plus the
# reverse-charge tax self-assessed on inward supplies. Both reuse `_load_docs` (outward
# turnover, net of returns) and `_purchase_itc` (inward RCM liability).
# --------------------------------------------------------------------------------------


def _composition_tax(turnover: Decimal, rate: Decimal) -> tuple[Decimal, Decimal]:
    """Composite tax on turnover, split equally CGST/SGST (composition = intra-state only)."""
    half = turnover * rate / 100 / 2
    return half, half


async def cmp08(db: AsyncSession, company: Company, *, from_date: date, to_date: date) -> Cmp08Report:
    """CMP-08 — quarterly self-assessed composition tax: 3(1) composite tax on outward
    turnover, 3(2) tax on inward reverse-charge supplies, 3(3) total payable."""
    settings = await get_gst_settings(db, company.id)
    rate = composition_rate_for(settings.composition_category)

    docs, _hsn_rate, _treat = await _load_docs(db, company, from_date, to_date)
    turnover = sum((d.taxable for d in docs), ZERO)  # net of returns
    out_cgst, out_sgst = _composition_tax(turnover, rate)

    rcm, _itc_rcm, _itc_other = await _purchase_itc(db, company, from_date, to_date)
    rs = rcm["s"]

    rows = [
        CompositionTaxRow(
            label="3(1) Outward supplies (composition levy)",
            taxable_value=_q(turnover), igst=ZERO, cgst=_q(out_cgst), sgst=_q(out_sgst), cess=ZERO,
        ),
        CompositionTaxRow(
            label="3(2) Inward supplies attracting reverse charge",
            taxable_value=_q(rcm["val"]), igst=_q(rs.igst), cgst=_q(rs.cgst), sgst=_q(rs.sgst), cess=_q(rs.cess),
        ),
    ]
    payable = CompositionTaxRow(
        label="3(3) Tax payable",
        taxable_value=ZERO,
        igst=_q(rs.igst),
        cgst=_q(out_cgst + rs.cgst),
        sgst=_q(out_sgst + rs.sgst),
        cess=_q(rs.cess),
    )
    rows.append(payable)
    total_tax = payable.igst + payable.cgst + payable.sgst + payable.cess

    return Cmp08Report(
        gstin=company.tax_id or None,
        filing_period=_quarter_label(from_date),
        from_date=from_date,
        to_date=to_date,
        composition_category=settings.composition_category,
        composition_rate=rate,
        rows=rows,
        total_tax=_q(total_tax),
    )


async def gstr4(db: AsyncSession, company: Company, *, from_date: date, to_date: date) -> Gstr4Report:
    """GSTR-4 — the composition dealer's annual return: outward turnover + composite tax
    (Table 6), inward reverse-charge (Table 4B), a per-quarter breakdown (the CMP-08s),
    and the total annual tax."""
    settings = await get_gst_settings(db, company.id)
    rate = composition_rate_for(settings.composition_category)

    docs, _hsn_rate, _treat = await _load_docs(db, company, from_date, to_date)
    turnover = sum((d.taxable for d in docs), ZERO)
    out_cgst, out_sgst = _composition_tax(turnover, rate)

    rcm, _itc_rcm, _itc_other = await _purchase_itc(db, company, from_date, to_date)
    rs = rcm["s"]

    outward = CompositionTaxRow(
        label="Table 6 — Outward supplies (composition levy)",
        taxable_value=_q(turnover), igst=ZERO, cgst=_q(out_cgst), sgst=_q(out_sgst), cess=ZERO,
    )
    inward = CompositionTaxRow(
        label="Table 4B — Inward supplies (reverse charge)",
        taxable_value=_q(rcm["val"]), igst=_q(rs.igst), cgst=_q(rs.cgst), sgst=_q(rs.sgst), cess=_q(rs.cess),
    )
    total = CompositionTaxRow(
        label="Total tax payable",
        taxable_value=ZERO,
        igst=_q(rs.igst), cgst=_q(out_cgst + rs.cgst), sgst=_q(out_sgst + rs.sgst), cess=_q(rs.cess),
    )

    # per-quarter turnover → composite tax (what each CMP-08 declared)
    q_turnover: dict[int, Decimal] = defaultdict(lambda: ZERO)
    for d in docs:
        q_turnover[_fy_quarter(d.inv.posting_date)] += d.taxable
    quarters = []
    for q in sorted(q_turnover):
        c, s = _composition_tax(q_turnover[q], rate)
        quarters.append(
            CompositionTaxRow(
                label=f"Q{q}", taxable_value=_q(q_turnover[q]), igst=ZERO, cgst=_q(c), sgst=_q(s), cess=ZERO,
            )
        )

    total_tax = total.igst + total.cgst + total.sgst + total.cess
    return Gstr4Report(
        gstin=company.tax_id or None,
        filing_period=_fy_label(from_date),
        from_date=from_date,
        to_date=to_date,
        composition_category=settings.composition_category,
        composition_rate=rate,
        rows=[outward, inward, total],
        quarters=quarters,
        total_tax=_q(total_tax),
    )


# --------------------------------------------------------------------------------------
# GSTR-1 portal JSON export (GST return offline-tool schema, subset).
# --------------------------------------------------------------------------------------


def _idt(d: date) -> str:
    return d.strftime("%d-%m-%Y")


def _b2b_inv_typ(inv: Gstr1Invoice) -> str:
    """Portal B2B invoice type: SEZ with/without payment, Deemed Export, else Regular."""
    if inv.gst_category == "SEZ":
        return "SEZWP" if inv.export_with_payment else "SEZWOP"
    if inv.gst_category == "Deemed Export":
        return "DE"
    return "R"


def _cdnur_typ(inv: Gstr1Invoice) -> str:
    """Portal CDNUR note type: export credit/debit notes are EXPWP/EXPWOP, else B2CL."""
    if inv.gst_category == "Export":
        return "EXPWP" if inv.export_with_payment else "EXPWOP"
    return "B2CL"


def _f(x: Decimal) -> float:
    return float(_q(x))


def _itm_det(rl: Gstr1RateLine, *, inter: bool, absolute: bool = False) -> dict:
    """One rate slice as portal ``itm_det``: IGST for an inter-state supply, else CGST+SGST."""
    v = abs if absolute else (lambda x: x)
    det = {"txval": _f(v(rl.taxable_value)), "rt": float(rl.rate)}
    if inter:
        det["iamt"] = _f(v(rl.igst))
    else:
        det["camt"] = _f(v(rl.cgst))
        det["samt"] = _f(v(rl.sgst))
    det["csamt"] = _f(v(rl.cess))
    return det


def _is_inter(inv: Gstr1Invoice, company_code: str | None) -> bool:
    """IGST vs CGST+SGST for the JSON: the tax actually booked decides; a document with no
    tax falls back to place of supply vs the company's state (SEZ/export: always inter)."""
    if inv.igst:
        return True
    if inv.cgst or inv.sgst:
        return False
    if inv.gst_category in ("SEZ", "Export"):
        return True
    return bool(company_code and inv.place_of_supply[:2] != company_code)


def _itms(inv: Gstr1Invoice, company_code: str | None, *, absolute: bool = False) -> list[dict]:
    """One portal item per tax rate (``num`` 1..n)."""
    inter = _is_inter(inv, company_code)
    return [
        {"num": i + 1, "itm_det": _itm_det(rl, inter=inter, absolute=absolute)}
        for i, rl in enumerate(inv.items)
    ]


def gstr1_json(report: Gstr1Report) -> dict:
    """Serialise a GSTR-1 report to the GST portal's offline-tool JSON: b2b, b2cl, b2cs, exp,
    cdnr, cdnur, nil, hsn (B2B/B2C tabs), doc_issue, at/txpd and supeco."""
    company_code = state_code_of(report.gstin)

    b2b = [
        {
            "ctin": blk.gstin,
            "inv": [
                {
                    "inum": inv.name,
                    "idt": _idt(inv.posting_date),
                    "val": _f(inv.invoice_value),
                    "pos": inv.place_of_supply[:2],
                    "rchrg": "Y" if inv.reverse_charge else "N",
                    "inv_typ": _b2b_inv_typ(inv),
                    "itms": _itms(inv, company_code),
                }
                for inv in blk.invoices
            ],
        }
        for blk in report.b2b
    ]

    b2cl_map: dict[str, list[Gstr1Invoice]] = defaultdict(list)
    for inv in report.b2cl:
        b2cl_map[inv.place_of_supply[:2]].append(inv)
    b2cl = [
        {
            "pos": pos,
            "inv": [
                {"inum": inv.name, "idt": _idt(inv.posting_date), "val": _f(inv.invoice_value), "itms": _itms(inv, company_code)}
                for inv in invs
            ],
        }
        for pos, invs in sorted(b2cl_map.items())
    ]

    exp_map: dict[str, list[Gstr1Export]] = defaultdict(list)
    for e in report.exp:
        exp_map[e.export_type].append(e)
    exp = [
        {
            "exp_typ": exp_typ,
            "inv": [
                {
                    "inum": e.name,
                    "idt": _idt(e.posting_date),
                    "val": _f(e.invoice_value),
                    "sbpcode": e.port_code or "",
                    "sbnum": e.shipping_bill_no or "",
                    "sbdt": _idt(e.shipping_bill_date) if e.shipping_bill_date else "",
                    "itms": [
                        {"txval": _f(rl.taxable_value), "rt": float(rl.rate), "iamt": _f(rl.igst), "csamt": _f(rl.cess)}
                        for rl in e.items
                    ],
                }
                for e in invs
            ],
        }
        for exp_typ, invs in sorted(exp_map.items())
    ]

    b2cs = [
        {
            "sply_ty": row.supply_type,
            "pos": row.place_of_supply[:2],
            "typ": "OE",
            "txval": _f(row.taxable_value),
            "rt": float(row.rate),
            "iamt": _f(row.igst),
            "camt": _f(row.cgst),
            "samt": _f(row.sgst),
            "csamt": _f(row.cess),
        }
        for row in report.b2cs
    ]

    def _note(inv: Gstr1Invoice, *, unreg: bool) -> dict:
        n = {
            "ntty": "C",
            "nt_num": inv.name,
            "nt_dt": _idt(inv.posting_date),
            "val": _f(abs(inv.invoice_value)),
        }
        if unreg:
            typ = _cdnur_typ(inv)
            n["typ"] = typ
            if typ == "B2CL":
                n["pos"] = inv.place_of_supply[:2]
        else:
            n["pos"] = inv.place_of_supply[:2]
            n["rchrg"] = "Y" if inv.reverse_charge else "N"
            n["inv_typ"] = _b2b_inv_typ(inv)
        n["itms"] = _itms(inv, company_code, absolute=True)
        return n

    def _hsn_rows(section: str) -> list[dict]:
        rows = [r for r in report.hsn if r.section == section]
        return [
            {
                "num": i + 1,
                "hsn_sc": row.hsn_code,
                "desc": row.description,
                "uqc": row.uqc or "OTH",
                "qty": float(row.qty),
                "rt": float(row.rate),
                "txval": _f(row.taxable_value),
                "iamt": _f(row.igst),
                "camt": _f(row.cgst),
                "samt": _f(row.sgst),
                "csamt": _f(row.cess),
            }
            for i, row in enumerate(rows)
        ]

    out: dict = {
        "gstin": report.gstin,
        "fp": report.filing_period,
        "version": GSTR1_JSON_VERSION,
        "hash": "hash",
    }
    if b2b:
        out["b2b"] = b2b
    if b2cl:
        out["b2cl"] = b2cl
    if b2cs:
        out["b2cs"] = b2cs
    if exp:
        out["exp"] = exp  # Table 6A — exports (EXPWP/EXPWOP)
    if report.cdnr:
        cdnr_map: dict[str, list[Gstr1Invoice]] = defaultdict(list)
        for inv in report.cdnr:
            cdnr_map[inv.counterparty_gstin or ""].append(inv)
        out["cdnr"] = [
            {"ctin": ctin, "nt": [_note(inv, unreg=False) for inv in invs]} for ctin, invs in sorted(cdnr_map.items())
        ]
    if report.cdnur:
        out["cdnur"] = [_note(inv, unreg=True) for inv in report.cdnur]
    if report.nil:
        out["nil"] = {
            "inv": [
                {
                    "sply_ty": r.supply_type,
                    "nil_amt": _f(r.nil_rated),
                    "expt_amt": _f(r.exempt),
                    "ngsup_amt": _f(r.non_gst),
                }
                for r in report.nil
            ]
        }
    if report.hsn:
        # Table 12 since the May 2025 tax period: a B2B tab and a B2C tab.
        out["hsn"] = {"hsn_b2b": _hsn_rows("B2B"), "hsn_b2c": _hsn_rows("B2C")}
    if report.docs:
        out["doc_issue"] = {
            "doc_det": [
                {
                    "doc_num": kind,
                    "docs": [
                        {
                            "num": i + 1,
                            "from": doc.from_no,
                            "to": doc.to_no,
                            "totnum": doc.total_count,
                            "cancel": doc.cancelled,
                            "net_issue": doc.net_issued,
                        }
                        for i, doc in enumerate(d for d in report.docs if d.doc_num == kind)
                    ],
                }
                for kind in sorted({d.doc_num for d in report.docs})
            ]
        }

    def _adv(rows: list[Gstr1Advance]) -> list[dict]:
        by_pos: dict[str, list[Gstr1Advance]] = defaultdict(list)
        for r in rows:
            by_pos[r.place_of_supply[:2]].append(r)
        return [
            {
                "pos": pos,
                "sply_ty": rs[0].supply_type,
                "itms": [
                    {
                        "rt": float(r.rate),
                        "ad_amt": float(r.gross_advance),
                        "iamt": float(r.igst),
                        "camt": float(r.cgst),
                        "samt": float(r.sgst),
                        "csamt": float(r.cess),
                    }
                    for r in rs
                ],
            }
            for pos, rs in sorted(by_pos.items())
        ]

    if report.advances:
        out["at"] = _adv(report.advances)  # Table 11A — advances received
    if report.advances_adjusted:
        out["txpd"] = _adv(report.advances_adjusted)  # Table 11B — advances adjusted
    if report.eco:
        # Table 14(a) — supplies through e-commerce operators, TCS collected u/s 52.
        out["supeco"] = {
            "clttx": [
                {
                    "etin": r.ecommerce_gstin,
                    "suppval": float(r.taxable_value),
                    "igst": float(r.igst),
                    "cgst": float(r.cgst),
                    "sgst": float(r.sgst),
                    "cess": float(r.cess),
                }
                for r in report.eco
            ]
        }
    return out
