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
    # The roles the preset gives (docs/USER_AND_ACCESS_MANAGEMENT_PLAN.md §5.3): a preset only
    # fills in the Team grid; the roles are what is stored.
    roles: list[str] = Field(default_factory=list)
    admin: bool = False


class AccessRoleOut(BaseModel):
    name: str
    description: str | None = None
    module: str | None = None


class AccessModuleOut(BaseModel):
    """One row of the Team grid: No access / User / Manager."""

    key: str
    label: str
    manager: AccessRoleOut | None = None
    user: AccessRoleOut | None = None
    # Switched off in this company's module settings: still assignable, shown dimmed.
    enabled: bool = True


class AccessOptionsOut(BaseModel):
    # False for a practice: its team gets a profile (partner / staff), not the module grid.
    grid: bool
    owner_role: str
    modules: list[AccessModuleOut] = Field(default_factory=list)
    extra_roles: list[AccessRoleOut] = Field(default_factory=list)
    presets: list[AccessProfileOut] = Field(default_factory=list)


class DoctypeAccessOut(BaseModel):
    doctype: str
    actions: list[str]
    # A document with a draft → submitted → cancelled life (an invoice, an order), not a list
    # or a setting (a customer, an item).
    document: bool = False


class ModuleAccessOut(BaseModel):
    module: str
    label: str
    # none | lookup (reads only the lists its other work picks from) | view | enter | manage | full
    level: str
    doctypes: list[DoctypeAccessOut] = Field(default_factory=list)


class AccessPreviewIn(BaseModel):
    """Roles being chosen for someone, before they are saved (plan §21)."""

    roles: list[str] = Field(default_factory=list, max_length=40)


class RoleEffectOut(BaseModel):
    name: str
    description: str | None = None
    kind: str
    # This company uses its own copy of the role (Setup → Roles).
    customised: bool = False
    # What this role alone allows here, in plain words.
    summary: list[str] = Field(default_factory=list)
    # Everything it allows is already given by the other roles chosen.
    adds_nothing: bool = False


class ModulePreviewOut(ModuleAccessOut):
    # The chosen roles that give anything in this module.
    from_roles: list[str] = Field(default_factory=list)
    # Switched off in this company's module settings.
    enabled: bool = True


class AccessPreviewOut(BaseModel):
    """What a person would be able to do here with ``roles``, worked out exactly as for a
    member (GET /organisation/team/{id}/access), before anything is saved."""

    company_name: str
    owner: bool
    roles: list[RoleEffectOut]
    # Modules the roles open, most access first.
    modules: list[ModulePreviewOut]
    # Labels of the modules they cannot open at all.
    no_access: list[str] = Field(default_factory=list)
    sees_personal_data: list[str] = Field(default_factory=list)
    # Things to know before saving: a role that adds nothing, a role meant for another kind of
    # organisation, a module switched off here.
    warnings: list[str] = Field(default_factory=list)


class MyAccessOut(BaseModel):
    """What the signed-in user can use in the open company (GET /auth/me/access), for the
    launcher, menus, route guard and buttons. The server still checks every request."""

    company_id: uuid.UUID | None
    is_owner: bool
    # module -> none | lookup | view | enter | manage | full
    modules: dict[str, str] = Field(default_factory=dict)
    # doctype -> actions; empty for an owner, who may do everything
    doctypes: dict[str, list[str]] = Field(default_factory=dict)
    # Who to ask for more access: the owners (business) or partners (practice) here.
    owners: list[str] = Field(default_factory=list)
    # Master screens (/m/{slug}) and the doctype each checks, so menus can hide what you cannot read.
    masters: dict[str, str] = Field(default_factory=dict)
    # Areas (selling, buying) where this person sees only the documents they raised (§20).
    own_documents: list[str] = Field(default_factory=list)


class DocumentScopeIn(BaseModel):
    """Own documents only (plan §20): the areas where a member sees only what they raised."""

    areas: list[Literal["selling", "buying"]] = Field(default_factory=list, max_length=2)


class DocumentScopeOut(BaseModel):
    user_id: uuid.UUID
    areas: list[str]


class MemberAccessOut(BaseModel):
    """What a member can do here, worked out from their roles (the "what can they do" view)."""

    user_id: uuid.UUID
    full_name: str
    owner: bool
    roles: list[str]
    modules: list[ModuleAccessOut]
    # Doctypes whose personal fields (phone, email, PAN, bank) this person sees unmasked.
    sees_personal_data: list[str] = Field(default_factory=list)
    # Areas where they see only the documents they raised (plan §20).
    own_documents: list[str] = Field(default_factory=list)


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
    # The person's mobile number, e.g. "98123 45678" or "+91 98123 45678"; stored in E.164. Saved
    # unconfirmed: it signs them in by code only after they confirm it (PUT /me/mobile).
    mobile: str | None = pii_field(default=None, max_length=24)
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
    # The preset whose roles they hold exactly; "custom" when the grid matches none.
    profile: str | None
    # Their roles here that Team manages (projected and delegated roles are not listed).
    roles: list[str] = Field(default_factory=list)
    is_active: bool
    is_me: bool
    assigned_clients: int = 0
    # Added by an emailed invitation and not accepted yet: "pending", or "expired" (Phase 4).
    invite_status: str | None = None
    # On add: whether the invitation email went out (None when a password was set instead).
    invite_sent: bool | None = None
    # Areas where they see only the documents they raised (plan §20).
    own_documents: list[str] = Field(default_factory=list)


