"""What to extract from each kind of document.

The plan's "registry of document types" (section 4.3): adding a kind is one entry here, not a new
flow. A schema is provider-neutral; each extractor turns it into its own request.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

FieldType = Literal["text", "number", "date", "lines"]

GSTIN_PATTERN = r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$"


@dataclass(frozen=True, slots=True)
class FieldDef:
    name: str
    type: FieldType
    instructions: str = ""
    pattern: str | None = None  # text only
    decimals: int | None = None  # number only


@dataclass(frozen=True, slots=True)
class DocTypeSchema:
    kind: str
    label: str
    fields: tuple[FieldDef, ...]
    target_doctype: str | None = None  # the draft approval creates; None for a card
    party: Literal["customer", "supplier"] | None = None
    sensitivity: Literal["standard", "pii", "restricted"] = "pii"
    scalar_names: tuple[str, ...] = field(init=False, default=())

    def __post_init__(self) -> None:
        object.__setattr__(self, "scalar_names", tuple(f.name for f in self.fields if f.type != "lines"))

    def get(self, name: str) -> FieldDef | None:
        return next((f for f in self.fields if f.name == name), None)


CARD = DocTypeSchema(
    kind="card",
    label="Visiting card",
    fields=(
        FieldDef("name", "text", "Full name of the person on the card, as printed. Not the company name."),
        FieldDef("designation", "text", "Job title of the person, e.g. Director, Sales Manager."),
        FieldDef("company", "text", "Name of the company or firm the person works for."),
        FieldDef("mobile", "text", "Mobile or cell number of the person, with country code if printed."),
        FieldDef("phone", "text", "Landline or office telephone number, not the mobile."),
        FieldDef("email", "text", "Email address.", pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$"),
        FieldDef("website", "text", "Website address."),
        FieldDef("address", "text", "Full postal address on one line, including city and PIN code."),
    ),
)

_INVOICE_FIELDS = (
    FieldDef("party_name", "text", "Legal name of the OTHER party, never our own company. On a bill we received this is the "
             "SELLER: the company that issued the document, whose name is in the letterhead at the top and who owns "
             "the GSTIN printed beside it. It is never the company after 'Bill to', 'Buyer', 'Consignee' or 'Ship to'. "
             "On an invoice we issued it is the buyer."),
    FieldDef("party_gstin", "text", "GSTIN of that other party (15 characters).", pattern=GSTIN_PATTERN),
    FieldDef("document_no", "text", "The invoice or bill number as printed."),
    FieldDef("document_date", "date", "The invoice or bill date."),
    FieldDef("place_of_supply", "text", "Place of supply, state name or code."),
    FieldDef("subtotal", "number", "Total taxable value before GST.", decimals=2),
    FieldDef("cgst", "number", "Total CGST amount.", decimals=2),
    FieldDef("sgst", "number", "Total SGST or UTGST amount.", decimals=2),
    FieldDef("igst", "number", "Total IGST amount.", decimals=2),
    FieldDef("grand_total", "number", "Final invoice total payable, after tax and round-off.", decimals=2),
    FieldDef("irn", "text", "The e-invoice IRN, a 64-character hash, if printed."),
    FieldDef("lines", "lines", "The item rows of the invoice table; skip tax-summary and total rows."),
)

PURCHASE_INVOICE = DocTypeSchema(
    kind="purchase_invoice", label="Supplier bill", fields=_INVOICE_FIELDS,
    target_doctype="Purchase Invoice", party="supplier",
)
SALES_INVOICE = DocTypeSchema(
    kind="sales_invoice", label="Sales invoice copy", fields=_INVOICE_FIELDS,
    target_doctype="Sales Invoice", party="customer",
)

SCHEMAS: dict[str, DocTypeSchema] = {s.kind: s for s in (CARD, PURCHASE_INVOICE, SALES_INVOICE)}

# The columns of one invoice row, in the order extractors are asked for them.
LINE_PROPERTIES: tuple[tuple[str, str], ...] = (
    ("description", "text"), ("item_code", "text"), ("hsn_sac_code", "text"), ("qty", "number"),
    ("uom", "text"), ("rate", "number"), ("amount", "number"),
)
