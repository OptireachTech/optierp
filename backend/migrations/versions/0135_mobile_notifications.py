"""Mobile app: registered devices and the in-app notification feed.

``device_tokens`` belongs to a person (no company, no RLS, like ``refresh_tokens``).
``notifications`` is company-scoped with the usual company_isolation policy.

Revision ID: 0135_mobile_notifications
Revises: 0134_role_descriptions
Create Date: 2026-12-23
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0135_mobile_notifications"
down_revision: Union[str, None] = "0134_role_descriptions"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_COMPANY = "USING (company_id = NULLIF(current_setting('app.company_id', true), '')::uuid)"


def upgrade() -> None:
    op.create_table(
        "device_tokens",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("creation", postgresql.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("token", sa.String(500), nullable=False),
        sa.Column("platform", sa.String(10), nullable=False),
        sa.Column("device_id", sa.String(100)),
        sa.Column("app_version", sa.String(40)),
        sa.Column("last_seen_at", postgresql.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("token", name="uq_device_tokens_token"),
        sa.CheckConstraint("platform IN ('android', 'ios')", name="ck_device_tokens_platform"),
    )
    op.create_index("ix_device_tokens_user_id", "device_tokens", ["user_id"])

    op.create_table(
        "notifications",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("creation", postgresql.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("modified", postgresql.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("docstatus", sa.SmallInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("owner", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("modified_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("companies.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("kind", sa.String(40), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("body", sa.Text()),
        sa.Column("reference_doctype", sa.String(100)),
        sa.Column("reference_id", postgresql.UUID(as_uuid=True)),
        sa.Column("data", postgresql.JSONB()),
        sa.Column("read_at", postgresql.TIMESTAMP(timezone=True)),
        sa.Column("pushed_at", postgresql.TIMESTAMP(timezone=True)),
    )
    op.create_index("ix_notifications_company_id", "notifications", ["company_id"])
    op.create_index("ix_notifications_user_unread", "notifications", ["company_id", "user_id", "read_at"])
    op.execute("ALTER TABLE notifications ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE notifications FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY company_isolation ON notifications {_COMPANY}")


def downgrade() -> None:
    op.execute("ALTER TABLE notifications NO FORCE ROW LEVEL SECURITY")
    op.execute("DROP POLICY IF EXISTS company_isolation ON notifications")
    op.drop_table("notifications")
    op.drop_table("device_tokens")
