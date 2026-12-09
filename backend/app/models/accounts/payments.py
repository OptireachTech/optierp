"""Module 02 (Accounts) — Payment Entry + references/deductions."""

import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import (
    Boolean, Date, ForeignKey, Index, Integer, Numeric, String, UniqueConstraint, text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, CompanyScopedMixin, DocumentMixin

from app.models.accounts.common import (
    VoucherMixin,
    party_type_enum,
)

class PaymentEntry(Base, DocumentMixin, CompanyScopedMixin, VoucherMixin):
    """Source: erpnext/accounts/doctype/payment_entry."""

    __tablename__ = "payment_entries"
    __table_args__ = (
        UniqueConstraint("company_id", "name", name="uq_payment_entry_name"),
        Index("ix_payment_entries_company_docstatus", "company_id", "docstatus"),
    )

    payment_type: Mapped[str] = mapped_column(String(20), nullable=False)  # Receive | Pay | Internal Transfer
    party_type: Mapped[str | None] = mapped_column(party_type_enum)
    party_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    paid_from_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("accounts.id"), nullable=False)
    paid_to_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("accounts.id"), nullable=False)
    paid_from_account_currency: Mapped[str | None] = mapped_column(String(3))
    paid_to_account_currency: Mapped[str | None] = mapped_column(String(3))
    paid_amount: Mapped[Decimal] = mapped_column(Numeric(21, 6), nullable=False, default=0, server_default=text("0"))
    received_amount: Mapped[Decimal] = mapped_column(
        Numeric(21, 6), nullable=False, default=0, server_default=text("0")
    )
    source_exchange_rate: Mapped[Decimal] = mapped_column(
        Numeric(21, 9), nullable=False, default=1, server_default=text("1")
    )
    target_exchange_rate: Mapped[Decimal] = mapped_column(
        Numeric(21, 9), nullable=False, default=1, server_default=text("1")
    )
    total_allocated_amount: Mapped[Decimal] = mapped_column(
        Numeric(21, 6), nullable=False, default=0, server_default=text("0")
    )
    unallocated_amount: Mapped[Decimal] = mapped_column(
        Numeric(21, 6), nullable=False, default=0, server_default=text("0")
    )
    mode_of_payment_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("modes_of_payment.id")
    )
    reference_no: Mapped[str | None] = mapped_column(String(140))  # cheque / txn ref
    reference_date: Mapped[date | None] = mapped_column(Date)
    clearance_date: Mapped[date | None] = mapped_column(Date)  # bank reconciliation
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="Draft", server_default=text("'Draft'"))
    # GST on advances received (services only, Regular dealers). Booked inclusive at
    # receipt (Dr 'GST on Advances' control / Cr Output GST) and reversed proportionally as
    # the advance is adjusted to invoices — so the control account nets to zero.
    advance_supply_type: Mapped[str | None] = mapped_column(String(20))  # Goods | Services
    advance_gst_rate: Mapped[Decimal | None] = mapped_column(Numeric(9, 4))
    advance_gst_amount: Mapped[Decimal] = mapped_column(
        Numeric(21, 6), nullable=False, default=0, server_default=text("0")
    )
    advance_is_inter_state: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    advance_gst_outstanding: Mapped[Decimal] = mapped_column(
        Numeric(21, 6), nullable=False, default=0, server_default=text("0")
    )

    references: Mapped[list["PaymentEntryReference"]] = relationship(
        back_populates="payment_entry", cascade="all, delete-orphan", order_by="PaymentEntryReference.idx"
    )
    deductions: Mapped[list["PaymentEntryDeduction"]] = relationship(
        back_populates="payment_entry", cascade="all, delete-orphan", order_by="PaymentEntryDeduction.idx"
    )


class PaymentEntryReference(Base, DocumentMixin):
    __tablename__ = "payment_entry_references"

    payment_entry_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("payment_entries.id", ondelete="CASCADE"), nullable=False
    )
    idx: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    reference_doctype: Mapped[str] = mapped_column(String(60), nullable=False)  # Sales Invoice / Purchase Invoice
    reference_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    reference_name: Mapped[str | None] = mapped_column(String(140))
    total_amount: Mapped[Decimal] = mapped_column(Numeric(21, 6), nullable=False, default=0, server_default=text("0"))
    outstanding_amount: Mapped[Decimal] = mapped_column(
        Numeric(21, 6), nullable=False, default=0, server_default=text("0")
    )
    allocated_amount: Mapped[Decimal] = mapped_column(
        Numeric(21, 6), nullable=False, default=0, server_default=text("0")
    )

    payment_entry: Mapped[PaymentEntry] = relationship(back_populates="references")


