"""Accounts schemas — Payment Entry + reconciliation + bank reconciliation."""

import uuid
from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, Field

from app.core.sensitivity import standard_field

from app.schemas.common import DocumentMeta, ORMModel

class PaymentReferenceIn(BaseModel):
    reference_doctype: str = Field(pattern="^(Sales Invoice|Purchase Invoice)$")
    reference_id: uuid.UUID
    allocated_amount: Decimal = Field(gt=0)


DEDUCTION_KINDS = (
    "TDS", "GST TDS", "GST TCS", "Discount", "Interest", "Bank Charges",
    "Write Off", "Round Off", "Retention", "Other",
)
_KIND_PATTERN = "^(" + "|".join(DEDUCTION_KINDS) + ")$"


class PaymentDeductionIn(BaseModel):
    """A deduction between the party's side and the bank (Dr +, Cr −).

    ``kind`` says what it is, and ``reference_*`` which invoice it belongs to, so the
    invoice closes and the loop it opens (TDS → 26AS, GST-TDS → cash ledger) is followed.
    ``gst_amount`` is the GST inside ``amount`` (bank charges with GST), posted to
    ``gst_account_id``."""

    account_id: uuid.UUID
    cost_center_id: uuid.UUID | None = None
    amount: Decimal
    description: str | None = None
    kind: str | None = Field(default=None, pattern=_KIND_PATTERN)
    reference_doctype: str | None = Field(default=None, pattern="^(Sales Invoice|Purchase Invoice)$")
    reference_id: uuid.UUID | None = None
    section_code: str | None = Field(default=None, max_length=20)
    rate: Decimal | None = None
    base_amount: Decimal | None = None
    gst_amount: Decimal = Decimal("0")
    gst_account_id: uuid.UUID | None = None
    created_doctype: str | None = None
    created_id: uuid.UUID | None = None


class PaymentEntryCreate(BaseModel):
    posting_date: date
    payment_type: str = Field(pattern="^(Receive|Pay|Internal Transfer)$")
    party_type: str | None = None
    party_id: uuid.UUID | None = None
    paid_from_id: uuid.UUID | None = None  # defaults to party account for Receive
    paid_to_id: uuid.UUID | None = None  # defaults to party account for Pay
    paid_amount: Decimal = Field(gt=0)
    received_amount: Decimal | None = None
    source_exchange_rate: Decimal = Field(gt=0, default=Decimal("1"))
    target_exchange_rate: Decimal = Field(gt=0, default=Decimal("1"))
    mode_of_payment_id: uuid.UUID | None = None
    reference_no: str | None = None
    reference_date: date | None = None
    remarks: str | None = None
    # GST on advances (Receive): a bare advance has no HSN, so the supply type + rate are
    # explicit. Only a "Services" advance at a positive rate books GST (Regular dealers).
    advance_supply_type: str | None = None  # Goods | Services
    advance_gst_rate: Decimal | None = None
    references: list[PaymentReferenceIn] = Field(default_factory=list)
    deductions: list[PaymentDeductionIn] = Field(default_factory=list)


class PaymentReferenceResponse(DocumentMeta):
    idx: int
    reference_doctype: str
    reference_id: uuid.UUID
    reference_name: str | None
    total_amount: Decimal
    outstanding_amount: Decimal  # the invoice's outstanding before this payment (a snapshot)
    allocated_amount: Decimal
    current_outstanding: Decimal | None = None  # the invoice's outstanding now


class PaymentDeductionResponse(ORMModel):
    id: uuid.UUID
    idx: int
    account_id: uuid.UUID
    cost_center_id: uuid.UUID | None = None
    amount: Decimal
    description: str | None = None
    kind: str | None = None
    reference_doctype: str | None = None
    reference_id: uuid.UUID | None = None
    section_code: str | None = None
    rate: Decimal | None = None
    base_amount: Decimal | None = None
    gst_amount: Decimal = Decimal("0")
    gst_account_id: uuid.UUID | None = None
    created_doctype: str | None = None
    created_id: uuid.UUID | None = None
    closed_on: date | None = None
    closure_ref: str | None = None


