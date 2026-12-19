"""India compliance schemas — GST Settings (per-company config the GST layer reads),
the HSN → GST-rate lookup result, and the GST returns (GSTR-1 / GSTR-3B)."""

import re
import uuid
from datetime import date
from decimal import Decimal

from pydantic import BaseModel, field_validator

from app.core.sensitivity import pii_field

REGISTRATION_TYPES = ("Regular", "Composition")
FILING_CADENCES = ("Monthly", "QRMP")

# Composition-scheme categories → the fixed composite tax rate on turnover.
# Traders & manufacturers 1% (0.5% CGST + 0.5% SGST), restaurants 5% (2.5%+2.5%),
# other service providers 6% (3%+3%, sec 10(2A)). Split equally CGST/SGST — a
# composition dealer makes only intra-state outward supplies (no IGST).
COMPOSITION_CATEGORIES = {
    "Trader": Decimal("1"),
    "Manufacturer": Decimal("1"),
    "Restaurant": Decimal("5"),
    "Service Provider": Decimal("6"),
}


def composition_rate_for(category: str | None) -> Decimal:
    """The composite tax rate (%) on turnover for a composition category (default 1%)."""
    return COMPOSITION_CATEGORIES.get(category or "", Decimal("1"))


class HsnCodeMatch(BaseModel):
    """One match from the HSN "search by product name / code" lookup.

    ``gst_rate`` is the standard slab (0/5/12/18/28); the Item form maps it to the
    matching *GST {rate}%* Item Tax Template so the rate applies on invoices, and
    copies ``hsn_code`` + ``gst_treatment`` onto the item."""

    model_config = {"from_attributes": True}

    hsn_code: str
    description: str
    gst_rate: Decimal
    gst_treatment: str
    chapter: int | None = None
    schedule: str | None = None


# Sales invoice (and credit note) numbering. GST Rule 46: at most 16 characters, only letters,
# digits, '-' and '/', unique within the financial year. ``.FY.`` restarts the count each April.
DEFAULT_SALES_INVOICE_SERIES = "SINV/.FY./"
GST_DOC_NUMBER_MAX = 16
_SERIES_TOKENS = {"YYYY", "YY", "MM", "DD", "FY"}
_SERIES_LITERAL = re.compile(r"^[A-Za-z0-9/\-]*$")


def gst_series_problem(pattern: str) -> str | None:
    """Why a sales-invoice series can't be used for GST invoices — or ``None`` when it can."""
    from app.core.naming import _HASH_RUN, expand_series, format_name

    p = (pattern or "").strip()
    if not p:
        return "the numbering series is empty"
    for part in p.split("."):
        if part in _SERIES_TOKENS or _HASH_RUN.fullmatch(part):
            continue
        if not _SERIES_LITERAL.match(part):
            return "only letters, digits, '-' and '/' are allowed (plus .FY. .YYYY. .YY. .MM. .DD. and .###.)"
    # the longest a number gets in a normal year: a 4-digit year, a 5-character FY
    prefix, digits = expand_series(p, date(2026, 12, 31))
    longest = format_name(prefix, 1, digits)
    if len(longest) > GST_DOC_NUMBER_MAX:
        return (
            f"numbers would be {len(longest)} characters (e.g. {longest}); "
            f"GST allows at most {GST_DOC_NUMBER_MAX}"
        )
    return None


