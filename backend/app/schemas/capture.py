"""Document capture and business contacts: request and response shapes."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, field_validator

from app.core.field_masking import MaskedAs
from app.core.sensitivity import pii_field
from app.schemas.common import ORMModel

CaptureKind = Literal["card", "purchase_invoice", "sales_invoice"]
CaptureStatus = Literal["uploaded", "processing", "ready", "failed", "approved", "rejected"]
SaveAs = Literal["customer_contact", "supplier_contact", "lead", "business_contact"]
ContactKind = Literal["lead", "other"]


def _clean(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    return value or None


# --- business contacts -------------------------------------------------------------------------


class BusinessContactBase(BaseModel):
    name: str = Field(min_length=1, max_length=140)
    kind: ContactKind = "other"
    designation: str | None = Field(default=None, max_length=140)
    company_name: str | None = Field(default=None, max_length=140)
    mobile: str | None = pii_field(default=None, max_length=40)
    phone: str | None = pii_field(default=None, max_length=40)
    email: str | None = pii_field(default=None, max_length=140)
    website: str | None = Field(default=None, max_length=240)
    address: str | None = pii_field(default=None)
    notes: str | None = None

    @field_validator("name", "designation", "company_name", "mobile", "phone", "email", "website", "address", "notes")
    @classmethod
    def _strip(cls, v: str | None) -> str | None:
        return _clean(v)


class BusinessContactCreate(BusinessContactBase):
    # Saving despite a phone or email another contact already has (the 409 lists them).
    allow_duplicate: bool = False


class BusinessContactUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=140)
    kind: ContactKind | None = None
    designation: str | None = Field(default=None, max_length=140)
    company_name: str | None = Field(default=None, max_length=140)
    mobile: str | None = pii_field(default=None, max_length=40)
    phone: str | None = pii_field(default=None, max_length=40)
    email: str | None = pii_field(default=None, max_length=140)
    website: str | None = Field(default=None, max_length=240)
    address: str | None = pii_field(default=None)
    notes: str | None = None
    allow_duplicate: bool = False


class BusinessContactResponse(ORMModel):
    id: uuid.UUID
    kind: ContactKind
    name: str
    designation: str | None
    company_name: str | None
    mobile: str | None = pii_field(default=None)
    phone: str | None = pii_field(default=None)
    email: str | None = pii_field(default=None)
    website: str | None
    address: str | None = pii_field(default=None)
    notes: str | None
    source: str
    capture_id: uuid.UUID | None
    creation: datetime
    modified: datetime


class ContactListItem(BaseModel):
    """One row of the app's contacts list. ``source`` says where it lives and so where an edit goes:
    ``business`` rows use /business-contacts, ``customer`` / ``supplier`` rows are party contacts."""

    id: uuid.UUID
    source: Literal["business", "customer", "supplier"]
    kind: str | None = None  # lead | other for business rows
    name: str
    designation: str | None = None
    company_name: str | None = None
    mobile: str | None = pii_field(default=None)
    phone: str | None = pii_field(default=None)
    email: str | None = pii_field(default=None)
    party_id: uuid.UUID | None = None


# --- captures ----------------------------------------------------------------------------------


class CapturePage(BaseModel):
    """A further page of the same document: the back of a card, page 2 of a bill."""

    file_name: str = Field(min_length=1, max_length=255)
    content_base64: str
    content_type: str = Field(default="application/octet-stream", max_length=120)


class CaptureCreate(BaseModel):
    kind: CaptureKind
    file_name: str = Field(min_length=1, max_length=255)
    content_base64: str
    content_type: str = Field(default="application/octet-stream", max_length=120)
    # Other photos of the SAME document, read together with the first (a card printed on both sides).
    extra_pages: list[CapturePage] = Field(default_factory=list, max_length=5)


class CaptureFieldKeys(BaseModel):
    """Which fields read from a visiting card hold personal data (``CARD`` in
    ``app/services/capture/schemas.py``): ``fields`` is a plain dict keyed by field name, so only
    these tags are read (``MaskedAs``, ``app/core/field_masking.py``). A hidden one goes out as
    null; the review screen shows it blank and sends back only what the person changes."""

    mobile: Any = pii_field(default=None)
    phone: Any = pii_field(default=None)
    email: Any = pii_field(default=None)
    address: Any = pii_field(default=None)


class CapturePatch(BaseModel):
    """Edit what was read. A field set to ``null`` is cleared. ``lines`` replaces every row."""

    fields: Annotated[dict[str, Any] | None, MaskedAs(CaptureFieldKeys)] = None
    lines: list[dict[str, Any]] | None = None
    party_id: uuid.UUID | None = None


class FieldOut(BaseModel):
    value: Any = None
    confidence: float | None = None
    uncertain: bool = False
    edited: bool = False
    extracted_value: Any = None  # what the reader saw, kept when a person overwrote it


class CheckOut(BaseModel):
    key: str
    status: Literal["pass", "warn", "fail", "info"]
    message: str
    field: str | None = None
    candidates: list[dict[str, Any]] | None = None


class ValidationOut(BaseModel):
    ok: bool  # no failing check: approval is allowed
    checks: list[CheckOut]
    checked_at: datetime | None = None


class SaveChoice(BaseModel):
    save_as: SaveAs
    label: str
    needs_party: Literal["customer", "supplier"] | None = None


class DuplicateHint(BaseModel):
    kind: Literal["contact", "business_contact", "customer", "supplier"]
    id: uuid.UUID
    name: str
    matched_on: list[Literal["mobile", "phone", "email", "company", "gstin"]]
    party_id: uuid.UUID | None = None  # the customer / supplier a contact sits under
    party_name: str | None = None
    party_type: Literal["customer", "supplier"] | None = None
    suggested_save_as: SaveAs | None = None


class CardReview(BaseModel):
    """What the person picks from before saving a card. Nothing is saved until save-contact."""

    save_options: list[SaveChoice]
    default_save_as: SaveAs
    duplicates: list[DuplicateHint]
    party_candidates: list[DuplicateHint]  # parties whose name resembles the card's company
    create_party_name: str | None = None  # what "create the company" would be called


class InvoiceReview(BaseModel):
    party_type: Literal["customer", "supplier"]
    party_id: uuid.UUID | None
    party_candidates: list[DuplicateHint]
    create_party_name: str | None = None
    possible_duplicate_of: uuid.UUID | None = None  # an earlier capture of the same file


class CaptureResponse(BaseModel):
    id: uuid.UUID
    kind: CaptureKind
    status: CaptureStatus
    file_name: str
    content_type: str
    attachment_id: uuid.UUID | None
    page_count: int = 1  # the first file plus any further pages; GET /captures/{id}/image?page=N
    reference_date: date
    uploaded_by: uuid.UUID | None
    creation: datetime
    modified: datetime
    provider: str | None = None
    error: str | None = None
    fields: Annotated[dict[str, FieldOut], MaskedAs(CaptureFieldKeys)] = Field(default_factory=dict)
    lines: list[dict[str, Any]] = Field(default_factory=list)
    uncertain_fields: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    attempts: list[dict[str, Any]] = Field(default_factory=list)
    validation: ValidationOut | None = None
    review: CardReview | InvoiceReview | None = None
    target_doctype: str | None = None
    target_id: uuid.UUID | None = None
    approved_at: datetime | None = None


class CaptureListItem(BaseModel):
    id: uuid.UUID
    kind: CaptureKind
    status: CaptureStatus
    file_name: str
    creation: datetime
    uploaded_by: uuid.UUID | None
    summary: str | None = None  # the card's name and company, or the bill's party and number
    error: str | None = None
    target_doctype: str | None = None
    target_id: uuid.UUID | None = None


class PartyChoice(BaseModel):
    """Where the invoice's other party comes from: an existing one, or create one from the capture."""

    party_id: uuid.UUID | None = None
    create_party: bool = False


class CaptureApprove(PartyChoice):
    posting_date: date | None = None


class ContactSave(BaseModel):
    save_as: SaveAs
    customer_id: uuid.UUID | None = None  # customer_contact: the customer to add the contact to
    supplier_id: uuid.UUID | None = None  # supplier_contact
    create_party: bool = False  # customer_/supplier_contact: create the company from the card
    party_name: str | None = Field(default=None, max_length=140)  # name for the created party
    existing_contact_id: uuid.UUID | None = None  # "add to existing": fill this contact's blanks
    allow_duplicate: bool = False  # save even though the same phone or email exists


class ContactSaveResult(BaseModel):
    saved_as: SaveAs
    contact_doctype: Literal["Contact", "Business Contact"]
    contact_id: uuid.UUID
    party_id: uuid.UUID | None = None
    party_created: bool = False
    updated_existing: bool = False
    # Card fields this destination cannot hold (a party contact has no website or address).
    not_saved: list[str] = Field(default_factory=list)
    capture: CaptureResponse


class ApproveResult(BaseModel):
    document_doctype: str
    document_id: uuid.UUID
    document_name: str | None
    party_created: bool = False
    warnings: list[str] = Field(default_factory=list)
    capture: CaptureResponse