class PaymentEntryResponse(DocumentMeta):
    name: str
    posting_date: date
    payment_type: str
    party_type: str | None
    party_id: uuid.UUID | None
    paid_from_id: uuid.UUID
    paid_to_id: uuid.UUID
    paid_amount: Decimal
    received_amount: Decimal
    total_allocated_amount: Decimal
    unallocated_amount: Decimal
    advance_gst_amount: Decimal = Decimal("0")
    advance_gst_outstanding: Decimal = Decimal("0")
    advance_supply_type: str | None = None
    advance_gst_rate: Decimal | None = None
    reference_no: str | None
    reference_date: date | None
    clearance_date: date | None
    status: str
    remarks: str | None
    company_id: uuid.UUID
    mode_of_payment_id: uuid.UUID | None = None
    references: list[PaymentReferenceResponse]
    deductions: list[PaymentDeductionResponse] = Field(default_factory=list)


class PaymentEntryListItem(ORMModel):
    id: uuid.UUID
    name: str
    posting_date: date
    payment_type: str
    party_type: str | None = None
    party_id: uuid.UUID | None = None
    paid_amount: Decimal
    unallocated_amount: Decimal | None = None
    reference_no: str | None = None
    status: str
    docstatus: int


# --- Period Closing -------------------------------------------------------------------------


class UnreconciledInvoiceRow(BaseModel):
    invoice_type: str  # Sales Invoice | Purchase Invoice
    invoice_id: uuid.UUID
    name: str
    posting_date: date
    grand_total: Decimal
    outstanding_amount: Decimal


class UnreconciledPaymentRow(BaseModel):
    payment_entry_id: uuid.UUID
    name: str
    posting_date: date
    paid_amount: Decimal
    unallocated_amount: Decimal


class UnreconciledResponse(BaseModel):
    invoices: list[UnreconciledInvoiceRow]
    payments: list[UnreconciledPaymentRow]


class ReconcileAllocationIn(BaseModel):
    payment_entry_id: uuid.UUID
    invoice_type: str = Field(pattern="^(Sales Invoice|Purchase Invoice)$")
    invoice_id: uuid.UUID
    allocated_amount: Decimal = Field(gt=0)


class PaymentReconciliationIn(BaseModel):
    party_type: str = Field(pattern="^(Customer|Supplier)$")
    party_id: uuid.UUID
    allocations: list[ReconcileAllocationIn] = Field(min_length=1)


class ReconciledInvoiceRow(BaseModel):
    invoice_id: uuid.UUID
    name: str
    outstanding_amount: Decimal
    status: str


class PaymentReconciliationResponse(BaseModel):
    allocations_applied: int
    invoices: list[ReconciledInvoiceRow]


# --- Bank Reconciliation Statement ---------------------------------------------------------------


class BankReconUnclearedRow(BaseModel):
    voucher_type: str  # Payment Entry | Journal Entry
    voucher_id: uuid.UUID
    voucher_no: str
    posting_date: date
    reference_no: str | None
    # signed against the bank account: positive = debit (inflow) not yet cleared. For a
    # voucher partly matched to statement lines, only the part still open.
    amount: Decimal
    voucher_amount: Decimal | None = None  # the voucher's whole amount on this account
    party_name: str | None = None
    remarks: str | None = None


class BankReconciliationReport(BaseModel):
    gl_account_id: uuid.UUID
    as_of: date
    balance_per_books: Decimal
    uncleared_amount: Decimal
    balance_per_bank: Decimal = standard_field()  # a computed amount, not raw bank details
    uncleared_entries: list[BankReconUnclearedRow]


# --- Bank Transaction (statement import + match tool) --------------------------------------------