class TeamMemberIn(BaseModel):
    first_name: str = Field(min_length=1, max_length=140)
    last_name: str | None = Field(default=None, max_length=140)
    email: EmailStr = pii_field()
    # Leave out to email an invitation: the member chooses their own password from the link.
    # Or a temporary password the admin passes on; the member changes it after signing in.
    password: str | None = Field(default=None, min_length=8, max_length=128)
    # A preset, or the roles from the Team grid (a business only). Exactly one of the two.
    profile: str | None = None
    roles: list[str] | None = Field(default=None, max_length=30)

    @model_validator(mode="after")
    def _one_of(self) -> "TeamMemberIn":
        _check_profile_or_roles(self.profile, self.roles)
        return self


class TeamMemberUpdate(BaseModel):
    profile: str | None = None
    roles: list[str] | None = Field(default=None, max_length=30)

    @model_validator(mode="after")
    def _one_of(self) -> "TeamMemberUpdate":
        _check_profile_or_roles(self.profile, self.roles)
        return self


def _check_profile_or_roles(profile: str | None, roles: list[str] | None) -> None:
    if (profile is None) == (roles is None):
        raise ValueError("Give either a profile or a list of roles")
    if roles is not None and not roles:
        raise ValueError("Choose at least one role")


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


class AdvisorPersonOut(BaseModel):
    name: str
    email: str = pii_field()
    # Set by the practice for each of its people (docs/USER_AND_ACCESS_MANAGEMENT_PLAN.md §8), never
    # beyond what this business granted: view, prepare (drafts, nothing posted) or full.
    access_level: Literal["view", "prepare", "full"]


class AdvisorOut(BaseModel):
    engagement_id: uuid.UUID
    firm_name: str | None
    scope: str
    status: str
    summary: list[str]
    people: list[str]
    team: list[AdvisorPersonOut] = Field(default_factory=list)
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


AccessLevel = Literal["view", "prepare", "full"]


class ClientTeamAssignIn(BaseModel):
    user_id: uuid.UUID
    access_level: AccessLevel


class ClientTeamIn(BaseModel):
    """Who works on a client: ``members`` with a level each (docs/USER_AND_ACCESS_MANAGEMENT_PLAN.md
    §8), or the older ``user_ids``, which keeps each person's level (new ones get the highest
    they may have)."""

    user_ids: list[uuid.UUID] | None = None
    members: list[ClientTeamAssignIn] | None = None

    @model_validator(mode="after")
    def _one_form(self) -> "ClientTeamIn":
        if (self.user_ids is None) == (self.members is None):
            raise ValueError("Send members or user_ids")
        return self

    def levels(self) -> dict[uuid.UUID, str | None]:
        if self.members is not None:
            return {m.user_id: m.access_level for m in self.members}
        return {u: None for u in self.user_ids or []}


class ClientTeamMemberOut(BaseModel):
    user_id: uuid.UUID
    full_name: str
    email: str = pii_field()
    profile: str | None
    assigned: bool
    # The level on this client (the highest allowed when not assigned) and that highest:
    # ``prepare`` for an article, ``full`` for everyone else.
    access_level: AccessLevel = "full"
    max_level: AccessLevel = "full"


# --- customising built-in roles (docs/USER_AND_ACCESS_MANAGEMENT_PLAN.md §6) -----------------


class CustomRoleOut(BaseModel):
    name: str
    description: str | None = None
    kind: str
    module: str | None = None
    level: str | None = None
    customised: bool
    customised_at: datetime | None = None
    # Active members of this company who hold it: who a change affects.
    holders: int = 0
    # Doctypes a release added to the copy since the owner last saved.
    new_count: int = 0


class RoleRowOut(BaseModel):
    doctype: str
    module: str
    # What this doctype offers (submit / cancel / amend on documents, personal data on sensitive).
    actions: list[str]
    default: list[str]
    current: list[str]
    differs: bool
    new: bool = False
    needs_read: list[str] = Field(default_factory=list)
    sensitive: bool = False


class CustomRoleDetailOut(CustomRoleOut):
    note: str | None = None
    summary: list[str] = Field(default_factory=list)
    rows: list[RoleRowOut] = Field(default_factory=list)
    modules: dict[str, str] = Field(default_factory=dict)


class CustomRoleIn(BaseModel):
    # doctype -> actions; a doctype left out has no access.
    grants: dict[str, list[str]] = Field(max_length=300)
    note: str | None = Field(default=None, max_length=1000)

