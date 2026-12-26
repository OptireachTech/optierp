"""Time and fees for a practice (workbench plan 3.3): time entries on tasks, standard fees per kind of
task, and fees invoiced through the selling module.

The firm's own records: fees are named in the hand-over's ``_NEVER_MOVE``; time entries hang off tasks,
which stay; fee rates have no entity. None takes a move policy.

Revision ID: 0152_practice_time_fees
Revises: 0151_secretarial_audit
Create Date: 2026-12-26
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0152_practice_time_fees"
down_revision: Union[str, None] = "0151_secretarial_audit"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_COMPANY = "USING (company_id = NULLIF(current_setting('app.company_id', true), '')::uuid)"
_UUID = postgresql.UUID(as_uuid=True)
_TS = postgresql.TIMESTAMP(timezone=True)
_TIME = "secretarial_time_entries"
_RATES = "secretarial_fee_rates"
_FEES = "secretarial_fees"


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
        _TIME,
        *_base(),
        sa.Column("task_id", _UUID, sa.ForeignKey("secretarial_tasks.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", _UUID, sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("worked_on", sa.Date(), nullable=False),
        sa.Column("minutes", sa.Integer(), nullable=False),
        sa.Column("note", sa.Text()),
        sa.Column("billable", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.CheckConstraint("minutes > 0 AND minutes <= 1440", name="ck_secretarial_time_entry_minutes"),
    )
    op.create_index("ix_secretarial_time_entries_task", _TIME, ["task_id", "worked_on"])
    op.create_index("ix_secretarial_time_entries_user", _TIME, ["company_id", "user_id", "worked_on"])
    op.create_index("ix_secretarial_time_entries_company_id", _TIME, ["company_id"])
    op.execute(f"ALTER TABLE {_TIME} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {_TIME} FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY company_isolation ON {_TIME} {_COMPANY}")

    op.create_table(
        _RATES,
        *_base(),
        sa.Column("task_type", sa.String(60), nullable=False),
        sa.Column("description", sa.String(300), nullable=False),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("item_id", _UUID, sa.ForeignKey("items.id", ondelete="SET NULL")),
        sa.UniqueConstraint("company_id", "task_type", name="uq_secretarial_fee_rate_type"),
        sa.CheckConstraint("amount > 0", name="ck_secretarial_fee_rate_amount"),
    )
    op.create_index("ix_secretarial_fee_rates_company_id", _RATES, ["company_id"])
    op.execute(f"ALTER TABLE {_RATES} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {_RATES} FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY company_isolation ON {_RATES} {_COMPANY}")

    op.create_table(
        _FEES,
        *_base(),
        sa.Column("entity_id", _UUID, sa.ForeignKey("secretarial_entities.id", ondelete="CASCADE"), nullable=False),
        sa.Column("task_id", _UUID, sa.ForeignKey("secretarial_tasks.id", ondelete="SET NULL")),
        sa.Column("fy", sa.String(9)),
        sa.Column("description", sa.String(300), nullable=False),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("item_id", _UUID, sa.ForeignKey("items.id", ondelete="SET NULL")),
        sa.Column("sac_code", sa.String(8)),
        sa.Column("customer_id", _UUID, sa.ForeignKey("customers.id", ondelete="SET NULL")),
        sa.Column("status", sa.String(20), nullable=False, server_default=sa.text("'unbilled'")),
        sa.Column("sales_invoice_id", _UUID, sa.ForeignKey("sales_invoices.id", ondelete="SET NULL")),
        sa.Column("invoiced_at", _TS),
        sa.Column("invoice_history", sa.Text()),
        sa.Column("notes", sa.Text()),
        sa.CheckConstraint("status IN ('unbilled', 'invoiced', 'cancelled')", name="ck_secretarial_fee_status"),
        sa.CheckConstraint("amount > 0", name="ck_secretarial_fee_amount"),
    )
    op.create_index("ix_secretarial_fees_entity", _FEES, ["entity_id", "status"])
    op.create_index("ix_secretarial_fees_invoice", _FEES, ["sales_invoice_id"])
    op.create_index("ix_secretarial_fees_company_id", _FEES, ["company_id"])
    op.create_index(
        "uq_secretarial_fee_task", _FEES, ["task_id"], unique=True,
        postgresql_where=sa.text("task_id IS NOT NULL AND status <> 'cancelled'"),
    )
    op.execute(f"ALTER TABLE {_FEES} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {_FEES} FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY company_isolation ON {_FEES} {_COMPANY}")


def downgrade() -> None:
    for table in (_FEES, _RATES, _TIME):
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"DROP POLICY IF EXISTS company_isolation ON {table}")
        op.drop_table(table)
