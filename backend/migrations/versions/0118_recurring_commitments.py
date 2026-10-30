"""Recurring commitments: fixed payments (salary, rent, loan instalments) for the cash forecast.

Nothing in the ledger says a salary or an instalment is coming, so the 13-week cash forecast could not
include them. This master records each one with its amount, frequency and dates.

Revision ID: 0118_recurring_commitments
Revises: 0117_supplier_msme
Create Date: 2026-10-30
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision: str = "0118_recurring_commitments"
down_revision: Union[str, None] = "0117_supplier_msme"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "recurring_commitments",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("creation", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("modified", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("docstatus", sa.SmallInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("owner", UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("modified_by", UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        sa.Column(
            "company_id", UUID(as_uuid=True), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("title", sa.String(140), nullable=False),
        sa.Column("kind", sa.String(30), nullable=False, server_default=sa.text("'Other'")),
        sa.Column("amount", sa.Numeric(21, 6), nullable=False),
        sa.Column("frequency", sa.String(20), nullable=False, server_default=sa.text("'Monthly'")),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=True),
        sa.Column("disabled", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("remarks", sa.Text(), nullable=True),
        sa.UniqueConstraint("company_id", "title", name="uq_recurring_commitment_title"),
    )
    op.create_index("ix_recurring_commitments_company_id", "recurring_commitments", ["company_id"])

    op.execute("ALTER TABLE recurring_commitments ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE recurring_commitments FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY company_isolation ON recurring_commitments "
        "USING (company_id = NULLIF(current_setting('app.company_id', true), '')::uuid)"
    )
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON recurring_commitments TO erp_app")


def downgrade() -> None:
    op.drop_table("recurring_commitments")