class GstSettings(BaseModel):
    """Per-company GST configuration. Policy fields are stored; ``gstin`` and ``gst_state``
    are **derived from the Company** on read (single source of truth = ``Company.tax_id``)
    and ignored on save."""

    # --- stored policy ---
    registration_type: str = "Regular"  # Regular | Composition
    filing_cadence: str = "Monthly"  # Monthly | QRMP — only meaningful for Regular dealers
    # Composition dealers file CMP-08 (quarterly) + GSTR-4 (annual), issue a Bill of Supply
    # (no output GST), and pay a flat composite tax on turnover per this category:
    composition_category: str = "Trader"  # Trader/Manufacturer 1%, Restaurant 5%, Service 6%
    e_invoice_applicable: bool = False  # generate e-invoice (IRN/QR) for B2B
    e_way_bill_applicable: bool = False  # generate e-way bills for goods movement
    is_sez: bool = False  # company is an SEZ unit
    # Book output GST on advances received for SERVICES at receipt (Regular dealers only;
    # goods advances are exempt per Notf. 66/2017). Reported in GSTR-1 Table 11 + 3B 3.1(a).
    collect_gst_on_advances: bool = True
    # This company is itself an e-commerce OPERATOR that collects TCS u/s 52 and files GSTR-8.
    is_ecommerce_operator: bool = False
    tcs_rate: Decimal = Decimal("0.5")  # ECO TCS rate u/s 52 (0.5%)
    # GSP/IRP/NIC integration (Phase 5). The provider NAME selects a pluggable adapter;
    # its per-tenant CREDENTIALS live in a secure store (env / secret manager), never in
    # this settings blob. Empty / "none" ⇒ JSON-only (the offline-tool export).
    gsp_provider: str | None = None
    # How sales invoices and credit notes are numbered (a naming-series pattern). The default
    # gives SINV/26-27/00001 — 16 characters, restarting each financial year.
    sales_invoice_series: str = DEFAULT_SALES_INVOICE_SERIES

    # --- derived (read-only; from the Company's GSTIN) ---
    gstin: str | None = None
    next_sales_invoice: str | None = None  # the number the next sales invoice will get, today
    gst_state: str | None = None  # the company's REGISTERED state, "27-Maharashtra"
    # (NOT the transaction place-of-supply, which is the recipient's state — a per-invoice field)

    @field_validator("registration_type")
    @classmethod
    def _valid_registration(cls, v: str) -> str:
        if v not in REGISTRATION_TYPES:
            raise ValueError(f"registration_type must be one of {REGISTRATION_TYPES}")
        return v

    @field_validator("filing_cadence")
    @classmethod
    def _valid_cadence(cls, v: str) -> str:
        if v not in FILING_CADENCES:
            raise ValueError(f"filing_cadence must be one of {FILING_CADENCES}")
        return v

    @field_validator("sales_invoice_series")
    @classmethod
    def _valid_series(cls, v: str) -> str:
        v = (v or "").strip()
        problem = gst_series_problem(v)
        if problem:
            raise ValueError(f"sales_invoice_series: {problem}")
        return v

    @field_validator("composition_category")
    @classmethod
    def _valid_composition_category(cls, v: str) -> str:
        if v not in COMPOSITION_CATEGORIES:
            raise ValueError(f"composition_category must be one of {tuple(COMPOSITION_CATEGORIES)}")
        return v


# ---------------------------------------------------------------------------
# GST Returns — GSTR-1 (outward supplies) + GSTR-3B (summary) — Phase 2.
#
# Read-only monthly returns computed from submitted Sales/Purchase Invoices.
# All money is base currency (INR). Amounts net credit notes (returns carry
# negative amounts), matching what the GST portal expects.
# ---------------------------------------------------------------------------


class Gstr1RateLine(BaseModel):
    """One tax-rate slice of a document. The portal wants one item per rate, so an invoice
    with an 18% line and a 5% line is reported as two items, never at a blended rate."""

    rate: Decimal
    taxable_value: Decimal
    cgst: Decimal
    sgst: Decimal
    igst: Decimal
    cess: Decimal


