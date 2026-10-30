"""Schemas for the company print/branding profile and company addresses (Section 4.5).

The ``PrintProfile`` is persisted as the ``print_settings`` JSONB value on
``SystemSetting`` (company-scoped) — no dedicated table. Company addresses reuse
the ``Address`` table (rows flagged ``is_company_address``).
"""

import uuid
from typing import Literal

from pydantic import BaseModel, EmailStr, Field, field_validator

from app.core.sensitivity import pii_field, standard_field
from app.schemas.common import ORMModel

# Roughly 1.5 MB once base64-encoded — rejects oversized logo/signature uploads
# that would bloat the settings row.
_MAX_DATA_URI = 2_000_000


class BankDetails(BaseModel):
    bank_name: str | None = pii_field(default=None)
    account_no: str | None = pii_field(default=None)
    ifsc: str | None = pii_field(default=None)
    branch: str | None = None
    swift: str | None = pii_field(default=None)


class PrintToggles(BaseModel):
    amount_in_words: bool = True
    bank_details: bool = standard_field(default=True)  # a print-section toggle, not PII
    signatory: bool = True
    tax_copy_labels: bool = True


class PrintProfile(BaseModel):
    """Company print/branding profile (the ``print_settings`` JSONB value)."""

    logo_data_uri: str | None = None
    email: str | None = pii_field(default=None)
    phone: str | None = pii_field(default=None)
    website: str | None = None
    # A container — its own leaf fields (BankDetails above) carry the real tags.
    bank: BankDetails = standard_field(default_factory=BankDetails)
    signature_data_uri: str | None = None
    signatory_name: str | None = None
    signatory_designation: str | None = None
    theme: Literal["classic", "modern", "compact"] = "classic"
    # Optional per-doctype overrides: {"Sales Invoice": "modern"} / {"Sales Invoice": "<address_id>"}
    doctype_theme: dict[str, str] = Field(default_factory=dict)
    # Per-doctype -> address-id mapping (config), not a raw address itself.
    doctype_address: dict[str, str] = standard_field(default_factory=dict)
    toggles: PrintToggles = Field(default_factory=PrintToggles)

    @field_validator("logo_data_uri", "signature_data_uri")
    @classmethod
    def _within_size(cls, v: str | None) -> str | None:
        if v and len(v) > _MAX_DATA_URI:
            raise ValueError("Image is too large (max ~1.5 MB). Please upload a smaller file.")
        return v


class EmailDocumentRequest(BaseModel):
    """Email a document. All fields optional — recipient defaults to the party's
    email, and subject/body to sensible auto-generated text."""

    to: list[EmailStr] | None = None
    subject: str | None = Field(default=None, max_length=300)
    body: str | None = None


class EmailSendResult(BaseModel):
    status: str  # Sent | Failed
    to: list[str]
    email_log_id: uuid.UUID
    error: str | None = None


class CompanyAddressIn(BaseModel):
    address_title: str = standard_field(min_length=1, max_length=140)  # a label, not the address itself
    address_type: str = standard_field(default="Registered Office", max_length=40)
    address_line1: str = pii_field(min_length=1, max_length=240)
    address_line2: str | None = pii_field(default=None, max_length=240)
    city: str | None = Field(default=None, max_length=100)
    state: str | None = Field(default=None, max_length=100)
    pincode: str | None = pii_field(default=None, max_length=20)
    country: str | None = Field(default=None, max_length=100)


class CompanyAddressResponse(ORMModel):
    id: uuid.UUID
    address_title: str = standard_field()  # a label, not the address itself
    address_type: str = standard_field()
    address_line1: str = pii_field()
    address_line2: str | None = pii_field()
    city: str | None
    state: str | None
    pincode: str | None = pii_field()
    country: str | None
