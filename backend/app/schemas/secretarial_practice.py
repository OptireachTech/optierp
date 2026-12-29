"""Schemas for Phase 6 — tasks, checklists, maker–checker, ownership transfer.

Split into its own module rather than added to ``schemas.secretarial`` for the same
reason the models were: that file is already the delegation + entity + register
surface, and Phase 6 is a distinct concern that happens to share a prefix.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field

from app.core.field_masking import MaskedAs
from app.core.sensitivity import pii_field, restricted_field
from app.schemas.common import DocumentMeta

TaskStatus = Literal["open", "in_progress", "blocked", "done", "cancelled"]
TaskPriority = Literal["low", "normal", "high", "urgent"]
ApprovalAction = Literal[
    "ctc.issue",
    "filing.record",
    "compliance.waive",
    "transfer.revert",
    "capital.approve",
    "entity.transfer_ownership",
]
ApprovalStatus = Literal["pending", "approved", "used", "rejected", "withdrawn"]


# --- Tasks -------------------------------------------------------------------------


class TaskCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str | None = None
    # Nullable on purpose: plenty of real practice work spans entities or precedes
    # one existing, and the board has to be usable before any entity is set up.
    entity_id: uuid.UUID | None = None
    item_id: uuid.UUID | None = None
    task_type: str | None = Field(default=None, max_length=60)
    priority: TaskPriority = "normal"
    assigned_to_user_id: uuid.UUID | None = None
    due_on: date | None = None
    # A code from data/seeds/secretarial_task_templates.json. Its items are *copied*
    # in, so editing this task's checklist later never rewrites the template or any
    # past task that used it.
    template_code: str | None = None


class TaskUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = None
    status: TaskStatus | None = None
    priority: TaskPriority | None = None
    assigned_to_user_id: uuid.UUID | None = None
    due_on: date | None = None
    blocked_reason: str | None = None
    notes: str | None = None


class ChecklistItemOut(DocumentMeta):
    task_id: uuid.UUID
    seq: int
    label: str
    statutory_note: str | None
    is_done: bool
    done_at: datetime | None
    done_by: uuid.UUID | None


class ChecklistItemIn(BaseModel):
    label: str = Field(min_length=1, max_length=300)


class ChecklistTickIn(BaseModel):
    is_done: bool = True


class TaskResponse(DocumentMeta):
    entity_id: uuid.UUID | None
    entity_name: str | None
    item_id: uuid.UUID | None
    title: str
    description: str | None
    task_type: str | None
    status: str
    priority: str
    assigned_to_user_id: uuid.UUID | None
    due_on: date | None
    started_on: date | None
    completed_on: date | None
    blocked_reason: str | None
    notes: str | None
    # Filled by the router from one grouped query, not a per-row join.
    checklist_done: int = 0
    checklist_total: int = 0


class TaskTemplateOut(BaseModel):
    code: str
    title: str
    matches_rule_codes: list[str] = Field(default_factory=list)
    item_count: int


# --- Maker–checker -----------------------------------------------------------------


class ApprovalResponse(DocumentMeta):
    action: str
    doctype: str
    document_id: uuid.UUID
    entity_id: uuid.UUID | None
    status: str
    requested_by: uuid.UUID | None
    requested_reason: str | None
    decided_by: uuid.UUID | None
    decided_at: datetime | None
    decision_note: str | None
    summary: str | None


class ApprovalDecisionIn(BaseModel):
    approve: bool
    # Mandatory on a rejection, checked in the service: the maker has to know what
    # to change, and "rejected" with no note is a message nobody can act on.
    decision_note: str | None = None


class ApprovalSettingsIn(BaseModel):
    """Which actions need a second signature. Empty means none, which is the
    default — a sole practitioner forced to find a second approver could never
    issue a CTC."""

    require_approval_for: list[ApprovalAction] = Field(default_factory=list)


# --- Ownership transfer ------------------------------------------------------------


class TransferOfferCreate(BaseModel):
    """The firm's offer to hand a managed client's records to their own account (plan §2.2).

    Nothing moves when this is submitted. The firm receives a one-time code and gives it
    to the client, whose account has to present it -- so the firm cannot push records, or
    an engagement for its own staff, into an account that never asked for them.

    ``keep_access`` decides what the firm holds afterwards: an ordinary engagement the
    client can suspend or end, or nothing. Nothing is a legitimate answer -- a client
    changing advisers is entitled to a clean hand-off.
    """

    keep_access: bool = True
    financial_access: Literal["none", "derived_only", "reports_read", "ledger_read"] = "none"
    grant_to_user_ids: list[uuid.UUID] = Field(default_factory=list)
    # Typing the entity's name back is the confirmation step. Accepting the offer rewrites
    # ownership of every record the entity has, and although the firm can withdraw an
    # unaccepted offer, an accepted one cannot be undone from this side.
    confirm_entity_name: str = Field(min_length=1)
    message: str | None = Field(default=None, max_length=1000)
    expires_in_days: int | None = Field(default=None, ge=1, le=60)


class TransferOfferResponse(DocumentMeta):
    from_company_id: uuid.UUID
    from_name: str | None = None
    entity_id: uuid.UUID
    entity_name: str | None = None
    keep_access: bool
    financial_access: str
    expires_at: datetime
    status: str
    accepted_at: datetime | None = None
    accepted_by_company_id: uuid.UUID | None = None
    message: str | None = None
    result: dict[str, Any] | None = None


class TransferOfferIssued(TransferOfferResponse):
    """Returned once, at creation. Only the code's hash is stored, so this is the single
    moment it can be read -- lose it and the firm withdraws the offer and issues another."""

    code: str


class TransferCodeIn(BaseModel):
    code: str = Field(min_length=1, max_length=64)


class TransferOfferPreview(BaseModel):
    """What accepting would bring in and what the firm would keep, shown *before* anything
    is committed. Same reasoning as the engagement preview: consent has to be informed by a
    sentence the client can read, not an enum."""

    from_name: str | None
    entity_name: str | None
    expires_at: datetime
    message: str | None
    counts: dict[str, int]
    firm_keeps_access: bool
    access_summary: str
    # Set when accepting cannot currently succeed (e.g. the account already holds an entity
    # with the same registration number). Shown, not thrown, so the client can fix it first.
    warning: str | None = None


class TransferAcceptOut(BaseModel):
    entity_id: uuid.UUID
    entity_name: str | None
    from_company_id: uuid.UUID
    engagement_id: uuid.UUID | None
    moved: dict[str, int]
    persons_copied: int
    persons_reused: int
    attachments: int
    message: str


# --- MCA import --------------------------------------------------------------------

McaSnapshotKind = Literal["company_master", "director_data"]


class McaImportIn(BaseModel):
    """A base64 .xlsx or .csv. Base64 in a JSON body rather than multipart because
    that is what every other import surface in this codebase already takes, and one
    upload convention beats two."""

    kind: McaSnapshotKind
    content_base64: str = Field(min_length=1)
    file_name: str | None = Field(default=None, max_length=255)
    # Set when the file is about one entity. A Director Data export names many, so
    # it belongs to the tenant rather than to any one of them.
    entity_id: uuid.UUID | None = None
    din: str | None = restricted_field(default=None, max_length=12)
    note: str | None = None


class McaManualCompanyIn(BaseModel):
    """Details read off the MCA portal by a human. The path that always works, and
    the reason nothing in this module blocks on an external service."""

    entity_id: uuid.UUID | None = None
    cin: str | None = Field(default=None, max_length=21)
    entity_name: str | None = Field(default=None, max_length=200)
    incorporated_on: date | None = None
    registered_office: str | None = None
    email: str | None = pii_field(default=None, max_length=140)
    entity_class: str | None = Field(default=None, max_length=60)
    status: str | None = Field(default=None, max_length=60)
    note: str | None = None


class McaApplyCompanyIn(BaseModel):
    entity_id: uuid.UUID
    # Off by default: a firm's own carefully typed registered office beats whatever
    # the portal last said, and the call reports what it skipped.
    overwrite: bool = False


class McaApplyDirectorsIn(BaseModel):
    # Set to apply every row to one entity regardless of the CIN on it — the case
    # where a firm exported one company's directors and the CIN column is missing.
    entity_id: uuid.UUID | None = None
    create_missing_people: bool = True


class McaRowKeys(BaseModel):
    """The personal keys of a captured MCA row (``app/services/secretarial/mca.py``): a Company
    Master row carries the company's email, a Director Data row the director's DIN."""

    email: str | None = pii_field(default=None)
    din: str | None = restricted_field(default=None)


class McaSnapshotOut(DocumentMeta):
    entity_id: uuid.UUID | None
    kind: str
    source: str
    cin: str | None
    din: str | None = restricted_field(default=None)
    row_count: int
    file_name: str | None
    note: str | None
    captured_at: datetime
    # What separates "we have this" from "we have acted on this".
    applied_at: datetime | None
    applied_by: uuid.UUID | None
    # Filled only by the single-snapshot route; a list of captures does not need
    # every row of every file.
    rows: Annotated[list[dict[str, Any]], MaskedAs(McaRowKeys)] = Field(default_factory=list)


# --- Client portal -------------------------------------------------------------------


class ClientPortalInviteIn(BaseModel):
    entity_id: uuid.UUID
    email: str = pii_field(min_length=3, max_length=140)
    full_name: str | None = Field(default=None, max_length=200)
    # Display only. It confers nothing — every portal user sees exactly the same
    # read-only view, and a label that looked like a permission would be a lie.
    role_label: str | None = Field(default=None, max_length=100)
    notes: str | None = None


class ClientPortalUserOut(DocumentMeta):
    entity_id: uuid.UUID
    email: str = pii_field()
    full_name: str | None
    role_label: str | None
    is_active: bool
    invited_at: datetime | None
    last_seen_at: datetime | None
    revoked_at: datetime | None
    notes: str | None


class ClientPortalInviteOut(BaseModel):
    """The only response carrying the link. Stored hashed, so this is the one chance
    to copy it."""

    user: ClientPortalUserOut
    link: str
