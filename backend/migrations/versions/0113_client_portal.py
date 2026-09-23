"""A read-only portal for a practice's clients.

The gap §18.2 of the teardown names: the competitor gives a practice's clients only
email, so "where do we stand on the AGM?" is a phone call every time, to somebody
who has to go and look it up.

What this table holds is a *contact*, not an account. No ``users`` row, no password,
no role, no ability to switch company — the same decision plan §11 made for
directors, for the same reasons: an account is a support and security burden, and a
read-only surface needs nothing an account provides. Access is a tokenised link
reusing ``secretarial_portal_tokens``, whose ``client_view`` purpose has been in
``TOKEN_PURPOSES`` since ``0096`` waiting for exactly this.

The unique index on (entity, email) is what makes revocation exact: re-inviting
somebody updates their row rather than accumulating a second one, so "withdraw this
person's access" has a single thing to act on.

Revision ID: 0113_client_portal
Revises: 0112_mca_snapshots
Create Date: 2026-09-23
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision: str = "0113_client_portal"
down_revision: Union[str, None] = "0112_mca_snapshots"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_SCOPED = "company_id = NULLIF(current_setting('app.company_id', true), '')::uuid"


def upgrade() -> None:
    op.create_table(
        "secretarial_client_portal_users",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("creation", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("modified", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("docstatus", sa.SmallInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("owner", UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("modified_by", UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        sa.Column(
            "company_id",
            UUID(as_uuid=True),
            sa.ForeignKey("companies.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "entity_id",
            UUID(as_uuid=True),
            sa.ForeignKey("secretarial_entities.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("email", sa.String(140), nullable=False),
        sa.Column("full_name", sa.String(200), nullable=True),
        # Display only: every portal user sees exactly the same read-only view, and a
        # label that looked like a permission would be a lie.
        sa.Column("role_label", sa.String(100), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("invited_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("last_seen_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        # An active row with a revocation date, or an inactive one without, would
        # leave two places disagreeing about whether somebody still has access.
        sa.CheckConstraint(
            "(is_active AND revoked_at IS NULL) OR (NOT is_active)",
            name="ck_client_portal_user_revoked",
        ),
    )
    op.create_index(
        "ix_secretarial_client_portal_users_company_id",
        "secretarial_client_portal_users",
        ["company_id"],
    )
    op.create_index(
        "uq_client_portal_user", "secretarial_client_portal_users", ["entity_id", "email"], unique=True
    )
    op.create_index(
        "ix_client_portal_users_entity", "secretarial_client_portal_users", ["entity_id", "is_active"]
    )
    op.execute("ALTER TABLE secretarial_client_portal_users ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE secretarial_client_portal_users FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY company_isolation ON secretarial_client_portal_users USING ({_SCOPED})"
    )


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS company_isolation ON secretarial_client_portal_users")
    # Tokens whose subject is about to disappear. Revoked rather than deleted: a
    # portal token is evidence of an access that existed, and the event log points
    # at it.
    op.execute(
        "UPDATE secretarial_portal_tokens SET revoked_at = now(), "
        "revoked_reason = 'Client portal removed by schema downgrade' "
        "WHERE purpose = 'client_view' AND revoked_at IS NULL"
    )
    op.drop_table("secretarial_client_portal_users")
