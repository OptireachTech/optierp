"""DIR-3 KYC: the date a DIN was allotted, and each change of particulars that needs a filing.

Rule 12A of the Companies (Appointment and Qualification of Directors) Rules, 2014, as substituted by
G.S.R. 943(E) (in force from 31 March 2026). Sub-rule (1) dates the three-yearly filing from the
31 March on which a DIN is held, so a new DIN needs the allotment date. Sub-rule (2) asks for a filing
within thirty days of a change in the holder's personal mobile number, email address or residential
address; each change is one row here.

Revision ID: 0147_din_allotment_kyc_changes
Revises: 0146_rehome_closure_tables
Create Date: 2026-12-25
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0147_din_allotment_kyc_changes"
down_revision: Union[str, None] = "0146_rehome_closure_tables"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_COMPANY = "USING (company_id = NULLIF(current_setting('app.company_id', true), '')::uuid)"
_UUID = postgresql.UUID(as_uuid=True)
_TS = postgresql.TIMESTAMP(timezone=True)
_TABLE = "secretarial_kyc_changes"


def upgrade() -> None:
    op.add_column("secretarial_persons", sa.Column("din_allotted_on", sa.Date(), nullable=True))
    op.create_table(
        _TABLE,
        sa.Column("id", _UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("creation", _TS, nullable=False, server_default=sa.func.now()),
        sa.Column("modified", _TS, nullable=False, server_default=sa.func.now()),
        sa.Column("docstatus", sa.SmallInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("owner", _UUID, sa.ForeignKey("users.id")),
        sa.Column("modified_by", _UUID, sa.ForeignKey("users.id")),
        sa.Column("company_id", _UUID, sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("person_id", _UUID, sa.ForeignKey("secretarial_persons.id", ondelete="CASCADE"), nullable=False),
        sa.Column("changed_on", sa.Date(), nullable=False),
        sa.Column("particulars", postgresql.JSONB(), nullable=False),
        sa.Column("due_on", sa.Date(), nullable=False),
        sa.Column("filed_on", sa.Date(), nullable=True),
        sa.Column("srn", sa.String(20), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.UniqueConstraint("person_id", "changed_on", name="uq_secretarial_kyc_change_person_day"),
        sa.CheckConstraint(
            "filed_on IS NULL OR filed_on >= changed_on", name="ck_secretarial_kyc_changes_filed_after_change"
        ),
    )
    op.create_index("ix_secretarial_kyc_changes_company_id", _TABLE, ["company_id"])
    op.create_index("ix_secretarial_kyc_changes_person", _TABLE, ["person_id"])
    op.execute(f"ALTER TABLE {_TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {_TABLE} FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY company_isolation ON {_TABLE} {_COMPANY}")


def downgrade() -> None:
    op.execute(f"ALTER TABLE {_TABLE} NO FORCE ROW LEVEL SECURITY")
    op.execute(f"DROP POLICY IF EXISTS company_isolation ON {_TABLE}")
    op.drop_table(_TABLE)
    op.drop_column("secretarial_persons", "din_allotted_on")
