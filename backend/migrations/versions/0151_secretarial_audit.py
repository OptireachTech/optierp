"""The secretarial audit workbench (workbench plan 3.1): audits, their checks and observations.

The auditor's working papers, named in the hand-over's ``_NEVER_MOVE``, so they take no move policy.

Revision ID: 0151_secretarial_audit
Revises: 0150_client_requests
Create Date: 2026-12-26
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0151_secretarial_audit"
down_revision: Union[str, None] = "0150_client_requests"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_COMPANY = "USING (company_id = NULLIF(current_setting('app.company_id', true), '')::uuid)"
_UUID = postgresql.UUID(as_uuid=True)
_TS = postgresql.TIMESTAMP(timezone=True)
_AUDITS = "secretarial_audits"
_CHECKS = "secretarial_audit_checks"
_OBSERVATIONS = "secretarial_audit_observations"


def _base() -> list[sa.Column]:
    return [
        sa.Column("id", _UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("creation", _TS, nullable=False, server_default=sa.func.now()),
        sa.Column("modified", _TS, nullable=False, server_default=sa.func.now()),
        sa.Column("docstatus", sa.SmallInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("owner", _UUID, sa.ForeignKey("users.id")),
        sa.Column("modified_by", _UUID, sa.ForeignKey("users.id")),
        sa.Column("company_id", _UUID, sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        _AUDITS,
        *_base(),
        sa.Column("entity_id", _UUID, sa.ForeignKey("secretarial_entities.id", ondelete="CASCADE"), nullable=False),
        sa.Column("fy", sa.String(9), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default=sa.text("'in_progress'")),
        sa.Column("auditor_name", sa.String(200)),
        sa.Column("is_firm", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("membership_no", sa.String(20)),
        sa.Column("cp_no", sa.String(20)),
        sa.Column("udin", sa.String(30)),
        sa.Column("place", sa.String(100)),
        sa.Column("report_date", sa.Date()),
        sa.Column("other_laws", sa.Text()),
        sa.Column("stock_exchanges", sa.String(200)),
        sa.Column("specific_events", sa.Text()),
        sa.Column("built_at", _TS),
        sa.Column("document_id", _UUID, sa.ForeignKey("secretarial_documents.id", ondelete="SET NULL")),
        sa.Column("notes", sa.Text()),
        sa.UniqueConstraint("entity_id", "fy", "kind", name="uq_secretarial_audit_period"),
        sa.CheckConstraint("kind IN ('mr3', 'mgt8')", name="ck_secretarial_audit_kind"),
        sa.CheckConstraint("status IN ('in_progress', 'reported', 'cancelled')", name="ck_secretarial_audit_status"),
    )
    op.create_index("ix_secretarial_audits_company_id", _AUDITS, ["company_id"])
    # Written out per table, with the module constants, so tests/unit/test_rls_coverage's scan reads them.
    op.execute(f"ALTER TABLE {_AUDITS} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {_AUDITS} FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY company_isolation ON {_AUDITS} {_COMPANY}")

    op.create_table(
        _CHECKS,
        *_base(),
        sa.Column("audit_id", _UUID, sa.ForeignKey(f"{_AUDITS}.id", ondelete="CASCADE"), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("code", sa.String(120), nullable=False),
        sa.Column("area", sa.String(40), nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("law_ref", sa.String(300)),
        sa.Column("records_result", sa.String(20), nullable=False),
        sa.Column("finding", sa.Text()),
        sa.Column("evidence", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("in_records", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("result", sa.String(20)),
        sa.Column("auditor_note", sa.Text()),
        sa.Column("reviewed_at", _TS),
        sa.Column("reviewed_by", _UUID, sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.UniqueConstraint("audit_id", "code", name="uq_secretarial_audit_check_code"),
        sa.CheckConstraint(
            "records_result IN ('complied', 'not_complied', 'cannot_tell', 'not_applicable', 'open')",
            name="ck_secretarial_audit_check_records_result",
        ),
        sa.CheckConstraint(
            "result IS NULL OR result IN ('complied', 'not_complied', 'cannot_tell', 'not_applicable', 'open')",
            name="ck_secretarial_audit_check_result",
        ),
    )
    op.create_index("ix_secretarial_audit_checks_audit", _CHECKS, ["audit_id", "seq"])
    op.create_index("ix_secretarial_audit_checks_company_id", _CHECKS, ["company_id"])
    op.execute(f"ALTER TABLE {_CHECKS} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {_CHECKS} FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY company_isolation ON {_CHECKS} {_COMPANY}")

    op.create_table(
        _OBSERVATIONS,
        *_base(),
        sa.Column("audit_id", _UUID, sa.ForeignKey(f"{_AUDITS}.id", ondelete="CASCADE"), nullable=False),
        sa.Column("check_id", _UUID, sa.ForeignKey(f"{_CHECKS}.id", ondelete="SET NULL")),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("area", sa.String(40), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False, server_default=sa.text("'observation'")),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("law_ref", sa.String(300)),
        sa.Column("management_response", sa.Text()),
        sa.Column("include_in_report", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.CheckConstraint(
            "kind IN ('observation', 'qualification', 'reservation', 'adverse_remark')",
            name="ck_secretarial_audit_observation_kind",
        ),
    )
    op.create_index("ix_secretarial_audit_observations_audit", _OBSERVATIONS, ["audit_id", "seq"])
    op.create_index("ix_secretarial_audit_observations_company_id", _OBSERVATIONS, ["company_id"])
    op.execute(f"ALTER TABLE {_OBSERVATIONS} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {_OBSERVATIONS} FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY company_isolation ON {_OBSERVATIONS} {_COMPANY}")


def downgrade() -> None:
    for table in (_OBSERVATIONS, _CHECKS, _AUDITS):
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"DROP POLICY IF EXISTS company_isolation ON {table}")
        op.drop_table(table)
