"""Phase 6 — tasks with checklists, maker–checker approvals.

Two ideas, three tables.

**Tasks** are the unit of work a firm assigns, as distinct from a compliance item,
which is an *obligation* that exists whether or not anyone is working on it. Keeping
them separate is the point: cancelling work must never make a statutory deadline
disappear, and an obligation nobody has picked up has to stay visible. So a task
points at an item (``SET NULL``, because the work still happened even if the
calendar row is later regenerated away) and the calendar stays the system of record.
A partial unique index makes "start work on this obligation" idempotent.

Checklist items hang off the task rather than off a template, because the useful
ones are per-instance. Templates live in
``data/seeds/secretarial_task_templates.json`` and are copied in at creation, which
is what lets a firm strike a step off one client's AGM without editing every AGM
checklist it has ever produced.

**Approvals** gate the handful of actions where a mistake leaves the building —
certifying a copy, recording a filing, waiving an obligation, reversing a transfer.
Keyed on (action, doctype, document_id) rather than on a document state, because the
same document can need a checker for one action and not another: a CTC needs one to
be issued and none to be listed. A partial unique index allows one live request per
target action, so two checkers can never approve the same thing and leave nobody
able to say which decision counted.

``secretarial_settings.require_approval_for`` turns it on, and is empty by default.
Forcing a second signature on a sole practitioner would mean they could never issue
a CTC, and a control that has to be worked around is worse than no control.

Revision ID: 0110_practice_tasks_approvals
Revises: 0109_delegation_scope
Create Date: 2026-09-23
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision: str = "0110_practice_tasks_approvals"
down_revision: Union[str, None] = "0109_delegation_scope"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_SCOPED = "company_id = NULLIF(current_setting('app.company_id', true), '')::uuid"

_TABLES = ("secretarial_tasks", "secretarial_task_checklist_items", "secretarial_approvals")


def _document_columns() -> list[sa.Column]:
    return [
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("creation", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("modified", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("docstatus", sa.SmallInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("owner", UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("modified_by", UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        sa.Column(
            "company_id",
            UUID(as_uuid=True),
            sa.ForeignKey("companies.id", ondelete="CASCADE"),
            nullable=False,
        ),
    ]


def upgrade() -> None:
    op.create_table(
        "secretarial_tasks",
        *_document_columns(),
        sa.Column(
            "entity_id",
            UUID(as_uuid=True),
            sa.ForeignKey("secretarial_entities.id", ondelete="CASCADE"),
            nullable=True,
        ),
        # SET NULL, not CASCADE: if a calendar row is regenerated away, the work
        # that was done on it still happened — and a firm still wants to bill for it.
        sa.Column(
            "item_id",
            UUID(as_uuid=True),
            sa.ForeignKey("secretarial_compliance_items.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("task_type", sa.String(60), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default=sa.text("'open'")),
        sa.Column("priority", sa.String(10), nullable=False, server_default=sa.text("'normal'")),
        sa.Column(
            "assigned_to_user_id",
            UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("due_on", sa.Date(), nullable=True),
        sa.Column("started_on", sa.Date(), nullable=True),
        sa.Column("completed_on", sa.Date(), nullable=True),
        sa.Column("blocked_reason", sa.Text(), nullable=True),
        sa.Column("entity_name", sa.String(200), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "status IN ('open', 'in_progress', 'blocked', 'done', 'cancelled')",
            name="ck_secretarial_task_status",
        ),
        sa.CheckConstraint(
            "priority IN ('low', 'normal', 'high', 'urgent')", name="ck_secretarial_task_priority"
        ),
        # A blocked task with no reason reads the same as one nobody has looked at,
        # which is the exact failure the state exists to prevent.
        sa.CheckConstraint(
            "status <> 'blocked' OR blocked_reason IS NOT NULL",
            name="ck_secretarial_task_blocked_reason",
        ),
    )
    op.create_index("ix_secretarial_tasks_company_id", "secretarial_tasks", ["company_id"])
    op.create_index("ix_secretarial_tasks_board", "secretarial_tasks", ["company_id", "status", "due_on"])
    op.create_index(
        "ix_secretarial_tasks_assignee", "secretarial_tasks", ["assigned_to_user_id", "status"]
    )
    op.create_index("ix_secretarial_tasks_entity", "secretarial_tasks", ["entity_id", "status"])
    op.create_index(
        "uq_secretarial_task_item",
        "secretarial_tasks",
        ["item_id"],
        unique=True,
        postgresql_where=sa.text("item_id IS NOT NULL AND status <> 'cancelled'"),
    )

    op.create_table(
        "secretarial_task_checklist_items",
        *_document_columns(),
        sa.Column(
            "task_id",
            UUID(as_uuid=True),
            sa.ForeignKey("secretarial_tasks.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("label", sa.String(300), nullable=False),
        sa.Column("statutory_note", sa.Text(), nullable=True),
        sa.Column("is_done", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("done_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column(
            "done_by", UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
        ),
        sa.UniqueConstraint("task_id", "seq", name="uq_secretarial_checklist_seq"),
    )
    op.create_index(
        "ix_secretarial_task_checklist_items_company_id",
        "secretarial_task_checklist_items",
        ["company_id"],
    )
    op.create_index(
        "ix_secretarial_checklist_task", "secretarial_task_checklist_items", ["task_id", "seq"]
    )

    op.create_table(
        "secretarial_approvals",
        *_document_columns(),
        sa.Column("action", sa.String(60), nullable=False),
        sa.Column("doctype", sa.String(80), nullable=False),
        sa.Column("document_id", UUID(as_uuid=True), nullable=False),
        sa.Column(
            "entity_id",
            UUID(as_uuid=True),
            sa.ForeignKey("secretarial_entities.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("status", sa.String(20), nullable=False, server_default=sa.text("'pending'")),
        sa.Column(
            "requested_by",
            UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("requested_reason", sa.Text(), nullable=True),
        sa.Column(
            "decided_by",
            UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("decided_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("decision_note", sa.Text(), nullable=True),
        sa.Column("payload", JSONB(), nullable=True),
        sa.Column("summary", sa.String(300), nullable=True),
        sa.CheckConstraint(
            "status IN ('pending', 'approved', 'rejected', 'withdrawn')",
            name="ck_secretarial_approval_status",
        ),
        # A rejection with no note is a message nobody can act on.
        sa.CheckConstraint(
            "status <> 'rejected' OR decision_note IS NOT NULL",
            name="ck_secretarial_approval_reject_note",
        ),
        # A decided request must say who decided it, or the second signature is
        # unattributable and the control proves nothing.
        sa.CheckConstraint(
            "status NOT IN ('approved', 'rejected') OR decided_by IS NOT NULL",
            name="ck_secretarial_approval_decider",
        ),
    )
    op.create_index("ix_secretarial_approvals_company_id", "secretarial_approvals", ["company_id"])
    op.create_index(
        "ix_secretarial_approvals_pending", "secretarial_approvals", ["company_id", "status", "creation"]
    )
    op.create_index(
        "ix_secretarial_approvals_target", "secretarial_approvals", ["doctype", "document_id"]
    )
    op.create_index(
        "uq_secretarial_approval_live",
        "secretarial_approvals",
        ["doctype", "document_id", "action"],
        unique=True,
        postgresql_where=sa.text("status = 'pending'"),
    )

    for table in _TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY company_isolation ON {table} USING ({_SCOPED})")

    op.add_column("secretarial_settings", sa.Column("require_approval_for", JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("secretarial_settings", "require_approval_for")
    for table in reversed(_TABLES):
        op.execute(f"DROP POLICY IF EXISTS company_isolation ON {table}")
    op.drop_table("secretarial_approvals")
    op.drop_table("secretarial_task_checklist_items")
    op.drop_table("secretarial_tasks")