class BankTransactionImportRow(BaseModel):
    date: date
    description: str | None = None
    reference_number: str | None = None
    deposit: Decimal = Field(default=Decimal("0"), ge=0)
    withdrawal: Decimal = Field(default=Decimal("0"), ge=0)
    balance: Decimal | None = None  # running balance printed on the statement


class BankTransactionImportIn(BaseModel):
    bank_account_id: uuid.UUID
    transactions: list[BankTransactionImportRow] = Field(min_length=1)
    # Lines already imported (same date, amounts, reference and description) are skipped
    # unless this is set.
    allow_duplicates: bool = False


class BankTransactionMatchOut(ORMModel):
    id: uuid.UUID
    voucher_type: str  # Payment Entry | Journal Entry | Bank Transaction (a paired line)
    voucher_id: uuid.UUID
    voucher_no: str | None
    amount: Decimal
    created_voucher: bool


class BankTransactionResponse(ORMModel):
    id: uuid.UUID
    name: str
    bank_account_id: uuid.UUID
    statement_import_id: uuid.UUID | None = None
    date: date
    description: str | None
    reference_number: str | None
    deposit: Decimal
    withdrawal: Decimal
    balance: Decimal | None = None
    allocated_amount: Decimal = Decimal("0")
    unallocated_amount: Decimal = Decimal("0")
    status: str  # Unreconciled | Partially Reconciled | Reconciled
    matched_voucher_type: str | None
    matched_voucher_id: uuid.UUID | None
    matched_voucher_no: str | None
    created_voucher: bool
    matches: list[BankTransactionMatchOut] = Field(default_factory=list)


class VoucherAllocationIn(BaseModel):
    voucher_type: str = Field(pattern="^(Payment Entry|Journal Entry)$")
    voucher_id: uuid.UUID
    # How much of the voucher this line takes (a positive amount). Left out: all of what is
    # still open on the voucher.
    amount: Decimal | None = Field(default=None, gt=0)


class BankTransactionMatchIn(BaseModel):
    """Match a line to one or more vouchers. The old body (one voucher_type + voucher_id)
    still works. With ``difference_account_id``, what the vouchers leave of the line is
    posted to that account as a journal entry (bank charges deducted from a receipt)."""

    voucher_type: str | None = Field(default=None, pattern="^(Payment Entry|Journal Entry)$")
    voucher_id: uuid.UUID | None = None
    vouchers: list[VoucherAllocationIn] = Field(default_factory=list)
    difference_account_id: uuid.UUID | None = None
    difference_remarks: str | None = None
    cost_center_id: uuid.UUID | None = None


class BankTransactionCreateVoucherIn(BaseModel):
    """Create a Journal Entry for an unmatched line (e.g. bank charges, interest).

    What is still unmatched of the line is posted against ``account_id`` (the contra
    account: an expense for a withdrawal, an income/other for a deposit). The JE is
    submitted, cleared on the line's date, and matched to the line.
    """

    account_id: uuid.UUID
    cost_center_id: uuid.UUID | None = None
    remarks: str | None = None


class InvoiceMatchSuggestion(BaseModel):
    """An open invoice a bank line could settle (deposit ⇒ Sales, withdrawal ⇒ Purchase)."""

    invoice_type: str  # Sales Invoice | Purchase Invoice
    invoice_id: uuid.UUID
    name: str
    party_id: uuid.UUID | None = None
    party_name: str | None
    posting_date: date
    due_date: date | None = None
    grand_total: Decimal
    outstanding_amount: Decimal
    party_in_line: bool = False  # the line's description/reference names this party or invoice
    amount_matches: bool = False  # the line's amount equals the outstanding, to the cent
    expected_net: Decimal | None = None  # outstanding less what the party withholds (TDS, GST-TDS)
    net_matches: bool = False  # the line equals that net (within the rupee rounding of TDS)
    expected_deductions: str | None = None  # e.g. "TDS 1,000.00", "discount 236.00", "interest 174.58"
    difference_kinds: list[str] = []  # e.g. ["TDS", "discount"]: what the worksheet will book


