"""Schemas for the company print/branding profile and company addresses (Section 4.5).

The ``PrintProfile`` is persisted as the ``print_settings`` JSONB value on
``SystemSetting`` (company-scoped) — no dedicated table. Company addresses reuse
the ``Address`` table (rows flagged ``is_company_address``).
"""

import re
import uuid
from typing import Any, Literal

from pydantic import BaseModel, EmailStr, Field, field_validator

from app.core.sensitivity import pii_field, standard_field
from app.schemas.common import ORMModel

# Roughly 1.5 MB once base64-encoded — rejects oversized logo/signature uploads
# that would bloat the settings row.
_MAX_DATA_URI = 2_000_000

# The only shape an image may take: an inline base64 raster. Anything else goes into
# <img src> for WeasyPrint, which would fetch a URL (SSRF, local file reads — audit H1).
# SVG is excluded on purpose: it is a document that can reference other resources.
_SAFE_IMAGE_DATA_URI = re.compile(r"data:image/(?:png|jpeg|webp|gif);base64,[A-Za-z0-9+/]+={0,2}")
IMAGE_FIELDS = ("logo_data_uri", "signature_data_uri")


def is_safe_image_data_uri(value: str) -> bool:
    return _SAFE_IMAGE_DATA_URI.fullmatch(value) is not None


def drop_unsafe_images(value: dict[str, Any]) -> dict[str, Any]:
    """A stored profile with its unsafe image fields removed and everything else kept.

    For values that reached the database around the schema (older rows, the raw settings
    route): failing the whole profile would silently strip bank details and signatory from
    every document the company prints.
    """
    cleaned = dict(value)
    for name in IMAGE_FIELDS:
        image = cleaned.get(name)
        if image is not None and not (isinstance(image, str) and is_safe_image_data_uri(image)):
            cleaned[name] = None
    return cleaned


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
    def _safe_image(cls, v: str | None) -> str | None:
        if not v:
            return None
        if len(v) > _MAX_DATA_URI:
            raise ValueError("Image is too large (max ~1.5 MB). Please upload a smaller file.")
        if not is_safe_image_data_uri(v):
            raise ValueError("Upload a PNG, JPEG, WebP or GIF image.")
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
