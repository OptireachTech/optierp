"""Share transfers in demat: no SH-4 and no certificate once Rule 9A or 9B is in force.

Section 56(1) of the Companies Act, 2013 asks for an instrument of transfer (SH-4) except for "the
transfer between persons both of whose names are entered as holders of beneficial interest in the
records of a depository". Once Rule 9A or 9B of the Companies (Prospectus and Allotment of
Securities) Rules, 2014 is in force a holder must dematerialise before transferring, so every
transfer is of that kind: the shares move between demat accounts through the depository, and no
certificate is cancelled or issued (a share held in a depository carries no distinctive number,
s.45 proviso).

``mode`` says which kind a transfer is, fixed when the board approves it; ``depository_ref`` holds
what evidences a transfer in demat in place of the instrument (the delivery instruction or the
depository's transaction number).

Revision ID: 0148_demat_transfers
Revises: 0147_din_allotment_kyc_changes
Create Date: 2026-12-25
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0148_demat_transfers"
down_revision: Union[str, None] = "0147_din_allotment_kyc_changes"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = "secretarial_share_transfer_details"


def upgrade() -> None:
    op.add_column(
        TABLE,
        sa.Column("mode", sa.String(10), nullable=False, server_default=sa.text("'physical'")),
    )
    op.add_column(TABLE, sa.Column("depository_ref", sa.String(80), nullable=True))
    op.create_check_constraint("ck_secretarial_sh4_mode", TABLE, "mode IN ('physical', 'demat')")


def downgrade() -> None:
    op.drop_constraint("ck_secretarial_sh4_mode", TABLE, type_="check")
    op.drop_column(TABLE, "depository_ref")
    op.drop_column(TABLE, "mode")
