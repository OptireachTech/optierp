"""Draft circulations that invite comments, and the directors' comments.

Revision ID: 0139_circulation_comments
Revises: 0138_capital_increase_event
Create Date: 2026-12-24
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0139_circulation_comments"
down_revision: Union[str, None] = "0138_capital_increase_event"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_COMPANY = "USING (company_id = NULLIF(current_setting('app.company_id', true), '')::uuid)"
_UUID = postgresql.UUID(as_uuid=True)
_TS = postgresql.TIMESTAMP(timezone=True)
_TABLE = "secretarial_circulation_comments"


def upgrade() -> None:
    op.add_column(
        "secretarial_circulations",
        sa.Column("invites_comments", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.create_table(
        _TABLE,
        sa.Column("id", _UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("creation", _TS, nullable=False, server_default=sa.func.now()),
        sa.Column("modified", _TS, nullable=False, server_default=sa.func.now()),
        sa.Column("docstatus", sa.SmallInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("owner", _UUID, sa.ForeignKey("users.id")),
        sa.Column("modified_by", _UUID, sa.ForeignKey("users.id")),
        sa.Column("company_id", _UUID, sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("circulation_id", _UUID, sa.ForeignKey("secretarial_circulations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("recipient_id", _UUID, sa.ForeignKey("secretarial_circulation_recipients.id", ondelete="CASCADE"), nullable=False),
        sa.Column("person_id", _UUID, sa.ForeignKey("secretarial_persons.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("comment", sa.Text(), nullable=False),
    )
    op.create_index("ix_secretarial_circulation_comments_company_id", _TABLE, ["company_id"])
    op.create_index("ix_secretarial_circ_comments_circ", _TABLE, ["circulation_id"])
    op.execute(f"ALTER TABLE {_TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {_TABLE} FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY company_isolation ON {_TABLE} {_COMPANY}")


def downgrade() -> None:
    op.execute(f"ALTER TABLE {_TABLE} NO FORCE ROW LEVEL SECURITY")
    op.execute(f"DROP POLICY IF EXISTS company_isolation ON {_TABLE}")
    op.drop_table(_TABLE)
    op.drop_column("secretarial_circulations", "invites_comments")
