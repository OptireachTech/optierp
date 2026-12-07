"""Practice access requests by email and the owner's consent through a link.

docs/CA_CS_ADVISOR_CONSENT_PLAN.md §6.3, §6.5, §8 (Phase 1).
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, EmailStr, Field, field_validator

from app.core.sensitivity import pii_field
from app.schemas.practice import Service

ConsentState = Literal[
    "open", "authorised", "awaiting_firm", "refused", "declined", "withdrawn", "expired", "link_expired", "replaced"
]
PracticeKind = Literal["ca", "cs", "ca_cs"]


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
    # practice_request (a practice asked) or business_request / email_invite (the business asked).
    flow: str = "practice_request"
    business_name: str | None = None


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
    # practice_request: a practice asked; business_request / email_invite: the business asked.
    flow: str
    firm_name: str
    firm_kind: str
    # Business-started only: who in the business set the request up, and whether the practice
    # still has to accept (and, for an invitation, sign up first).
    requested_by: str | None = None
    firm_invited: bool = False
    recipient: str = pii_field()
    message: str | None
    services: list[ServiceAccessOut]
    include_banking: bool
    banking_included: str
    banking_excluded: str
    always_excluded: list[str]
    period: str
    terms_version: str
    terms_text: str
    businesses: list[BusinessOptionOut]
    expires_at: datetime


class ConsentAnswer(BaseModel):
    """The owner's answer, however it arrives: through the emailed link or in the app."""

    decision: Literal["authorise", "decline"]
    company_id: uuid.UUID | None = None
    services: list[Service] = Field(default_factory=list)
    include_banking: bool = False
    declared_authority: bool = False
    agreed_terms: bool = False
    reason: str | None = Field(default=None, max_length=500)


class ConsentDecisionIn(ConsentAnswer):
    token: str = Field(min_length=10, max_length=200)


class InAppDecisionIn(ConsentAnswer):
    """Answered in the app, without the link (plan D2). Authorising needs the 6-digit code
    emailed to the owner a moment before; declining does not."""

    code: str | None = Field(default=None, max_length=12)


class CodeSentOut(BaseModel):
    sent_to: str = pii_field()  # masked
    expires_at: datetime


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
    # practice_request (a practice asked) or business_request / email_invite (your business asked;
    # an owner's consent is awaited). Phase 4: both can be answered in the app.
    flow: str = "practice_request"
    business_name: str | None = None
    requested_by: str | None = None


# --- Phase 2: the business chooses (docs/CA_CS_ADVISOR_CONSENT_PLAN.md §6.1-6.6) -------


def _clean_id(v: str | None) -> str | None:
    if v is None:
        return None
    v = "".join(v.split()).upper()
    return v or None


class PracticeProfileIn(BaseModel):
    city: str | None = Field(default=None, max_length=100)
    state: str | None = Field(default=None, max_length=100)
    icai_frn: str | None = Field(default=None, max_length=20)
    icai_membership_no: str | None = Field(default=None, max_length=20)
    icsi_membership_no: str | None = Field(default=None, max_length=20)
    icsi_cop_no: str | None = Field(default=None, max_length=20)
    services_offered: list[Service] = Field(default_factory=list)
    accepting_clients: bool = True
    listed: bool = False

    @field_validator("icai_frn", "icai_membership_no", "icsi_membership_no", "icsi_cop_no", mode="before")
    @classmethod
    def _ids(cls, v: str | None) -> str | None:
        return _clean_id(v)

    @field_validator("city", "state", mode="before")
    @classmethod
    def _text(cls, v: str | None) -> str | None:
        return v.strip() or None if isinstance(v, str) else v


class PracticeProfileOut(BaseModel):
    company_id: uuid.UUID
    kind: PracticeKind
    kind_label: str
    display_name: str
    city: str | None
    state: str | None
    icai_frn: str | None
    icai_membership_no: str | None
    icsi_membership_no: str | None
    icsi_cop_no: str | None
    services_offered: list[str]
    accepting_clients: bool
    listed: bool
    can_be_listed: bool
    verified: bool
    verified_at: datetime | None = None
    # Paused by the platform admin after abuse reports (Phase 4).
    suspended: bool = False
    suspended_reason: str | None = None