class Gstr1Invoice(BaseModel):
    """One outward document in the B2B / B2C-Large / credit-note sections."""

    invoice_id: uuid.UUID
    name: str
    posting_date: date
    counterparty_gstin: str | None = None  # recipient GSTIN (registered docs)
    invoice_value: Decimal  # grand total (INR)
    place_of_supply: str  # portal "NN-State" label
    reverse_charge: bool
    rate: Decimal  # the document's GST rate; its main (largest) rate when it has several
    taxable_value: Decimal  # taxable lines only (nil/exempt/non-GST lines go to Table 8)
    cgst: Decimal
    sgst: Decimal
    igst: Decimal
    cess: Decimal
    items: list[Gstr1RateLine] = []  # one per tax rate — what the portal JSON carries
    is_return: bool = False  # credit/debit note
    # SEZ / Deemed Export tagging (drives the portal inv_typ SEZWP/SEZWOP/DE on B2B rows).
    gst_category: str = "Regular"
    export_with_payment: bool = False


class Gstr1Export(BaseModel):
    """GSTR-1 Table 6A — an export invoice, sub-typed WPAY (IGST paid) / WOPAY (LUT/bond,
    zero-rated). Carries the customs shipping bill + port for the portal."""

    invoice_id: uuid.UUID
    name: str
    posting_date: date
    export_type: str  # WPAY | WOPAY
    shipping_bill_no: str | None = None
    shipping_bill_date: date | None = None
    port_code: str | None = None
    invoice_value: Decimal
    rate: Decimal
    taxable_value: Decimal
    igst: Decimal
    cess: Decimal
    items: list[Gstr1RateLine] = []  # one per tax rate


class Gstr1B2B(BaseModel):
    """B2B block: one registered recipient (GSTIN) with its invoices."""

    gstin: str
    party_name: str | None = None
    invoices: list[Gstr1Invoice]
    taxable_value: Decimal
    total_tax: Decimal


class Gstr1B2CS(BaseModel):
    """B2C-Small: consolidated (POS × rate) supplies to unregistered persons —
    intra-state, plus low-value inter-state (≤ the B2CL threshold)."""

    place_of_supply: str
    supply_type: str  # INTRA | INTER
    rate: Decimal
    taxable_value: Decimal
    cgst: Decimal
    sgst: Decimal
    igst: Decimal
    cess: Decimal


class Gstr1Hsn(BaseModel):
    """HSN-wise summary row (Table 12). Since the May 2025 tax period the table is split
    into a B2B tab (supplies to registered persons) and a B2C tab (everyone else)."""

    section: str = "B2B"  # B2B | B2C
    hsn_code: str | None = None
    description: str | None = None
    uqc: str | None = None  # unit quantity code (from line UOM)
    qty: Decimal
    rate: Decimal
    taxable_value: Decimal
    cgst: Decimal
    sgst: Decimal
    igst: Decimal
    cess: Decimal


class Gstr1DocSummary(BaseModel):
    """Document issued summary (nature of document = tax invoice / credit note)."""

    doc_num: int = 1  # portal document-type code: 1 = outward invoices, 5 = credit notes
    nature: str  # "Invoices for outward supply" | "Credit Note"
    from_no: str
    to_no: str
    total_count: int
    cancelled: int
    net_issued: int


class Gstr1Eco(BaseModel):
    """GSTR-1 Table 14(a) — supplies made THROUGH an e-commerce operator on which the
    operator collects TCS (u/s 52), aggregated per operator GSTIN. Additive/informational:
    these supplies also appear in B2B / B2C; the seller still charges their own GST."""

    ecommerce_gstin: str
    taxable_value: Decimal
    cgst: Decimal
    sgst: Decimal
    igst: Decimal
    cess: Decimal
    invoice_count: int


class Gstr1Advance(BaseModel):
    """GSTR-1 Table 11 — advances received (11A) or adjusted (11B) for a filing period,
    consolidated by place-of-supply × rate. The advance is treated as GST-inclusive; the
    net taxable value backing the tax is reported alongside the CGST/SGST/IGST."""

    place_of_supply: str
    supply_type: str  # INTRA | INTER
    rate: Decimal
    gross_advance: Decimal  # net taxable value backing the tax
    cgst: Decimal
    sgst: Decimal
    igst: Decimal
    cess: Decimal


