"""A company's own copy of a built-in role.

docs/USER_AND_ACCESS_MANAGEMENT_PLAN.md Phase 3 (§6). An owner can change what a built-in role
(Sales User, Stock Manager, Viewer, ...) may do *in their company*: the first change copies the
role's defaults into ``role_permissions`` rows with that ``company_id`` and records the copy here.
From then on ``app.core.permissions`` uses the copy instead of the defaults for that company;
other companies are untouched. Reset deletes both.

Company rows without a customisation keep their older meaning (they widen the default), so
existing access does not change and nothing needs converting: a copy made later starts from the
role's current access, defaults and widening rows together.

``company_isolation`` with FORCE, like every company-owned table (tests/unit/test_rls_coverage.py).

Revision ID: 0131_company_role_customisations
Revises: 0130_builtin_role_set
Create Date: 2026-12-08
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0131_company_role_customisations"
down_revision: Union[str, None] = "0130_builtin_role_set"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_POLICY = "USING (company_id = NULLIF(current_setting('app.company_id', true), '')::uuid)"


def upgrade() -> None:
    op.create_table(
        "company_role_customisations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("creation", postgresql.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("modified", postgresql.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("docstatus", sa.SmallInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("owner", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("modified_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("companies.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("role", sa.String(100), sa.ForeignKey("roles.name", onupdate="CASCADE", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("seen_doctypes", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("new_doctypes", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("note", sa.Text(), nullable=True),
        sa.UniqueConstraint("company_id", "role", name="uq_company_role_customisation"),
    )
    op.create_index("ix_company_role_customisations_company_id", "company_role_customisations", ["company_id"])
    op.execute("ALTER TABLE company_role_customisations ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE company_role_customisations FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY company_isolation ON company_role_customisations {_POLICY}")
    # erp_app's rights come from 0001's default privileges, as for every table since.

def downgrade() -> None:
    # A company's copies go with the table: their role_permissions rows would otherwise widen
    # the defaults again (the meaning company rows have without a customisation).
    op.execute("ALTER TABLE company_role_customisations NO FORCE ROW LEVEL SECURITY")
    op.execute(
        "DELETE FROM role_permissions rp USING company_role_customisations c "
        "WHERE rp.company_id = c.company_id AND rp.role = c.role"
    )
    op.execute("DROP POLICY IF EXISTS company_isolation ON company_role_customisations")
    op.drop_index("ix_company_role_customisations_company_id", table_name="company_role_customisations")
    op.drop_table("company_role_customisations")