class BankTransactionPayInvoiceIn(BaseModel):
    """Settle an open invoice from a bank line by auto-creating a Payment Entry."""

    invoice_type: str = Field(pattern="^(Sales Invoice|Purchase Invoice)$")
    invoice_id: uuid.UUID
    mode_of_payment_id: uuid.UUID | None = None
    # Settle even though the line doesn't name the invoice's party or the amounts differ.
    confirm_mismatch: bool = False


class InvoiceAllocationIn(BaseModel):
    invoice_type: str = Field(pattern="^(Sales Invoice|Purchase Invoice)$")
    invoice_id: uuid.UUID
    amount: Decimal = Field(gt=0)


class SettlementAdjustmentIn(BaseModel):
    """Why the bank amount differs from what it settles (docs/BANK_RECONCILIATION_SETTLEMENT_PLAN.md §2.3).

    ``amount`` > 0: the bank shows less than what is settled (TDS, discount, charges taken
    off); < 0: the bank shows more (interest, charges added). ``invoice_id`` ties it to one
    of the allocated invoices. ``gst_mode`` for a Discount or Interest: "Credit Note" /
    "Invoice" makes the GST document (a credit note against the invoice, an interest
    invoice), "None" books it without GST. ``gst_rate`` > 0 on Bank Charges splits the GST
    out as input credit."""

    kind: str = Field(pattern=_KIND_PATTERN)
    amount: Decimal
    invoice_id: uuid.UUID | None = None
    account_id: uuid.UUID | None = None  # defaults to the kind's settlement ledger
    section_code: str | None = Field(default=None, max_length=20)
    rate: Decimal | None = None
    base_amount: Decimal | None = None
    gst_mode: str | None = Field(default=None, pattern="^(Credit Note|Invoice|None)$")
    gst_rate: Decimal | None = None
    description: str | None = Field(default=None, max_length=300)


class BankTransactionRecordPaymentIn(BaseModel):
    """Record a receipt (deposit) or payment (withdrawal) from a line: settle any number
    of the party's invoices; what is left of the line stays on account as an advance.

    With ``adjustments`` an invoice's allocation is its share of the bank amount plus the
    adjustments that belong to it (TDS, discount, ...), so it closes."""

    party_type: str = Field(pattern="^(Customer|Supplier)$")
    party_id: uuid.UUID
    allocations: list[InvoiceAllocationIn] = Field(default_factory=list)
    adjustments: list[SettlementAdjustmentIn] = Field(default_factory=list)
    mode_of_payment_id: uuid.UUID | None = None
    remarks: str | None = None
    confirm_mismatch: bool = False


class SettlementProposalIn(BaseModel):
    """Which party (and optionally which invoices) a line settles; the server proposes the
    invoices and explains the difference."""

    party_type: str | None = Field(default=None, pattern="^(Customer|Supplier)$")
    party_id: uuid.UUID | None = None
    invoice_ids: list[uuid.UUID] | None = None


class InvoiceSplit(BaseModel):
    """One invoice taken apart: what the bank should show, and what closes elsewhere."""

    invoice_type: str
    invoice_id: uuid.UUID
    name: str
    party_id: uuid.UUID
    party_name: str | None
    posting_date: date
    due_date: date | None
    grand_total: Decimal
    outstanding_amount: Decimal  # open now
    taxable_open: Decimal  # the taxable value in what is open (pro rata)
    gst_open: Decimal  # the GST in what is open
    tcs_open: Decimal = Decimal("0")  # income-tax TCS on a sales invoice
    tds_booked: Decimal = Decimal("0")  # purchase: TDS already deducted on the bill
    expected_tds: Decimal = Decimal("0")  # sales: TDS the customer will deduct
    expected_gst_tds: Decimal = Decimal("0")
    expected_gst_tcs: Decimal = Decimal("0")
    expected_ecom_tds: Decimal = Decimal("0")  # 194-O
    expected_net: Decimal  # what the bank should show for it
    tds_section: str | None = None
    tds_rate: Decimal | None = None
    discount_until: date | None = None
    discount_amount: Decimal = Decimal("0")  # early-payment discount if paid in time
    discount_gst_mode: str | None = None  # Credit Note | Financial (from the payment terms)
    # The discount/interest terms are the party's defaults, not written on the invoice (an
    # invoice made before invoices took the party's terms): the party may not know of them.
    terms_from_party: bool = False
    days_late: int = 0
    interest_due: Decimal = Decimal("0")  # late-payment interest to date
    selected: bool = False
    allocate: Decimal = Decimal("0")  # proposed: bank share + its adjustments