class Gstr1Nil(BaseModel):
    """GSTR-1 Table 8 — nil-rated, exempt and non-GST outward supplies, by supply type."""

    supply_type: str  # INTRB2B | INTRAB2B | INTRB2C | INTRAB2C
    label: str
    nil_rated: Decimal
    exempt: Decimal
    non_gst: Decimal


class Gstr1Totals(BaseModel):
    taxable_value: Decimal
    cgst: Decimal
    sgst: Decimal
    igst: Decimal
    cess: Decimal
    invoice_count: int


class Gstr1Report(BaseModel):
    """GSTR-1 outward-supply return for a filing period."""

    gstin: str | None = None
    filing_period: str  # "MMYYYY"
    from_date: date
    to_date: date
    b2b: list[Gstr1B2B]
    b2cl: list[Gstr1Invoice]  # inter-state B2C above the B2CL threshold (invoice-wise)
    b2cs: list[Gstr1B2CS]
    cdnr: list[Gstr1Invoice]  # credit/debit notes to registered recipients
    cdnur: list[Gstr1Invoice]  # credit/debit notes to unregistered recipients
    exp: list[Gstr1Export] = []  # Table 6A: exports (EXPWP/EXPWOP)
    hsn: list[Gstr1Hsn]
    docs: list[Gstr1DocSummary]
    nil: list[Gstr1Nil] = []  # Table 8: nil-rated / exempt / non-GST supplies
    eco: list[Gstr1Eco] = []  # Table 14(a): supplies through e-commerce operators (u/s 52)
    advances: list[Gstr1Advance] = []  # Table 11A: advances received (tax on service advances)
    advances_adjusted: list[Gstr1Advance] = []  # Table 11B: advances adjusted to invoices
    totals: Gstr1Totals


class IffReport(BaseModel):
    """IFF (Invoice Furnishing Facility) — the QRMP monthly upload for the first two
    months of a quarter. A subset of GSTR-1: B2B, B2C-Large and credit/debit notes only
    (B2CS, HSN and the document summary are furnished with the quarterly GSTR-1)."""

    gstin: str | None = None
    filing_period: str  # month "MMYYYY"
    from_date: date
    to_date: date
    b2b: list[Gstr1B2B]
    b2cl: list[Gstr1Invoice]
    cdnr: list[Gstr1Invoice]
    cdnur: list[Gstr1Invoice]
    totals: Gstr1Totals  # over the furnished (B2B + B2CL + CDN) documents only


class Gstr3bTaxRow(BaseModel):
    """A section-3.1 outward row (or the net-payable line)."""

    label: str
    taxable_value: Decimal
    igst: Decimal
    cgst: Decimal
    sgst: Decimal
    cess: Decimal


class Gstr3bInterStateRow(BaseModel):
    """Section 3.2 — inter-state outward supply to an unregistered person, by POS."""

    place_of_supply: str
    taxable_value: Decimal
    igst: Decimal


class Gstr3bItcRow(BaseModel):
    """A section-4 (eligible ITC) row."""

    label: str
    igst: Decimal
    cgst: Decimal
    sgst: Decimal
    cess: Decimal


class Gstr3bPaymentRow(BaseModel):
    """Table 6.1 — one tax head: its liability and how it is paid. Credit is set off under
    s.49(5) / rule 88A; reverse-charge tax can't be paid from credit, only in cash."""

    head: str  # "IGST" | "CGST" | "SGST" | "Cess"
    liability: Decimal  # other than reverse charge
    rcm_liability: Decimal
    paid_igst_itc: Decimal
    paid_cgst_itc: Decimal
    paid_sgst_itc: Decimal
    paid_cess_itc: Decimal
    paid_cash: Decimal  # liability left after credit + all reverse-charge tax