class PaymentEntryDeduction(Base, DocumentMixin):
    __tablename__ = "payment_entry_deductions"

    payment_entry_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("payment_entries.id", ondelete="CASCADE"), nullable=False
    )
    idx: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    account_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("accounts.id"), nullable=False)
    cost_center_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("cost_centers.id"))
    amount: Mapped[Decimal] = mapped_column(Numeric(21, 6), nullable=False, default=0, server_default=text("0"))
    description: Mapped[str | None] = mapped_column(String(300))
    # What the deduction is (app.services.settlement.KINDS): TDS, GST TDS, GST TCS, Discount,
    # Interest, Bank Charges, Write Off, Round Off, Retention, Other. Null on old rows.
    kind: Mapped[str | None] = mapped_column(String(30))
    reference_doctype: Mapped[str | None] = mapped_column(String(60))  # the invoice it belongs to
    reference_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    section_code: Mapped[str | None] = mapped_column(String(20))  # 194J, 194C, ...
    rate: Mapped[Decimal | None] = mapped_column(Numeric(8, 4))
    base_amount: Mapped[Decimal | None] = mapped_column(Numeric(21, 6))  # taxable value it was worked on
    # GST inside the amount (₹59 of bank charges = ₹50 + ₹9 input GST): posted to gst_account_id.
    gst_amount: Mapped[Decimal] = mapped_column(Numeric(21, 6), nullable=False, default=0, server_default=text("0"))
    gst_account_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("accounts.id"))
    # A document the settlement made for this row (a GST credit note for a discount, an
    # interest invoice); amount is then 0 and the document carries the money.
    created_doctype: Mapped[str | None] = mapped_column(String(60))
    created_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    # The loop this row opened is closed: TDS seen in 26AS, GST-TDS credited, retention released.
    closed_on: Mapped[date | None] = mapped_column(Date)
    closure_ref: Mapped[str | None] = mapped_column(String(140))

    payment_entry: Mapped[PaymentEntry] = relationship(back_populates="deductions")


class AdvanceGstAdjustment(Base, DocumentMixin, CompanyScopedMixin):
    """One advance-to-invoice adjustment of GST-on-advance (GSTR-1 Table 11B source).

    Written by payment reconciliation when a GST-bearing advance is applied to an invoice:
    records the tax reversed (Dr Output GST / Cr 'GST on Advances' control) so Table 11B and
    the GSTR-3B 3.1(a) netting are queryable per period. The invoice keeps its own full Output
    GST; this reversal is what stops the advance tax being counted twice."""

    __tablename__ = "advance_gst_adjustments"

    payment_entry_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("payment_entries.id", ondelete="CASCADE"), nullable=False
    )
    invoice_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    posting_date: Mapped[date] = mapped_column(Date, nullable=False)
    place_of_supply: Mapped[str | None] = mapped_column(String(64))
    rate: Mapped[Decimal] = mapped_column(Numeric(9, 4), nullable=False, default=0, server_default=text("0"))
    base: Mapped[Decimal] = mapped_column(Numeric(21, 6), nullable=False, default=0, server_default=text("0"))
    cgst: Mapped[Decimal] = mapped_column(Numeric(21, 6), nullable=False, default=0, server_default=text("0"))
    sgst: Mapped[Decimal] = mapped_column(Numeric(21, 6), nullable=False, default=0, server_default=text("0"))
    igst: Mapped[Decimal] = mapped_column(Numeric(21, 6), nullable=False, default=0, server_default=text("0"))
    cess: Mapped[Decimal] = mapped_column(Numeric(21, 6), nullable=False, default=0, server_default=text("0"))


class BankStatementImport(Base, DocumentMixin, CompanyScopedMixin):
    """One imported bank statement (a file, typed lines, or just a closing balance).

    Keeps what the statement itself says: its period and its opening and closing balance.
    The closing balance is what the reconciliation statement checks the books against, so
    "balance per bank" comes from the bank, not from the books."""

    __tablename__ = "bank_statement_imports"
    __table_args__ = (
        Index("ix_bank_statement_imports_account", "bank_account_id", "period_to"),
    )

    bank_account_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("bank_accounts.id"), nullable=False
    )
    file_name: Mapped[str | None] = mapped_column(String(255))
    file_hash: Mapped[str | None] = mapped_column(String(64))  # SHA-256 of the uploaded file
    source_format: Mapped[str] = mapped_column(String(30), nullable=False)  # CSV | Excel | MT940 | Manual | Balance
    detected_layout: Mapped[str | None] = mapped_column(String(60))  # HDFC, ICICI, ...
    period_from: Mapped[date | None] = mapped_column(Date)
    period_to: Mapped[date | None] = mapped_column(Date)
    opening_balance: Mapped[Decimal | None] = mapped_column(Numeric(21, 6))
    closing_balance: Mapped[Decimal | None] = mapped_column(Numeric(21, 6))
    lines_imported: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    lines_skipped: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))


