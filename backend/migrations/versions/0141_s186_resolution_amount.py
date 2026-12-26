"""The amount a s.186(3) special resolution approves.

A special resolution under s.186(3) does not remove the s.186(2) ceiling: rule 13 of the
Companies (Meetings of Board and its Powers) Rules, 2014 requires it to state the total
amount up to which the Board may lend, guarantee or invest. That amount becomes the
ceiling, so it has to be recorded to check entries against it.

Revision ID: 0141_s186_resolution_amount
Revises: 0140_capture_extra_pages
Create Date: 2026-12-25
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0141_s186_resolution_amount"
down_revision: Union[str, None] = "0140_capture_extra_pages"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "secretarial_s186_limits",
        sa.Column("special_resolution_amount", sa.Numeric(21, 4), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("secretarial_s186_limits", "special_resolution_amount")