class SettlementAdjustmentOut(BaseModel):
    kind: str
    amount: Decimal  # > 0 bank shows less, < 0 bank shows more
    invoice_id: uuid.UUID | None = None
    invoice_name: str | None = None
    account_id: uuid.UUID | None = None
    account_name: str | None = None
    section_code: str | None = None
    rate: Decimal | None = None
    base_amount: Decimal | None = None
    gst_mode: str | None = None
    gst_rate: Decimal | None = None
    description: str
    guessed: bool = False  # worked out from a common rate, not the party's settings


class SettlementProposal(BaseModel):
    line_amount: Decimal  # absolute, what is open of the line
    party_type: str
    party_id: uuid.UUID | None
    party_name: str | None
    invoices: list[InvoiceSplit]
    adjustments: list[SettlementAdjustmentOut]
    settles: Decimal  # sum of allocations
    on_account: Decimal  # line + adjustments - settles (left as an advance)
    unexplained: Decimal  # > 0 short, < 0 excess, after the adjustments
    explained: bool  # the line, the invoices and the adjustments agree
    notes: list[str] = Field(default_factory=list)


class TaxDueHead(BaseModel):
    account_id: uuid.UUID
    label: str
    amount: Decimal


class TaxDues(BaseModel):
    kind: str
    period_from: date
    period_to: date
    due_date: date | None
    heads: list[TaxDueHead]
    total: Decimal
    already_paid: Decimal
    notes: list[str] = Field(default_factory=list)


class BankTransactionTaxPaymentIn(BaseModel):
    """A TDS/TCS (challan 281) or GST (PMT-06) deposit from a withdrawal line."""

    kind: str = Field(pattern="^(TDS|TCS|GST)$")
    period_from: date
    period_to: date
    heads: list[TaxDueHead] = Field(min_length=1)
    section_code: str | None = Field(default=None, max_length=20)
    challan_no: str | None = Field(default=None, max_length=40)
    bsr_code: str | None = Field(default=None, max_length=20)
    cin: str | None = Field(default=None, max_length=40)
    remarks: str | None = Field(default=None, max_length=300)


class BankTransactionChargesIn(BaseModel):
    """A bank-only line split between an account and the GST inside it (₹59 = ₹50 + ₹9),
    or for interest credited, grossed up by the TDS the bank deducted."""

    account_id: uuid.UUID
    gst_rate: Decimal = Decimal("0")
    tds_amount: Decimal = Decimal("0")  # interest credited: TDS the bank kept back (194A)
    cost_center_id: uuid.UUID | None = None
    remarks: str | None = None


class OpenItem(BaseModel):
    loop: str  # which loop: "TDS receivable", "TDS payable", ...
    reference: str  # the voucher / invoice / period
    reference_type: str | None = None
    reference_id: uuid.UUID | None = None
    deduction_id: uuid.UUID | None = None
    party_name: str | None = None
    detail: str | None = None
    posting_date: date | None = None
    due_date: date | None = None
    amount: Decimal
    age_days: int = 0
    overdue: bool = False
    action: str  # what closes it


class OpenItemsGroup(BaseModel):
    loop: str
    explanation: str
    count: int
    total: Decimal
    items: list[OpenItem]


