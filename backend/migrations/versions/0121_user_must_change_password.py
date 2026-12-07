"""Temporary passwords must be replaced at first sign-in (onboarding smoothing pass).

``users.must_change_password`` is set when an owner or partner adds someone to their team
or resets a member's password (both hand over a password someone else has seen), and
cleared when the person chooses their own. While it is set the app sends them to the
change-password screen before anything else.

Revision ID: 0121_user_must_change_password
Revises: 0120_practice_organisations
Create Date: 2026-11-20
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0121_user_must_change_password"
down_revision: Union[str, None] = "0120_practice_organisations"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("must_change_password", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )


def downgrade() -> None:
    op.drop_column("users", "must_change_password")
