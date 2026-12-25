"""Further pages of one capture (the back of a visiting card, page 2 of a bill).

Revision ID: 0140_capture_extra_pages
Revises: 0139_circulation_comments
Create Date: 2026-12-23
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0140_capture_extra_pages"
down_revision: Union[str, None] = "0139_circulation_comments"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "document_captures",
        sa.Column("extra_attachment_ids", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
    )


def downgrade() -> None:
    op.drop_column("document_captures", "extra_attachment_ids")
