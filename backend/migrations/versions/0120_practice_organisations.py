"""Organisations, connected clients and staff assignment (CA/CS onboarding §12).

* ``practice_clients.relationship`` — ``managed`` (the practice holds the client's
  records), ``connected`` (the client is an OptiERP business that accepted the practice's
  connection code; ``engagement_id`` is the grant) or ``self`` (a business's own row, which
  drives its Getting started checklist).
* ``practice_client_members`` — which of the practice's staff work on which client.
* Two roles: ``Practice Staff`` (works on assigned clients) and ``Practice Accountant``
  (projected into a managed client's books for assigned staff). Their permission rows are
  seeded by scripts/seed.py like every other role's.

Revision ID: 0120_practice_organisations
Revises: 0119_practice_clients
Create Date: 2026-11-20
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision: str = "0120_practice_organisations"
down_revision: Union[str, None] = "0119_practice_clients"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

ROLES = (
    ("Practice Staff", "Works on the practice clients a partner assigned to them, and nothing else."),
    ("Practice Accountant", "Projected into a managed client's books for an assigned staff member: "
                            "the full accounting, sales, purchase and stock work. Not assigned by hand."),
)


def upgrade() -> None:
    op.add_column(
        "practice_clients",
        sa.Column("relationship", sa.String(20), nullable=False, server_default=sa.text("'managed'")),
    )
    op.add_column(
        "practice_clients",
        sa.Column("engagement_id", UUID(as_uuid=True), sa.ForeignKey("engagements.id", ondelete="SET NULL"),
                  nullable=True),
    )
    op.create_index("ix_practice_clients_engagement_id", "practice_clients", ["engagement_id"])

    op.create_table(
        "practice_client_members",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("creation", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("modified", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("docstatus", sa.SmallInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("owner", UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("modified_by", UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        sa.Column(
            "company_id", UUID(as_uuid=True), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "practice_client_id", UUID(as_uuid=True), sa.ForeignKey("practice_clients.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("user_id", UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.UniqueConstraint("practice_client_id", "user_id", name="uq_practice_client_member"),
    )
    op.create_index("ix_practice_client_members_company_id", "practice_client_members", ["company_id"])
    op.create_index("ix_practice_client_members_user_id", "practice_client_members", ["user_id"])
    op.execute("ALTER TABLE practice_client_members ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE practice_client_members FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY company_isolation ON practice_client_members "
        "USING (company_id = NULLIF(current_setting('app.company_id', true), '')::uuid)"
    )
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON practice_client_members TO erp_app")

    for name, description in ROLES:
        op.execute(
            sa.text(
                "INSERT INTO roles (id, name, description, is_system) "
                "VALUES (gen_random_uuid(), :n, :d, true) ON CONFLICT (name) DO NOTHING"
            ).bindparams(n=name, d=description)
        )


def downgrade() -> None:
    op.drop_table("practice_client_members")
    op.drop_index("ix_practice_clients_engagement_id", "practice_clients")
    op.drop_column("practice_clients", "engagement_id")
    op.drop_column("practice_clients", "relationship")