class Gstr3bReport(BaseModel):
    """GSTR-3B summary return for a filing period."""

    gstin: str | None = None
    filing_period: str  # "MMYYYY"
    from_date: date
    to_date: date
    outward: list[Gstr3bTaxRow]  # section 3.1 (a..e)
    inter_state_unreg: list[Gstr3bInterStateRow]  # section 3.2
    itc: list[Gstr3bItcRow]  # section 4 (eligible ITC)
    net_tax_payable: Gstr3bTaxRow  # 3.1 output tax − eligible ITC (informational)
    payment: list[Gstr3bPaymentRow] = []  # Table 6.1 — how each head is paid (set-off)
    itc_carried_forward: Gstr3bItcRow | None = None  # credit left after the set-off
    cash_payable: Decimal = Decimal("0")  # total to pay by challan (PMT-06)


# ---------------------------------------------------------------------------
# Composition scheme — CMP-08 (quarterly statement-cum-challan) + GSTR-4
# (annual return) — Phase 6.3.
#
# A composition dealer issues a Bill of Supply (NO output GST — suppressed at the
# tax engine) and instead pays a flat composite tax on turnover. CMP-08 declares the
# quarterly self-assessed tax; GSTR-4 is the annual summary. Both reuse the outward
# turnover (submitted sales, net of returns) and the inward reverse-charge liability
# (from purchases) already computed for the regular returns.
# ---------------------------------------------------------------------------


class CompositionTaxRow(BaseModel):
    """A labelled composition tax line (turnover + the CGST/SGST/IGST/Cess on it)."""

    label: str
    taxable_value: Decimal
    igst: Decimal
    cgst: Decimal
    sgst: Decimal
    cess: Decimal


class Cmp08Report(BaseModel):
    """CMP-08 — quarterly statement-cum-challan of self-assessed composition tax."""

    gstin: str | None = None
    filing_period: str  # quarter label, e.g. "Q1-2026"
    from_date: date
    to_date: date
    composition_category: str
    composition_rate: Decimal  # composite % on turnover
    rows: list[CompositionTaxRow]  # 3(1) outward, 3(2) inward RCM, 3(3) tax payable
    total_tax: Decimal


class Gstr4Report(BaseModel):
    """GSTR-4 — the composition dealer's annual return."""

    gstin: str | None = None
    filing_period: str  # financial-year label, e.g. "2026-27"
    from_date: date
    to_date: date
    composition_category: str
    composition_rate: Decimal
    rows: list[CompositionTaxRow]  # outward (Table 6), inward RCM (4B), total
    quarters: list[CompositionTaxRow]  # per-quarter composition tax (as filed via CMP-08)
    total_tax: Decimal


# ---------------------------------------------------------------------------
# GSTR-2B reconciliation — Phase 6.1.
#
# Match the purchase register (booked Purchase Invoices) against the portal's
# GSTR-2B (what suppliers actually filed) to protect Input Tax Credit: you can
# only claim ITC that appears in your 2B. Buckets each supplier invoice as
# Matched / Mismatch / Only in Books / Only in 2B.
# ---------------------------------------------------------------------------

RECON_STATUSES = ("Matched", "Mismatch", "Only in Books", "Only in 2B")


class Gstr2bReconRow(BaseModel):
    """One supplier document, compared between the books and the portal 2B."""

    supplier_gstin: str | None = None
    supplier_name: str | None = None
    invoice_no: str | None = None
    invoice_date: date | None = None
    # books side (our Purchase Invoice)
    books_ref: str | None = None  # our PI document number
    books_taxable: Decimal | None = None
    books_tax: Decimal | None = None  # Input GST (ITC) we booked
    # portal 2B side
    portal_taxable: Decimal | None = None
    portal_tax: Decimal | None = None
    # comparison (portal − books; only when both sides present)
    taxable_diff: Decimal | None = None
    tax_diff: Decimal | None = None
    status: str  # one of RECON_STATUSES


