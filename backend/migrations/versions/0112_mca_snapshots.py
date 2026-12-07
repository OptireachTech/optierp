"""MCA snapshots — what a source said, and when.

Plan §11 cuts captcha-relay scraping outright: fragile, ToS-sensitive, and **no
core flow may depend on MCA availability**. What is left is the part a practice
actually needs, which is not a live connection but an end to re-typing the same
forty companies out of a spreadsheet.

The table records a *capture*, not "the MCA record". MCA master data goes stale,
disagrees with a register somebody maintains by hand, and is occasionally wrong, so
applying a snapshot to the real records is a separate, deliberate step and
``applied_at`` is what separates "we have this" from "we have acted on this". A
firm can keep the capture and disagree with it, which is the honest arrangement and
the one an inspection can follow.

Append-only in intent, like ``secretarial_ctcs`` and the portal event log: a
correction is a fresh capture, because "the portal said something different in
August" is a fact, not an error to be edited away.

Revision ID: 0112_mca_snapshots
Revises: 0111_filing_due_and_event
Create Date: 2026-09-23
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision: str = "0112_mca_snapshots"
down_revision: Union[str, None] = "0111_filing_due_and_event"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_SCOPED = "company_id = NULLIF(current_setting('app.company_id', true), '')::uuid"


def upgrade() -> None:
    op.create_table(
        "secretarial_mca_snapshots",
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
        # Nullable: a Director Data export names many companies at once and belongs
        # to the tenant rather than to any one of them.
        sa.Column(
            "entity_id",
            UUID(as_uuid=True),
            sa.ForeignKey("secretarial_entities.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("kind", sa.String(30), nullable=False),
        sa.Column("source", sa.String(20), nullable=False),
        sa.Column("cin", sa.String(21), nullable=True),
        sa.Column("din", sa.String(8), nullable=True),
        sa.Column("payload", JSONB(), nullable=True),
        sa.Column("row_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("file_name", sa.String(255), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("captured_at", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.Column("applied_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column(
            "applied_by", UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
        ),
        sa.CheckConstraint(
            "kind IN ('company_master', 'director_data')", name="ck_secretarial_mca_snapshot_kind"
        ),
        # 'provider' is the seam a licensed data source drops into later. Allowed
        # from the start so adding one is configuration rather than a migration.
        sa.CheckConstraint(
            "source IN ('manual', 'excel', 'provider')", name="ck_secretarial_mca_snapshot_source"
        ),
        # A capture with nothing in it is a row that can only mislead.
        sa.CheckConstraint("applied_at IS NULL OR row_count > 0", name="ck_secretarial_mca_snapshot_applied"),
    )
    op.create_index("ix_secretarial_mca_snapshots_company_id", "secretarial_mca_snapshots", ["company_id"])
    op.create_index(
        "ix_secretarial_mca_snapshots_entity",
        "secretarial_mca_snapshots",
        ["entity_id", "kind", "captured_at"],
    )
    op.create_index(
        "ix_secretarial_mca_snapshots_cin", "secretarial_mca_snapshots", ["company_id", "cin"]
    )
    op.execute("ALTER TABLE secretarial_mca_snapshots ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE secretarial_mca_snapshots FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY company_isolation ON secretarial_mca_snapshots USING ({_SCOPED})")


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS company_isolation ON secretarial_mca_snapshots")
    op.drop_table("secretarial_mca_snapshots")