class BankTransaction(Base, DocumentMixin, CompanyScopedMixin):
    """A single line from an imported bank statement (source: erpnext Bank Transaction).

    Posts NO GL of its own — it represents what the bank actually did. ``deposit`` = money
    in, ``withdrawal`` = money out; exactly one is non-zero. Its matches
    (``BankTransactionMatch``) say which vouchers in the books account for it: one line may
    be matched to several vouchers, and one voucher may be spread over several lines.
    ``allocated_amount`` / ``unallocated_amount`` are absolute amounts of the line.
    """

    __tablename__ = "bank_transactions"
    __table_args__ = (
        UniqueConstraint("company_id", "name", name="uq_bank_transaction_name"),
        Index("ix_bank_transactions_account_status", "bank_account_id", "status"),
        Index("ix_bank_transactions_fingerprint", "bank_account_id", "fingerprint"),
    )

    name: Mapped[str] = mapped_column(String(140), nullable=False)  # naming-series doc number
    bank_account_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("bank_accounts.id"), nullable=False
    )
    statement_import_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("bank_statement_imports.id", ondelete="SET NULL")
    )
    date: Mapped[date] = mapped_column(Date, nullable=False)  # statement line date
    description: Mapped[str | None] = mapped_column(String(500))
    reference_number: Mapped[str | None] = mapped_column(String(140))  # UTR / cheque / bank ref
    deposit: Mapped[Decimal] = mapped_column(Numeric(21, 6), nullable=False, default=0, server_default=text("0"))
    withdrawal: Mapped[Decimal] = mapped_column(Numeric(21, 6), nullable=False, default=0, server_default=text("0"))
    balance: Mapped[Decimal | None] = mapped_column(Numeric(21, 6))  # running balance printed on the statement
    fingerprint: Mapped[str | None] = mapped_column(String(64))  # spots a line imported twice
    allocated_amount: Mapped[Decimal] = mapped_column(
        Numeric(21, 6), nullable=False, default=0, server_default=text("0")
    )
    unallocated_amount: Mapped[Decimal] = mapped_column(
        Numeric(21, 6), nullable=False, default=0, server_default=text("0")
    )
    # Unreconciled | Partially Reconciled | Reconciled
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="Unreconciled", server_default=text("'Unreconciled'")
    )

    matches: Mapped[list["BankTransactionMatch"]] = relationship(
        back_populates="bank_transaction", cascade="all, delete-orphan",
        order_by="BankTransactionMatch.idx", lazy="selectin",
    )

    # The first match, for screens and API clients that show one voucher per line.
    @property
    def matched_voucher_type(self) -> str | None:
        return self.matches[0].voucher_type if self.matches else None

    @property
    def matched_voucher_id(self) -> uuid.UUID | None:
        return self.matches[0].voucher_id if self.matches else None

    @property
    def matched_voucher_no(self) -> str | None:
        return self.matches[0].voucher_no if self.matches else None

    @property
    def created_voucher(self) -> bool:
        return any(m.created_voucher for m in self.matches)

    @property
    def signed_amount(self) -> Decimal:
        return Decimal(self.deposit) - Decimal(self.withdrawal)


class BankTransactionMatch(Base, DocumentMixin, CompanyScopedMixin):
    """One voucher that accounts for (part of) a statement line.

    ``amount`` is signed against the bank account (money in +, out -), like the line.
    ``voucher_type`` is Payment Entry, Journal Entry, or Bank Transaction — the last for
    two opposite lines that cancel each other out (a returned cheque, a reversed debit).
    ``created_voucher``: the reconciliation tool made the voucher from this line, so
    removing the match cancels it."""

    __tablename__ = "bank_transaction_matches"
    __table_args__ = (
        Index("ix_bank_transaction_matches_voucher", "voucher_type", "voucher_id"),
    )

    bank_transaction_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("bank_transactions.id", ondelete="CASCADE"), nullable=False
    )
    idx: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    voucher_type: Mapped[str] = mapped_column(String(40), nullable=False)
    voucher_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    voucher_no: Mapped[str | None] = mapped_column(String(140))
    amount: Mapped[Decimal] = mapped_column(Numeric(21, 6), nullable=False)
    created_voucher: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )

    bank_transaction: Mapped[BankTransaction] = relationship(back_populates="matches")




class TaxPayment(Base, DocumentMixin, CompanyScopedMixin):
    """A TDS, TCS or GST deposit paid from the bank (challan 281 / GST PMT-06).

    Clears the liability it pays (TDS/TCS payable, or the GST heads) through a journal
    entry matched to the bank line. ``heads`` lists ``{"account_id", "label", "amount"}``."""

    __tablename__ = "tax_payments"
    __table_args__ = (Index("ix_tax_payments_kind_period", "company_id", "kind", "period_to"),)

    kind: Mapped[str] = mapped_column(String(10), nullable=False)  # TDS | TCS | GST
    payment_date: Mapped[date] = mapped_column(Date, nullable=False)
    period_from: Mapped[date] = mapped_column(Date, nullable=False)
    period_to: Mapped[date] = mapped_column(Date, nullable=False)
    section_code: Mapped[str | None] = mapped_column(String(20))
    challan_no: Mapped[str | None] = mapped_column(String(40))  # challan serial no. / CPIN
    bsr_code: Mapped[str | None] = mapped_column(String(20))
    cin: Mapped[str | None] = mapped_column(String(40))
    amount: Mapped[Decimal] = mapped_column(Numeric(21, 6), nullable=False)
    heads: Mapped[list] = mapped_column(JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb"))
    bank_transaction_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("bank_transactions.id", ondelete="SET NULL")
    )
    journal_entry_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    remarks: Mapped[str | None] = mapped_column(String(300))
