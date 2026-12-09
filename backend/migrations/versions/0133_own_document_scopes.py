"""Own documents only: a team member limited to the documents they raised.

docs/USER_AND_ACCESS_MANAGEMENT_PLAN.md Phase 6 (§20).

* ``member_document_scopes``: who is limited in which area (selling, buying), per company.
  ``company_isolation`` with FORCE, like every company-owned table.
* On each sales and purchase document table, restrictive policies for SELECT, UPDATE and DELETE:
  a row passes if the table is not listed in the transaction's ``app.own_only`` setting, or its
  ``owner`` is ``app.user_id``. Restrictive policies are ANDed with ``company_isolation``, so they
  only ever narrow. Without the settings (sign-in, background jobs, anyone not limited) nothing
  changes. Inserts are not restricted: what someone creates is theirs.

The table list is ``app.core.document_scopes.OWN_DOCUMENT_AREAS`` as of this revision
(tests/unit/test_document_scopes.py checks they agree).

Revision ID: 0133_own_document_scopes
Revises: 0132_practice_roles_levels
Create Date: 2026-12-09
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0133_own_document_scopes"
down_revision: Union[str, None] = "0132_practice_roles_levels"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLES = (
    "quotations", "sales_orders", "delivery_notes", "sales_invoices",
    "material_requests", "requests_for_quotation", "supplier_quotations", "purchase_orders",
    "purchase_receipts", "purchase_invoices",
)
COMMANDS = ("select", "update", "delete")
_COMPANY = "USING (company_id = NULLIF(current_setting('app.company_id', true), '')::uuid)"


def _own(table: str) -> str:
    return (
        f"(position(',{table},' in coalesce(current_setting('app.own_only', true), '')) = 0"
        " OR owner = NULLIF(current_setting('app.user_id', true), '')::uuid)"
    )


def upgrade() -> None:
    op.create_table(
        "member_document_scopes",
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
        sa.Column("area", sa.String(20), nullable=False),
        sa.UniqueConstraint("company_id", "user_id", "area", name="uq_member_document_scope"),
        sa.CheckConstraint("area IN ('selling', 'buying')", name="ck_member_document_scope_area"),
    )
    op.create_index("ix_member_document_scopes_company_id", "member_document_scopes", ["company_id"])
    op.create_index("ix_member_document_scopes_user_id", "member_document_scopes", ["user_id"])
    op.execute("ALTER TABLE member_document_scopes ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE member_document_scopes FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY company_isolation ON member_document_scopes {_COMPANY}")

    for table in TABLES:
        for command in COMMANDS:
            op.execute(
                f"CREATE POLICY own_documents_{command} ON {table} AS RESTRICTIVE FOR {command.upper()} "
                f"USING {_own(table)}"
            )


def downgrade() -> None:
    for table in TABLES:
        for command in COMMANDS:
            op.execute(f"DROP POLICY IF EXISTS own_documents_{command} ON {table}")
    op.execute("ALTER TABLE member_document_scopes NO FORCE ROW LEVEL SECURITY")
    op.execute("DROP POLICY IF EXISTS company_isolation ON member_document_scopes")
    op.drop_index("ix_member_document_scopes_user_id", table_name="member_document_scopes")
    op.drop_index("ix_member_document_scopes_company_id", table_name="member_document_scopes")
    op.drop_table("member_document_scopes")
