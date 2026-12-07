"""Organisations, sign-up, team and advisors (docs/CA_CS_CLIENT_ONBOARDING_PLAN.md section 12)."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator

from app.core.sensitivity import pii_field
from app.schemas.practice import Constitution, Service, clean_tax_ids

OrgType = Literal["business", "ca", "cs", "ca_cs"]


class AccessProfileOut(BaseModel):
    key: str
    label: str
    description: str


class OrganisationOut(BaseModel):
    company_id: uuid.UUID
    name: str
    org_type: OrgType
    is_practice: bool
    # The signed-in user's profile here; None for an advisor visiting through a grant.
    my_profile: str | None = None
    is_admin: bool = False
    acting_as_advisor: bool = False
    is_platform_admin: bool = False
    profiles: list[AccessProfileOut] = Field(default_factory=list)
    signup_open: bool = True


class SignupIn(BaseModel):
    org_type: OrgType
    org_name: str = Field(min_length=2, max_length=140)
    first_name: str = Field(min_length=1, max_length=140)
    last_name: str | None = Field(default=None, max_length=140)
    email: EmailStr = pii_field()
    password: str = Field(min_length=8, max_length=128)
    # Business only: what to set up on day one.
    constitution: Constitution = "company"
    gstin: str | None = Field(default=None, max_length=15)
    pan: str | None = pii_field(default=None, max_length=10)
    services: list[Service] = Field(default_factory=lambda: ["books", "gst"])
    # Where the business's data comes from; "none" = starting fresh (no migration).
    source_system: str | None = Field(default=None, max_length=40)
    signup_code: str | None = Field(default=None, max_length=100)
    # A practice's emailed consent link (docs/CA_CS_ADVISOR_CONSENT_PLAN.md §6.5). Lets the
    # owner it was sent to create their business without a sign-up code, and proves the email.
    consent_token: str | None = Field(default=None, max_length=200)
    # The link a business emailed to a practice not yet on OptiERP (plan §6.6): lets the invited
    # address create its practice without a sign-up code, and claims the request.
    practice_invite_token: str | None = Field(default=None, max_length=200)

    @field_validator("gstin", "pan", mode="before")
    @classmethod
    def _upper(cls, v: str | None) -> str | None:
        return v.strip().upper() if isinstance(v, str) and v.strip() else None

    @model_validator(mode="after")
    def _tax_ids(self) -> "SignupIn":
        if self.org_type == "business":
            self.gstin, self.pan = clean_tax_ids(self.gstin, self.pan)
        return self


class SignupOptions(BaseModel):
    open: bool
    code_required: bool


class TeamMemberOut(BaseModel):
    user_id: uuid.UUID
    full_name: str
    email: str = pii_field()
    profile: str | None
    is_active: bool
    is_me: bool
    assigned_clients: int = 0
    # Added by an emailed invitation and not accepted yet: "pending", or "expired" (Phase 4).
    invite_status: str | None = None
    # On add: whether the invitation email went out (None when a password was set instead).
    invite_sent: bool | None = None


class TeamMemberIn(BaseModel):
    first_name: str = Field(min_length=1, max_length=140)
    last_name: str | None = Field(default=None, max_length=140)
    email: EmailStr = pii_field()
    # Leave out to email an invitation: the member chooses their own password from the link.
    # Or a temporary password the admin passes on; the member changes it after signing in.
    password: str | None = Field(default=None, min_length=8, max_length=128)
    profile: str


class TeamMemberUpdate(BaseModel):
    profile: str


class PasswordResetOut(BaseModel):
    email: str = pii_field()
    temporary_password: str


class ConnectionCodeIn(BaseModel):
    services: list[Service] = Field(min_length=1)
    client_name: str | None = Field(default=None, max_length=140)
    message: str | None = Field(default=None, max_length=1000)


class ConnectionCodeOut(BaseModel):
    code: str
    expires_at: datetime | None = None
    scope: str
    summary: str


class AdvisorPreviewIn(BaseModel):
    code: str = Field(min_length=1, max_length=64)


class AdvisorPreviewOut(BaseModel):
    firm_name: str | None
    scope: str
    summary: list[str]
    message: str | None = None


class AdvisorOut(BaseModel):
    engagement_id: uuid.UUID
    firm_name: str | None
    scope: str
    status: str
    summary: list[str]
    people: list[str]
    since: datetime | None = None
    # The services consented to; for a grant made before consent records (or by code),
    # the services its scope covers, with services_recorded false.
    services: list[str] = Field(default_factory=list)
    services_recorded: bool = False
    consent_reference: str | None = None
    firm_company_id: uuid.UUID | None = None
    include_banking: bool = False
    ends_on: date | None = None


class AdvisorEndIn(BaseModel):
    reason: str = Field(default="Ended by the business", min_length=1, max_length=500)


class ClientTeamIn(BaseModel):
    user_ids: list[uuid.UUID]


class ClientTeamMemberOut(BaseModel):
    user_id: uuid.UUID
    full_name: str
    email: str = pii_field()
    profile: str | None
    assigned: bool