class DirectoryEntryOut(BaseModel):
    """What a business sees about a practice: factual fields only, no ratings or fees."""

    company_id: uuid.UUID
    display_name: str
    kind: PracticeKind
    kind_label: str
    city: str | None
    state: str | None
    icai_frn: str | None
    icai_membership_no: str | None
    icsi_membership_no: str | None
    icsi_cop_no: str | None
    services_offered: list[str]
    accepting_clients: bool
    verified: bool


class LookupIn(BaseModel):
    identifier: str = Field(min_length=3, max_length=255)


class InviteIn(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    email: EmailStr = pii_field()
    kind: PracticeKind = "ca"


class AppointmentIn(BaseModel):
    services: list[Service] = Field(min_length=1)
    include_banking: bool = False
    practice_company_id: uuid.UUID | None = None
    invite: InviteIn | None = None
    message: str | None = Field(default=None, max_length=1000)
    # Phase 3: add services to this live engagement (its practice accepts, as for a new one).
    amends_engagement_id: uuid.UUID | None = None

    @field_validator("services")
    @classmethod
    def _distinct(cls, v: list[str]) -> list[str]:
        return list(dict.fromkeys(v))


class AppointmentOut(BaseModel):
    """A business's own request to appoint a practice."""

    id: uuid.UUID
    reference: str
    flow: str
    amends: bool = False
    firm_name: str
    firm_kind: str
    firm_invited: bool
    services: list[str]
    include_banking: bool
    status: str
    stage: str | None
    requested_by: str | None
    sent_at: datetime
    expires_at: datetime
    decided_reason: str | None = None


class IncomingRequestOut(BaseModel):
    """A business's request waiting in a practice's Requests inbox (after the owner consented)."""

    id: uuid.UUID
    reference: str
    business_name: str
    # True when it adds services to a client you already serve.
    amends: bool = False
    services: list[str]
    include_banking: bool
    access: list[str]
    message: str | None
    consented_by: str | None
    consented_at: datetime | None
    consent_reference: str | None
    received_at: datetime
    expires_at: datetime


class DecisionReasonIn(BaseModel):
    reason: str | None = Field(default=None, max_length=500)


class PracticeInvitePreviewOut(BaseModel):
    state: Literal["open", "claimed", "closed", "link_expired"]
    business_name: str
    services: list[str]
    invited_email: str = pii_field()  # masked
    invited_kind: PracticeKind


class PracticeInviteResultOut(BaseModel):
    business_name: str
    reference: str


class AdminPracticeOut(PracticeProfileOut):
    partners: list[str] = Field(default_factory=list)
    open_reports: int = 0


class SuspendIn(BaseModel):
    suspended: bool = True
    reason: str | None = Field(default=None, max_length=500)


# --- Phase 4: "I was not expecting this" -----------------------------------------------


class AbuseReportIn(BaseModel):
    token: str = Field(min_length=10, max_length=200)
    reason: str | None = Field(default=None, max_length=1000)


class AbuseReportOut(BaseModel):
    id: uuid.UUID
    created: datetime
    firm_company_id: uuid.UUID
    firm_name: str
    reporter: str = pii_field()  # masked
    reason: str | None = None
    request_reference: str | None = None
    resolution: str | None = None
    resolution_note: str | None = None
    resolved_at: datetime | None = None


class AbuseResolveIn(BaseModel):
    action: Literal["dismiss", "suspend"]
    note: str | None = Field(default=None, max_length=500)


class VerifyIn(BaseModel):
    verified: bool = True


# --- Phase 3: changing a live engagement (plan §6.7) ------------------------------------


class AdvisorChangeIn(BaseModel):
    """The owner narrows a live engagement: fewer services, bank statements off, or an end
    date. Adding a service goes through a new request the practice accepts."""

    services: list[Service] = Field(min_length=1)
    include_banking: bool = False
    # Only applied when sent; null removes the end date.
    ends_on: date | None = None


class ResignIn(BaseModel):
    reason: str = Field(min_length=3, max_length=500)
