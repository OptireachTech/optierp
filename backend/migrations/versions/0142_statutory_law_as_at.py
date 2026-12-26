"""When the law behind each statutory rule and template was last checked.

``effective_from`` says when a version may be used; it says nothing about whether the law it
states is still the law. ``law_as_at`` is that second date: the day the wording was last checked
against the Act, rules and notifications. A reviewer can then see at a glance which content is
overdue for a check, and an amendment shows up as a new version with a newer date.

Revision ID: 0142_statutory_law_as_at
Revises: 0141_s186_resolution_amount
Create Date: 2026-12-25
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0142_statutory_law_as_at"
down_revision: Union[str, None] = "0141_s186_resolution_amount"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("secretarial_compliance_rules", sa.Column("law_as_at", sa.Date(), nullable=True))
    op.add_column("secretarial_content_packs", sa.Column("law_as_at", sa.Date(), nullable=True))


def downgrade() -> None:
    op.drop_column("secretarial_content_packs", "law_as_at")
    op.drop_column("secretarial_compliance_rules", "law_as_at")
