"""Practice workspace: clients, checklist answers, tie-outs (CA/CS onboarding POC).

docs/CA_CS_CLIENT_ONBOARDING_PLAN.md §11. All three tables belong to the firm's tenant.

Revision ID: 0119_practice_clients
Revises: 0118_recurring_commitments
Create Date: 2026-11-20
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision: str = "0119_practice_clients"
down_revision: Union[str, None] = "0118_recurring_commitments"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLES = ("practice_clients", "practice_checklist_results", "practice_tie_outs")


def _meta() -> list[sa.Column]:
    return [
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("creation", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("modified", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("docstatus", sa.SmallInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("owner", UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("modified_by", UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        sa.Column(
            "company_id", UUID(as_uuid=True), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False
        ),
    ]


def upgrade() -> None:
    op.create_table(
        "practice_clients",
        *_meta(),
        sa.Column("client_name", sa.String(200), nullable=False),
        sa.Column("constitution", sa.String(30), nullable=False, server_default=sa.text("'company'")),
        sa.Column("pan", sa.String(10), nullable=True),
        sa.Column("gstin", sa.String(15), nullable=True),
        sa.Column("cin", sa.String(21), nullable=True),
        sa.Column("services", JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column(
            "books_company_id", UUID(as_uuid=True), sa.ForeignKey("companies.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column(
            "secretarial_entity_id",
            UUID(as_uuid=True),
            sa.ForeignKey("secretarial_entities.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("source_system", sa.String(40), nullable=True),
        sa.Column("cut_off_date", sa.Date(), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default=sa.text("'onboarding'")),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("progress_done", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("progress_total", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.UniqueConstraint("company_id", "client_name", name="uq_practice_client_name"),
    )
    op.create_table(
        "practice_checklist_results",
        *_meta(),
        sa.Column(
            "practice_client_id",
            UUID(as_uuid=True),
            sa.ForeignKey("practice_clients.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("item_key", sa.String(80), nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.UniqueConstraint("practice_client_id", "item_key", name="uq_practice_checklist_item"),
    )
    op.create_table(
        "practice_tie_outs",
        *_meta(),
        sa.Column(
            "practice_client_id",
            UUID(as_uuid=True),
            sa.ForeignKey("practice_clients.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("as_of_date", sa.Date(), nullable=False),
        sa.Column("file_name", sa.String(255), nullable=True),
        sa.Column("summary", JSONB(), nullable=False),
        sa.Column("rows", JSONB(), nullable=False),
    )
    for table in TABLES:
        op.create_index(f"ix_{table}_company_id", table, ["company_id"])
    op.create_index("ix_practice_checklist_results_practice_client_id", "practice_checklist_results",
                    ["practice_client_id"])
    op.create_index("ix_practice_tie_outs_practice_client_id", "practice_tie_outs", ["practice_client_id"])

    for table in TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY company_isolation ON {table} "
            "USING (company_id = NULLIF(current_setting('app.company_id', true), '')::uuid)"
        )
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO erp_app")


def downgrade() -> None:
    for table in reversed(TABLES):
        op.drop_table(table)
