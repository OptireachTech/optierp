"""Demat: ISINs, the RTA and depositories on the entity, and demat holdings on the register of members.

Rule 9A (unlisted public companies) and Rule 9B (private companies other than small companies) of
the Companies (Prospectus and Allotment of Securities) Rules, 2014 require securities to be held in
dematerialised form: a holder must dematerialise before transferring, and promoters, directors and
key managerial personnel before the company makes an offer, buy-back, bonus or rights issue. To say
whether that is met the register has to record how much of each holding is in demat, and where.

``secretarial_entities.demat`` holds the company's side (RTA, depositories, ISIN per class, whether
fees and the security deposit are paid up); a JSON column, because it is a small settings block
read with the entity and never queried across entities.

Revision ID: 0143_secretarial_demat
Revises: 0142_statutory_law_as_at
Create Date: 2026-12-25
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0143_secretarial_demat"
down_revision: Union[str, None] = "0142_statutory_law_as_at"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("secretarial_entities", sa.Column("demat", postgresql.JSONB(), nullable=True))
    op.add_column("secretarial_members", sa.Column("demat_shares", sa.Numeric(21, 4), nullable=True))
    op.add_column("secretarial_members", sa.Column("depository", sa.String(10), nullable=True))
    op.add_column("secretarial_members", sa.Column("dp_id", sa.String(20), nullable=True))
    op.add_column("secretarial_members", sa.Column("client_id", sa.String(20), nullable=True))
    op.add_column(
        "secretarial_members",
        sa.Column("is_promoter", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )


def downgrade() -> None:
    op.drop_column("secretarial_members", "is_promoter")
    op.drop_column("secretarial_members", "client_id")
    op.drop_column("secretarial_members", "dp_id")
    op.drop_column("secretarial_members", "depository")
    op.drop_column("secretarial_members", "demat_shares")
    op.drop_column("secretarial_entities", "demat")
