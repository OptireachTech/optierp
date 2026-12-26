"""AOC-4: the Schedule III figures of an entity for a year (workbench plan 2.3).

For a company whose books are kept here, the figures are read from the ledger; this table keeps the
Schedule III head a person chose for an account. For any other company it keeps the figures uploaded,
for the year and the preceding year, with the file name.

The table hangs off the entity, so it is in the hand-over closure and takes 0115's move policy pair
(``REHOME_ADDED``, as 0146 does).

Revision ID: 0149_aoc4_statements
Revises: 0148_demat_transfers
Create Date: 2026-12-25
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0149_aoc4_statements"
down_revision: Union[str, None] = "0148_demat_transfers"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_COMPANY = "USING (company_id = NULLIF(current_setting('app.company_id', true), '')::uuid)"
_UUID = postgresql.UUID(as_uuid=True)
_TS = postgresql.TIMESTAMP(timezone=True)
_TABLE = "secretarial_aoc4_statements"
_CURRENT = "NULLIF(current_setting('app.company_id', true), '')::uuid"
_DEST = "NULLIF(current_setting('app.transfer_to', true), '')::uuid"

# A literal on purpose, like 0115's REHOME_TABLES: a migration must not import application code.
REHOME_ADDED = [_TABLE]


def upgrade() -> None:
    op.create_table(
        _TABLE,
        sa.Column("id", _UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("creation", _TS, nullable=False, server_default=sa.func.now()),
        sa.Column("modified", _TS, nullable=False, server_default=sa.func.now()),
        sa.Column("docstatus", sa.SmallInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("owner", _UUID, sa.ForeignKey("users.id")),
        sa.Column("modified_by", _UUID, sa.ForeignKey("users.id")),
        sa.Column("company_id", _UUID, sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("entity_id", _UUID, sa.ForeignKey("secretarial_entities.id", ondelete="CASCADE"), nullable=False),
        sa.Column("fy", sa.String(9), nullable=False),
        sa.Column("account_heads", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("figures", postgresql.JSONB(), nullable=True),
        sa.Column("figures_previous", postgresql.JSONB(), nullable=True),
        sa.Column("file_name", sa.String(255), nullable=True),
        sa.Column("uploaded_at", _TS, nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.UniqueConstraint("entity_id", "fy", name="uq_secretarial_aoc4_statement_period"),
    )
    op.create_index("ix_secretarial_aoc4_statements_company_id", _TABLE, ["company_id"])
    op.execute(f"ALTER TABLE {_TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {_TABLE} FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY company_isolation ON {_TABLE} {_COMPANY}")
    op.execute(f"CREATE POLICY entity_transfer_in ON {_TABLE} FOR SELECT USING (company_id = {_DEST})")
    op.execute(
        f"CREATE POLICY entity_transfer_out ON {_TABLE} FOR UPDATE "
        f"USING (company_id = {_CURRENT}) WITH CHECK (company_id = {_DEST})"
    )


def downgrade() -> None:
    op.execute(f"DROP POLICY IF EXISTS entity_transfer_out ON {_TABLE}")
    op.execute(f"DROP POLICY IF EXISTS entity_transfer_in ON {_TABLE}")
    op.execute(f"ALTER TABLE {_TABLE} NO FORCE ROW LEVEL SECURITY")
    op.execute(f"DROP POLICY IF EXISTS company_isolation ON {_TABLE}")
    op.drop_table(_TABLE)