class OpenItemsReport(BaseModel):
    as_of: date
    groups: list[OpenItemsGroup]


class CloseDeductionIn(BaseModel):
    closed_on: date
    closure_ref: str | None = Field(default=None, max_length=140)


class BankTransactionTransferIn(BaseModel):
    """The line is money moved between two of the company's own bank/cash accounts."""

    account_id: uuid.UUID  # the other Bank/Cash ledger account
    remarks: str | None = None


class BankTransactionPairIn(BaseModel):
    """Two opposite lines of the same amount that cancel out (a reversed debit)."""

    other_transaction_id: uuid.UUID


class BankTransactionReturnedChequeIn(BaseModel):
    """This (withdrawal) line returns a cheque deposited on ``deposit_transaction_id``."""

    deposit_transaction_id: uuid.UUID


class MatchOption(BaseModel):
    """An open voucher a line could be matched to, with what makes it likely."""

    voucher_type: str
    voucher_id: uuid.UUID
    voucher_no: str
    posting_date: date
    reference_no: str | None
    party_name: str | None = None
    remarks: str | None = None
    open_amount: Decimal  # signed, what is still unmatched of it on this bank account
    voucher_amount: Decimal  # signed, the voucher's whole amount on this account
    exact: bool = False  # open amount equals what is still unmatched of the line
    reference_match: bool = False  # its reference appears on the line
    days_apart: int = 0


class MatchOptions(BaseModel):
    line_open_amount: Decimal  # signed, what is still unmatched of the line
    options: list[MatchOption]
    # Sets of vouchers (2-4, same direction) whose open amounts add up to the line exactly.
    combinations: list[list[uuid.UUID]] = Field(default_factory=list)
    # Opposite lines this one could be paired with (same amount, other direction).
    opposite_lines: list[BankTransactionResponse] = Field(default_factory=list)


class AutoMatchIn(BaseModel):
    bank_account_id: uuid.UUID


class AutoMatchResult(BaseModel):
    matched: int
    lines: list[BankTransactionResponse]


class BankReconciliationSummary(BaseModel):
    """The reconciliation screen's cards. Every amount is on one date, ``as_of``: the
    latest statement's closing date, or today when no statement gives a closing balance.
    They add up:

        cleared_balance + unreconciled_amount + unexplained_difference = statement_closing_balance
        difference = statement_closing_balance - cleared_balance
                   = unreconciled_amount + unexplained_difference

    so the difference falls to zero as lines are matched, and whatever is left once every
    line is matched (unexplained_difference) is a line missing from the statement or a
    figure typed wrong."""

    bank_account_id: uuid.UUID
    gl_account_id: uuid.UUID | None
    as_of: date | None = None
    # Lines on the screen, any date (the progress count):
    total: int
    reconciled: int
    partially_reconciled: int = 0
    unreconciled: int
    # Statement lines dated on or before as_of, what no voucher accounts for yet:
    unmatched_lines: int = 0
    unmatched_deposits: Decimal = Decimal("0")
    unmatched_withdrawals: Decimal = Decimal("0")
    unreconciled_amount: Decimal  # unmatched_deposits - unmatched_withdrawals
    balance_per_books: Decimal  # the bank's ledger on as_of
    balance_per_books_today: Decimal | None = None  # differs when vouchers are dated after as_of
    # Vouchers in the books on or before as_of the bank has not shown yet:
    uncleared_vouchers: int = 0
    uncleared_amount: Decimal = Decimal("0")  # signed: receipts not credited - payments not presented
    cleared_balance: Decimal = standard_field()  # balance_per_books - uncleared_amount
    balance_per_bank: Decimal = standard_field()  # the old name of cleared_balance
    # From the latest imported statement that states a closing balance:
    statement_date: date | None = None
    statement_closing_balance: Decimal | None = None
    expected_closing_balance: Decimal | None = None  # cleared_balance + unreconciled_amount
    difference: Decimal | None = None  # statement - cleared balance; zero once every line is matched
    unexplained_difference: Decimal | None = None  # statement - expected: the BRS difference