class Gstr2bReconSummary(BaseModel):
    books_count: int
    portal_count: int
    matched: int
    mismatch: int
    only_in_books: int
    only_in_2b: int
    books_itc: Decimal  # total Input GST per books (in the window)
    portal_itc: Decimal  # total tax per 2B
    matched_itc: Decimal  # ITC that reconciles → safe to claim
    at_risk_itc: Decimal  # booked but NOT in 2B → claim only once it appears


class Gstr2bReconRequest(BaseModel):
    """Reconcile the purchase register in a window against an uploaded portal GSTR-2B JSON."""

    from_date: date
    to_date: date
    gstr2b: dict  # the GSTR-2B JSON as downloaded from the portal / GSP


class Gstr2bReconReport(BaseModel):
    from_date: date
    to_date: date
    summary: Gstr2bReconSummary
    rows: list[Gstr2bReconRow]


# ---------------------------------------------------------------------------
# TDS returns — Form 26Q (quarterly TDS on non-salary payments) + Form 16A
# (the TDS certificate for a deductee) — Phase 6.2.
#
# Read from submitted Purchase Invoices that carry a TDS withholding category.
# The deductee PAN is derived from the supplier GSTIN (chars 3-12); TAN is not
# captured yet (the filer completes it).
# ---------------------------------------------------------------------------


class Tds26qDoc(BaseModel):
    """One deducted document (Purchase Invoice) behind a 26Q line."""

    voucher: str
    date: date
    base_amount: Decimal  # amount paid/credited on which TDS was computed
    tds: Decimal
    rate: Decimal


class Tds26qRow(BaseModel):
    """A deductee × section line — the 26Q unit."""

    supplier_id: uuid.UUID | None = None
    deductee_name: str | None = None
    pan: str | None = pii_field(default=None)
    gstin: str | None = None
    section: str | None = None  # nature-of-payment code, e.g. "194C"
    category: str | None = None  # the withholding category name
    rate: Decimal
    total_base: Decimal
    total_tds: Decimal
    doc_count: int
    documents: list[Tds26qDoc]


class Tds26qSummary(BaseModel):
    deductee_count: int
    document_count: int
    total_base: Decimal
    total_tds: Decimal


class Tds26qReport(BaseModel):
    deductor_name: str | None = None
    deductor_gstin: str | None = None
    deductor_tan: str | None = None  # not captured yet
    from_date: date
    to_date: date
    rows: list[Tds26qRow]
    summary: Tds26qSummary


class Form16A(BaseModel):
    """The TDS certificate issued to one deductee (supplier) for the period."""

    deductor_name: str | None = None
    deductor_gstin: str | None = None
    deductor_tan: str | None = None
    deductee_name: str | None = None
    deductee_pan: str | None = pii_field(default=None)
    deductee_gstin: str | None = None
    from_date: date
    to_date: date
    sections: list[Tds26qRow]  # section-wise TDS for this deductee
    total_base: Decimal
    total_tds: Decimal


# --------------------------------------------------------------------------------------
# Pre-filing checks — problems the GST portal would reject, or that make a return wrong,
# found in the period's documents before the user files.
# --------------------------------------------------------------------------------------


class GstCheckDoc(BaseModel):
    """A document (or master) a check points at, so the user can open and fix it."""

    doc_type: str  # Sales Invoice | Purchase Invoice | Customer | Supplier | Item | Company
    id: uuid.UUID | None = None
    name: str
    detail: str | None = None


class GstCheck(BaseModel):
    code: str
    severity: str  # error (the portal rejects it / the return is wrong) | warning (review it)
    title: str
    why: str  # what goes wrong if it is left as it is
    fix: str  # what to do
    count: int  # how many documents are affected (documents may be capped)
    documents: list[GstCheckDoc] = []


class GstCheckReport(BaseModel):
    from_date: date
    to_date: date
    ready: bool  # no errors (warnings may remain)
    error_count: int
    warning_count: int
    checks: list[GstCheck]  # failing checks, errors first
    passed: list[str]  # titles of the checks that found nothing
