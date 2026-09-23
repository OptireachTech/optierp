"""Schemas for Phase 6 — tasks, checklists, maker–checker, ownership transfer.

Split into its own module rather than added to ``schemas.secretarial`` for the same
reason the models were: that file is already the delegation + entity + register
surface, and Phase 6 is a distinct concern that happens to share a prefix.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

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


class OwnershipTransferIn(BaseModel):
    """Promote a managed client to a delegated one (plan §2.2).

    ``keep_access`` converts the firm's ownership into an ordinary engagement.
    Setting it false is a clean hand-off — the firm keeps nothing, which is what a
    client changing advisers wants and what the firm should not be able to prevent.
    """

    to_company_id: uuid.UUID
    keep_access: bool = True
    financial_access: Literal["none", "derived_only", "reports_read", "ledger_read"] = "none"
    grant_to_user_ids: list[uuid.UUID] = Field(default_factory=list)
    # Typing the entity's name back is the confirmation step. This operation rewrites
    # company_id across every secretarial table for one entity and there is no undo
    # short of running it back the other way, so a misclick must not be enough.
    confirm_entity_name: str = Field(min_length=1)


class OwnershipTransferOut(BaseModel):
    entity_id: uuid.UUID
    entity_name: str
    from_company_id: uuid.UUID
    to_company_id: uuid.UUID
    engagement_id: uuid.UUID | None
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
    rows: list[dict[str, Any]] = Field(default_factory=list)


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