class ReconStatementLine(BaseModel):
    """A line or voucher in the reconciliation statement."""

    kind: str  # Payment Entry | Journal Entry | Bank Transaction
    id: uuid.UUID
    number: str
    date: date
    reference: str | None = None
    description: str | None = None
    amount: Decimal  # positive


class BankReconciliationStatement(BaseModel):
    bank_account_id: uuid.UUID
    account_name: str
    gl_account_id: uuid.UUID
    as_of: date
    balance_per_books: Decimal
    # in the books, not yet shown by the bank
    payments_not_presented: list[ReconStatementLine]  # cheques issued, not yet debited
    receipts_not_credited: list[ReconStatementLine]  # deposited, not yet credited
    # shown by the bank, not yet in the books
    credits_not_in_books: list[ReconStatementLine]
    debits_not_in_books: list[ReconStatementLine]
    total_payments_not_presented: Decimal
    total_receipts_not_credited: Decimal
    total_credits_not_in_books: Decimal
    total_debits_not_in_books: Decimal
    expected_closing_balance: Decimal  # books + not presented - not credited + credits - debits
    statement_date: date | None = None
    statement_closing_balance: Decimal | None = None
    difference: Decimal | None = None  # statement - expected


# --- Bank statement import -----------------------------------------------------------------------


class StatementPreviewRow(BaseModel):
    row_no: int
    date: date | None
    description: str | None
    reference_number: str | None
    deposit: Decimal
    withdrawal: Decimal
    balance: Decimal | None = None
    error: str | None = None
    duplicate: bool = False  # already imported: will be skipped
    possible_duplicate: bool = False  # same date and amount already imported, different text


class BalanceBreakOut(BaseModel):
    row_no: int
    expected: Decimal
    found: Decimal


class StatementPreview(BaseModel):
    file_name: str
    file_hash: str
    source_format: str
    detected_layout: str | None
    headers: list[str]
    mapping: dict[str, str | None]
    rows: list[StatementPreviewRow]
    period_from: date | None
    period_to: date | None
    opening_balance: Decimal | None
    closing_balance: Decimal | None
    balance_breaks: list[BalanceBreakOut]
    skipped_rows: int
    reversed_order: bool
    new_lines: int
    duplicate_lines: int
    error_lines: int
    # the same file was imported before
    previous_import_name: str | None = None
    previous_import_on: date | None = None
    # PDF statements only: pages read; and anything to double-check
    pdf_pages: int | None = None
    warnings: list[str] = Field(default_factory=list)


class StatementImportIn(BaseModel):
    bank_account_id: uuid.UUID
    file_name: str | None = None
    file_hash: str | None = None
    source_format: str = Field(default="Manual", pattern="^(CSV|Excel|MT940|PDF|Manual)$")
    detected_layout: str | None = None
    opening_balance: Decimal | None = None
    closing_balance: Decimal | None = None
    rows: list[BankTransactionImportRow] = Field(min_length=1)
    skip_duplicates: bool = True


class StatementBalanceIn(BaseModel):
    """A closing balance read off a statement, without importing lines."""

    bank_account_id: uuid.UUID
    as_of: date
    closing_balance: Decimal


class StatementImportOut(ORMModel):
    id: uuid.UUID
    bank_account_id: uuid.UUID
    file_name: str | None
    source_format: str
    detected_layout: str | None
    period_from: date | None
    period_to: date | None
    opening_balance: Decimal | None
    closing_balance: Decimal | None
    lines_imported: int
    lines_skipped: int
    creation: datetime
    owner: uuid.UUID | None = None
    matched_lines: int = 0  # lines of this import matched so far (it can be deleted only at 0)


class StatementImportResult(BaseModel):
    statement: StatementImportOut | None
    imported: int
    skipped: int
    lines: list[BankTransactionResponse]
