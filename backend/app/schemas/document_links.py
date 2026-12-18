"""Linked documents of an invoice — the end-to-end trail shown under its preview.

``documents`` is every document the invoice is connected to (order, delivery, payment,
journal, credit note, tax deposit), in flow order. ``gst``, ``withholding`` and ``ledger``
are the invoice's own tax position: what GST it charged and where that is reported, what
TDS/TCS was withheld on it or at its settlement, and the ledger lines it posted.
"""

import uuid
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel

Stage = Literal["order", "delivery", "invoice", "payment", "tax"]


class LinkedDocument(BaseModel):
    doctype: str
    id: uuid.UUID
    name: str
    posting_date: date | None = None
    status: str | None = None
    docstatus: int | None = None
    amount: Decimal | None = None
    currency: str | None = None
    stage: Stage
    relation: str  # how it is linked, in words: "Payment received", "Sales Order billed"
    detail: str | None = None  # e.g. "Allocated 50,000.00 · TDS 1,000.00"
    printable: bool = False  # has a print format and the user may print it


class GstPosition(BaseModel):
    taxable_value: Decimal
    cgst: Decimal
    sgst: Decimal
    igst: Decimal
    cess: Decimal
    total_tax: Decimal
    supply_type: Literal["Inter-state", "Intra-state", "Unknown"]
    place_of_supply: str | None = None
    party_gstin: str | None = None
    reverse_charge: bool = False
    return_period: str  # "Nov 2026"
    reported_in: str  # "GSTR-1 · 4A B2B" / "GSTR-3B · 4(A)(5) ITC"


class WithholdingRow(BaseModel):
    kind: str  # TDS | TCS | GST TDS | GST TCS | Discount | Interest | ...
    source: str  # "On this invoice" / "At receipt PE-0001"
    payment_entry_id: uuid.UUID | None = None
    section: str | None = None
    rate: Decimal | None = None
    base_amount: Decimal | None = None
    amount: Decimal
    status: str | None = None  # "Open" / "Matched (26AS Q3)"


class TaxDeposit(BaseModel):
    kind: str  # TDS | TCS | GST
    payment_date: date
    period_from: date
    period_to: date
    challan_no: str | None = None
    section_code: str | None = None
    amount: Decimal
    journal_entry_id: uuid.UUID | None = None


class LedgerLine(BaseModel):
    account: str
    party: str | None = None
    debit: Decimal
    credit: Decimal


TrackState = Literal["done", "partial", "pending", "overdue", "na"]


class TrackRef(BaseModel):
    doctype: str
    id: uuid.UUID
    name: str


class TrackItem(BaseModel):
    """One question the invoice answers at a glance: was it delivered, paid, matched to the
    bank, its GST paid or claimed, its TDS/TCS deposited or claimed, any credit note."""

    key: Literal["delivery", "payment", "bank", "gst", "withholding", "returns"]
    label: str
    state: TrackState  # done | partial | pending | overdue | na (does not apply)
    headline: str
    lines: list[str] = []  # the evidence: challan numbers, bank lines, due dates
    refs: list[TrackRef] = []  # documents behind it, to jump to


class InvoiceLinks(BaseModel):
    doctype: str
    id: uuid.UUID
    name: str
    documents: list[LinkedDocument]
    gst: GstPosition | None = None
    withholding: list[WithholdingRow]
    deposits: list[TaxDeposit]
    ledger: list[LedgerLine]
    tracker: list[TrackItem] = []
