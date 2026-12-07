"""Practice workspace schemas (CA/CS client onboarding POC)."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import Literal

import re

from pydantic import BaseModel, Field, field_validator, model_validator

from app.core.sensitivity import pii_field
from app.schemas.common import ORMModel

Constitution = Literal["individual", "huf", "proprietorship", "partnership", "llp", "company", "trust", "other"]
Service = Literal["books", "gst", "tds", "itr", "secretarial"]
FirmType = Literal["ca", "cs", "both"]
CheckStatus = Literal["pass", "fail", "na"]


_GSTIN = re.compile(r"^[0-3][0-9][A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
_PAN = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]$")

#: Where a client's data comes from; ``none`` means a business starting fresh, whose
#: checklist asks for its customers, products and opening balances instead of a migration.
SOURCE_SYSTEMS = ("tally", "busy", "zoho", "marg", "excel", "other", "none")


def clean_tax_ids(gstin: str | None, pan: str | None) -> tuple[str | None, str | None]:
    """Check the shapes and that they agree; a PAN left blank is read off the GSTIN
    (characters 3-12 of a GSTIN are the holder's PAN)."""
    if gstin and not _GSTIN.match(gstin):
        raise ValueError("GSTIN should be 15 characters, like 27AAPFU0939F1ZV")
    if pan and not _PAN.match(pan):
        raise ValueError("PAN should be 10 characters, like AAPFU0939F")
    if gstin and not pan:
        pan = gstin[2:12]
    if gstin and pan and gstin[2:12] != pan:
        raise ValueError("The PAN does not match the GSTIN (characters 3 to 12 of a GSTIN are the PAN)")
    return gstin, pan


class FirmProfile(BaseModel):
    firm_type: FirmType | None = None
    firm_name: str | None = None
    configured: bool = False


class FirmProfileIn(BaseModel):
    firm_type: FirmType
    firm_name: str | None = Field(default=None, max_length=200)


class PracticeClientCreate(BaseModel):
    client_name: str = Field(min_length=1, max_length=140)
    constitution: Constitution = "company"
    pan: str | None = pii_field(default=None, max_length=10)
    gstin: str | None = Field(default=None, max_length=15)
    cin: str | None = Field(default=None, max_length=21)
    services: list[Service] = Field(min_length=1)
    source_system: str | None = Field(default=None, max_length=40)
    cut_off_date: date | None = None
    notes: str | None = None

    @field_validator("pan", "gstin", "cin", mode="before")
    @classmethod
    def _upper(cls, v: str | None) -> str | None:
        return v.strip().upper() if isinstance(v, str) and v.strip() else None

    @field_validator("services")
    @classmethod
    def _dedupe(cls, v: list[str]) -> list[str]:
        return list(dict.fromkeys(v))

    @model_validator(mode="after")
    def _tax_ids(self) -> "PracticeClientCreate":
        self.gstin, self.pan = clean_tax_ids(self.gstin, self.pan)
        return self


class PracticeClientUpdate(BaseModel):
    status: Literal["onboarding", "live", "archived"] | None = None
    # Business details, edited on the client's Details tab. For a managed client or a
    # business's own row the GSTIN and PAN are copied onto the books company too (that
    # is what GST returns read); a connected business keeps its own company record.
    pan: str | None = pii_field(default=None, max_length=10)
    gstin: str | None = Field(default=None, max_length=15)
    cin: str | None = Field(default=None, max_length=21)
    constitution: Constitution | None = None
    services: list[Service] | None = None
    source_system: str | None = Field(default=None, max_length=40)
    cut_off_date: date | None = None
    notes: str | None = None

    @field_validator("pan", "gstin", "cin", mode="before")
    @classmethod
    def _upper(cls, v: str | None) -> str | None:
        return v.strip().upper() if isinstance(v, str) and v.strip() else None

    @model_validator(mode="after")
    def _tax_ids(self) -> "PracticeClientUpdate":
        if "gstin" in self.model_fields_set or "pan" in self.model_fields_set:
            gstin, pan = clean_tax_ids(self.gstin, self.pan)
            if "gstin" in self.model_fields_set:
                self.gstin = gstin
            if pan != self.pan:  # read off the GSTIN: mark it as sent so it is saved
                self.pan = pan
        return self


class PracticeClientOut(ORMModel):
    id: uuid.UUID
    client_name: str
    constitution: str
    pan: str | None = pii_field(default=None)
    gstin: str | None = None
    cin: str | None = None
    services: list[str]
    books_company_id: uuid.UUID | None = None
    secretarial_entity_id: uuid.UUID | None = None
    source_system: str | None = None
    cut_off_date: date | None = None
    status: str
    notes: str | None = None
    progress_done: int
    progress_total: int
    relationship: str = "managed"
    engagement_id: uuid.UUID | None = None


class OpenTargetsOut(BaseModel):
    books_company_id: uuid.UUID | None = None
    secretarial_company_id: uuid.UUID | None = None
    secretarial_entity_id: uuid.UUID | None = None
    relationship: str


class ChecklistItemOut(BaseModel):
    key: str
    section: str
    title: str
    help: str
    # Where "Go" leads, and in which context: the client's books company, the firm's
    # secretarial module with this client's entity selected, or the practice itself.
    route: str | None = None
    context: Literal["books", "secretarial", "practice", "details"]
    automatic: bool
    # done / todo for automatic items; pass / fail / na / pending for manual ones.
    status: str
    note: str | None = None
    detail: str | None = None


class ChecklistOut(BaseModel):
    client_id: uuid.UUID
    done: int
    total: int
    items: list[ChecklistItemOut]


class ChecklistAnswerIn(BaseModel):
    status: CheckStatus | None = None  # None clears the answer
    note: str | None = Field(default=None, max_length=2000)


class TieOutRequest(BaseModel):
    as_of_date: date
    file_name: str = Field(min_length=1, max_length=255)
    content_base64: str = Field(min_length=1, max_length=20_000_000)
    tolerance: Decimal = Field(default=Decimal("1.00"), ge=0)


class TieOutRowOut(BaseModel):
    source_name: str | None = None
    source_balance: Decimal | None = None
    account_id: uuid.UUID | None = None
    account_name: str | None = None
    optierp_balance: Decimal | None = None
    difference: Decimal | None = None
    status: Literal["matched", "difference", "only_in_source", "only_in_optierp"]
    match_method: str | None = None


class TieOutOut(ORMModel):
    id: uuid.UUID
    as_of_date: date
    file_name: str | None = None
    summary: dict
    rows: list[TieOutRowOut]
