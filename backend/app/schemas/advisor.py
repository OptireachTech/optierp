"""Practice access requests by email and the owner's consent through a link.

docs/CA_CS_ADVISOR_CONSENT_PLAN.md §6.3, §6.5, §8 (Phase 1).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, EmailStr, Field, field_validator

from app.core.sensitivity import pii_field
from app.schemas.practice import Service

ConsentState = Literal["open", "authorised", "refused", "withdrawn", "expired", "link_expired", "replaced"]


class AccessRequestIn(BaseModel):
    email: EmailStr = pii_field()
    # The practice's own name for the business, for its list. Never shown to the business.
    business_name: str | None = Field(default=None, max_length=200)
    services: list[Service] = Field(min_length=1)
    include_banking: bool = True
    message: str | None = Field(default=None, max_length=1000)

    @field_validator("services")
    @classmethod
    def _distinct(cls, v: list[str]) -> list[str]:
        return list(dict.fromkeys(v))


class AccessRequestOut(BaseModel):
    id: uuid.UUID
    reference: str
    business_name: str | None
    recipient: str = pii_field()  # masked
    services: list[str]
    include_banking: bool
    status: str
    sent_at: datetime
    expires_at: datetime
    decided_at: datetime | None = None
    decided_reason: str | None = None
    reminded_at: datetime | None = None
    letter_sent: bool | None = None


class ConsentTokenIn(BaseModel):
    token: str = Field(min_length=10, max_length=200)


class ConsentPreviewOut(BaseModel):
    """What anyone holding the link sees before signing in: enough to know what it is."""

    state: ConsentState
    firm_name: str
    firm_kind: str
    recipient: str = pii_field()  # masked


class ServiceAccessOut(BaseModel):
    key: str
    label: str
    access: str


class BusinessOptionOut(BaseModel):
    company_id: uuid.UUID
    name: str
    gstin: str | None = None  # masked


class ConsentDetailsOut(BaseModel):
    request_reference: str
    firm_name: str
    firm_kind: str
    recipient: str = pii_field()
    message: str | None
    services: list[ServiceAccessOut]
    # Shown, and stored in the consent text, when GST / TDS / ITR are chosen without
    # bookkeeping: in this version they need the same access as bookkeeping (plan §7).
    shared_access_note: str
    shared_access_services: list[str]
    include_banking: bool
    banking_included: str
    banking_excluded: str
    always_excluded: list[str]
    period: str
    terms_version: str
    terms_text: str
    businesses: list[BusinessOptionOut]
    expires_at: datetime


class ConsentDecisionIn(BaseModel):
    token: str = Field(min_length=10, max_length=200)
    decision: Literal["authorise", "decline"]
    company_id: uuid.UUID | None = None
    services: list[Service] = Field(default_factory=list)
    include_banking: bool = False
    declared_authority: bool = False
    agreed_terms: bool = False
    reason: str | None = Field(default=None, max_length=500)


class ConsentResultOut(BaseModel):
    state: ConsentState
    reference: str | None = None
    firm_name: str
    client_name: str | None = None
    engagement_id: uuid.UUID | None = None


class PendingRequestOut(BaseModel):
    id: uuid.UUID
    reference: str
    firm_name: str
    firm_kind: str
    services: list[str]
    sent_at: datetime
    expires_at: datetime
