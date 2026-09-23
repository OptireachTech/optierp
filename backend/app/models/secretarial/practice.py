"""Phase 6 — how a practice actually runs: work, checklists, and second signatures.

Three tables, two ideas.

**Tasks** are the unit of work a firm assigns, as distinct from a compliance item,
which is an *obligation* that exists whether or not anyone is working on it. The
distinction matters: an obligation with no task is simply unstarted, and deleting a
task must never make a statutory deadline disappear. So a task points at an item
rather than replacing it, and the calendar stays the system of record for what is
due (plan §7).

Checklist items hang off the task because the useful ones are per-instance — "AOC-4
for Mango Appliances FY25-26, board approval obtained" is a thing to tick, whereas
"AOC-4 needs board approval" is a template. Templates live in
``data/seeds/secretarial_task_templates.json`` and are copied in at creation, which
is what lets a firm edit a checklist on one task without editing every past task
that used the same template.

**Approvals** are maker–checker on the handful of actions where a mistake reaches
outside the building: certifying a copy, recording a filing, waiving an obligation,
reversing a share transfer. The teardown (§18.2) names this as something the
competitor has no evidence of, and it is also the thing an enterprise buyer asks
about first. Modelled as a gate on an *action*, not a document state, because the
same document can need a second signature for one action and not another.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import Date, ForeignKey, Index, Integer, String, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB, TIMESTAMP, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CompanyScopedMixin, DocumentMixin

TASK_STATUSES = ("open", "in_progress", "blocked", "done", "cancelled")
# Closed means "off the board". Kept as a set rather than checked inline so the
# board query and the roster count can never disagree about what counts as open.
TASK_CLOSED_STATUSES = frozenset({"done", "cancelled"})

TASK_PRIORITIES = ("low", "normal", "high", "urgent")

# `used` is an approval that was granted and then relied on. Distinct from
# `approved` (granted, still waiting to be used) so the queue can tell "go ahead"
# from "already done", and distinct from `withdrawn` so the checker's decision
# survives being spent.
APPROVAL_STATUSES = ("pending", "approved", "used", "rejected", "withdrawn")

# The actions that need a second pair of eyes. Each maps to a permission atom the
# checker must hold; the service refuses an approval from the same user who asked
# for it regardless of permissions, which is the part that makes it maker–checker
# rather than merely a second click.
APPROVAL_ACTIONS = (
    "ctc.issue",
    "filing.record",
    "compliance.waive",
    "transfer.revert",
    "capital.approve",
    "entity.transfer_ownership",
)


class SecretarialTask(Base, DocumentMixin, CompanyScopedMixin):
    """A piece of work someone at the firm owns.

    ``entity_id`` is nullable: plenty of real practice work ("collect DSCs for the
    Mehta group") spans entities or precedes one existing. Nullable also keeps the
    task board usable on day one, before any entity is set up.
    """

    __tablename__ = "secretarial_tasks"
    __table_args__ = (
        Index("ix_secretarial_tasks_board", "company_id", "status", "due_on"),
        Index("ix_secretarial_tasks_assignee", "assigned_to_user_id", "status"),
        Index("ix_secretarial_tasks_entity", "entity_id", "status"),
        # One task per compliance item, so "create a task for this obligation" is
        # idempotent and the calendar row can link straight back to its work.
        Index(
            "uq_secretarial_task_item",
            "item_id",
            unique=True,
            postgresql_where=text("item_id IS NOT NULL AND status <> 'cancelled'"),
        ),
    )

    entity_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("secretarial_entities.id", ondelete="CASCADE")
    )
    # The obligation this work is *for*, when there is one. SET NULL rather than
    # CASCADE: if a calendar row is regenerated away the work that was done on it
    # still happened, and a firm still wants to bill for it.
    item_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("secretarial_compliance_items.id", ondelete="SET NULL")
    )

    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    task_type: Mapped[str | None] = mapped_column(String(60))
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default=text("'open'"))
    priority: Mapped[str] = mapped_column(String(10), nullable=False, server_default=text("'normal'"))

    assigned_to_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    due_on: Mapped[date | None] = mapped_column(Date)
    started_on: Mapped[date | None] = mapped_column(Date)
    completed_on: Mapped[date | None] = mapped_column(Date)
    # Why it is stuck. Mandatory on `blocked` (DB CHECK) — a blocked task with no
    # reason is indistinguishable from one nobody has looked at, which is the whole
    # failure mode the state exists to prevent.
    blocked_reason: Mapped[str | None] = mapped_column(Text)

    entity_name: Mapped[str | None] = mapped_column(String(200))
    notes: Mapped[str | None] = mapped_column(Text)


class SecretarialTaskChecklistItem(Base, DocumentMixin, CompanyScopedMixin):
    """One tick-box on a task, copied from a template at creation.

    ``statutory_note`` carries the timing the step is governed by ("within 30 days
    of the board meeting"), which is the part of a checklist that makes it worth
    more than a to-do list — and the part a firm must not have to remember.
    """

    __tablename__ = "secretarial_task_checklist_items"
    __table_args__ = (
        Index("ix_secretarial_checklist_task", "task_id", "seq"),
        UniqueConstraint("task_id", "seq", name="uq_secretarial_checklist_seq"),
    )

    task_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("secretarial_tasks.id", ondelete="CASCADE"), nullable=False
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    label: Mapped[str] = mapped_column(String(300), nullable=False)
    statutory_note: Mapped[str | None] = mapped_column(Text)
    is_done: Mapped[bool] = mapped_column(nullable=False, server_default=text("false"))
    done_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    done_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )


class SecretarialClientPortalUser(Base, DocumentMixin, CompanyScopedMixin):
    """Someone at a client who may look at their own entity's records — and nothing else.

    The gap the teardown names at §18.2: the competitor gives a practice's clients
    only email, so "where do we stand on the AGM?" is a phone call every time. This
    is the smallest thing that answers it honestly.

    Deliberately **not a user account.** A client contact gets no row in ``users``,
    no password, no role, and cannot switch company — the same decision plan §11 made
    for directors, for the same reasons: an account is a support and security burden,
    and the read-only surface here needs none of what an account provides. Access is a
    tokenised magic link, scoped to one entity, expiring.

    Access is also strictly read-only. There is no write path from the portal at all,
    which is what makes it safe to hand out: a client cannot accidentally alter a
    statutory register, and a firm never has to explain that they did.
    """

    __tablename__ = "secretarial_client_portal_users"
    __table_args__ = (
        # One row per (entity, email). Re-inviting the same person updates rather than
        # accumulating, so revoking is exact.
        Index("uq_client_portal_user", "entity_id", "email", unique=True),
        Index("ix_client_portal_users_entity", "entity_id", "is_active"),
    )

    entity_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("secretarial_entities.id", ondelete="CASCADE"), nullable=False
    )
    email: Mapped[str] = mapped_column(String(140), nullable=False)
    full_name: Mapped[str | None] = mapped_column(String(200))
    # What they are to the client — "Director", "Finance Manager". Display only; it
    # confers nothing, because every portal user sees exactly the same read-only view.
    role_label: Mapped[str | None] = mapped_column(String(100))
    is_active: Mapped[bool] = mapped_column(nullable=False, server_default=text("true"))
    invited_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    last_seen_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    notes: Mapped[str | None] = mapped_column(Text)


class SecretarialMcaSnapshot(Base, DocumentMixin, CompanyScopedMixin):
    """What a source said about MCA data, and when. Append-only.

    Deliberately not "the MCA record". Plan §11 cuts scraping outright, so what
    arrives here came from a spreadsheet the user exported or a screen they were
    looking at — and MCA master data goes stale, disagrees with a register somebody
    maintains by hand, and is occasionally wrong. Keeping the capture separate from
    the application of it lets a firm say "this is what the portal showed on 14
    August" instead of silently overwriting their own records, and lets them
    disagree with it on the record.

    ``applied_at`` is what separates "we have this" from "we have acted on this".
    """

    __tablename__ = "secretarial_mca_snapshots"
    __table_args__ = (
        Index("ix_secretarial_mca_snapshots_entity", "entity_id", "kind", "captured_at"),
        Index("ix_secretarial_mca_snapshots_cin", "company_id", "cin"),
    )

    entity_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("secretarial_entities.id", ondelete="CASCADE")
    )
    kind: Mapped[str] = mapped_column(String(30), nullable=False)
    source: Mapped[str] = mapped_column(String(20), nullable=False)
    cin: Mapped[str | None] = mapped_column(String(21))
    din: Mapped[str | None] = mapped_column(String(8))
    payload: Mapped[dict | None] = mapped_column(JSONB)
    row_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    file_name: Mapped[str | None] = mapped_column(String(255))
    note: Mapped[str | None] = mapped_column(Text)
    captured_at: Mapped[datetime] = mapped_column(TIMESTAMP(timezone=True), nullable=False)
    applied_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    applied_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )


class SecretarialApproval(Base, DocumentMixin, CompanyScopedMixin):
    """A request for a second signature on one action, and its outcome.

    Keyed on (action, doctype, document_id) rather than on a document state,
    because the same document can need a checker for one action and not another —
    a CTC needs one to be *issued* and none to be listed.

    Append-only in spirit: a rejected request is not reopened, the maker asks again.
    That keeps "this was approved" and "this was approved on the third attempt"
    distinguishable, which is the sort of thing an inspection asks about.
    """

    __tablename__ = "secretarial_approvals"
    __table_args__ = (
        Index("ix_secretarial_approvals_pending", "company_id", "status", "creation"),
        Index("ix_secretarial_approvals_target", "doctype", "document_id"),
        # At most one request in flight per target action. A second one would let two
        # checkers approve the same thing and leave nobody able to say which counted.
        Index(
            "uq_secretarial_approval_live",
            "doctype",
            "document_id",
            "action",
            unique=True,
            postgresql_where=text("status = 'pending'"),
        ),
    )

    action: Mapped[str] = mapped_column(String(60), nullable=False)
    doctype: Mapped[str] = mapped_column(String(80), nullable=False)
    document_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    entity_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("secretarial_entities.id", ondelete="CASCADE")
    )

    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default=text("'pending'"))
    requested_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    requested_reason: Mapped[str | None] = mapped_column(Text)
    decided_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    decided_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    decision_note: Mapped[str | None] = mapped_column(Text)

    # What the maker was asking to do, kept so the checker sees the actual request
    # rather than having to reconstruct it, and so the action can be replayed on
    # approval without the maker having to come back and press the button again.
    payload: Mapped[dict | None] = mapped_column(JSONB)
    # Denormalised for the queue, which spans doctypes and must render without a
    # join per row into a table it cannot know the name of at query time.
    summary: Mapped[str | None] = mapped_column(String(300))
