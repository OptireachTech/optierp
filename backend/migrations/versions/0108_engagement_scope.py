"""Privacy Phase 5 — generalize SecretarialEngagement into Engagement (scope).

Three changes, one migration:

1. ``ALTER TABLE secretarial_engagements RENAME TO engagements`` — a plain rename
   carries its bilateral ``engagement_parties`` RLS policy across automatically
   (established in ``0102``'s docstring, reused for ``attachments`` in ``0107``),
   so it is not re-declared here. Also adds ``FORCE ROW LEVEL SECURITY``, which
   this table never had — closing a gap this migration's own inspection found
   while touching the table anyway, not a regression it introduces.
2. New ``scope`` column (``secretarial`` / ``accounting`` / ``both``), default
   ``'secretarial'`` — every existing row genuinely was a CS-only engagement, so
   the default backfills correctly with no data migration needed.
3. A new top financial rung, ``ledger_write`` — the CS ladder is deliberately
   read-only at every rung (a CS only ever needs to *read* financials to know
   which filings apply); a Chartered Accountant doing actual bookkeeping needs
   to write journal entries and invoices, which no existing rung permits. A
   CHECK constraint enforces this rung can only be selected on an
   accounting-scoped (or both-scoped) grant — not just a service-layer
   validation, since this is exactly the kind of invariant worth a second,
   independent enforcement point at the database itself.

Renames every ``ck_secretarial_engagement_*``/``ix_secretarial_engagements_*``
constraint and index to match the new table name, for the same reason ``0107``
renamed ``attachments``' indexes — a stale name is a paper cut for anyone
reading `\\d engagements` later, not just a cosmetic nit.

Revision ID: 0108_engagement_scope
Revises: 0107_attachments
Create Date: 2026-09-18
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0108_engagement_scope"
down_revision: Union[str, None] = "0107_attachments"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_OLD = "secretarial_engagements"
_NEW = "engagements"


def upgrade() -> None:
    op.rename_table(_OLD, _NEW)
    op.execute(f"ALTER TABLE {_NEW} FORCE ROW LEVEL SECURITY")

    op.execute('ALTER INDEX "uq_secretarial_engagement_active" RENAME TO "uq_engagement_active"')
    op.execute('ALTER INDEX "ix_secretarial_engagements_firm" RENAME TO "ix_engagements_firm"')
    op.execute('ALTER INDEX "ix_secretarial_engagements_client" RENAME TO "ix_engagements_client"')

    op.execute(f"ALTER TABLE {_NEW} RENAME CONSTRAINT ck_secretarial_engagement_access TO ck_engagement_secretarial_access")
    op.execute(f"ALTER TABLE {_NEW} RENAME CONSTRAINT ck_secretarial_engagement_status TO ck_engagement_status")
    op.execute(f"ALTER TABLE {_NEW} RENAME CONSTRAINT ck_secretarial_engagement_end_reason TO ck_engagement_end_reason")
    op.execute(f"ALTER TABLE {_NEW} RENAME CONSTRAINT ck_secretarial_engagement_distinct TO ck_engagement_distinct")

    op.drop_constraint("ck_secretarial_engagement_financial", _NEW, type_="check")
    op.create_check_constraint(
        "ck_engagement_financial",
        _NEW,
        "financial_access IN ('none', 'derived_only', 'reports_read', 'ledger_read', 'ledger_write')",
    )

    op.add_column(
        _NEW,
        sa.Column("scope", sa.String(20), nullable=False, server_default=sa.text("'secretarial'")),
    )
    op.create_check_constraint(
        "ck_engagement_scope", _NEW, "scope IN ('secretarial', 'accounting', 'both')"
    )
    op.create_check_constraint(
        "ck_engagement_ledger_write_scope",
        _NEW,
        "financial_access <> 'ledger_write' OR scope IN ('accounting', 'both')",
    )


def downgrade() -> None:
    op.drop_constraint("ck_engagement_ledger_write_scope", _NEW, type_="check")
    op.drop_constraint("ck_engagement_scope", _NEW, type_="check")
    op.execute(f"UPDATE {_NEW} SET financial_access = 'ledger_read' WHERE financial_access = 'ledger_write'")
    op.drop_column(_NEW, "scope")

    op.drop_constraint("ck_engagement_financial", _NEW, type_="check")
    op.create_check_constraint(
        "ck_secretarial_engagement_financial",
        _NEW,
        "financial_access IN ('none', 'derived_only', 'reports_read', 'ledger_read')",
    )

    op.execute(f"ALTER TABLE {_NEW} RENAME CONSTRAINT ck_engagement_distinct TO ck_secretarial_engagement_distinct")
    op.execute(f"ALTER TABLE {_NEW} RENAME CONSTRAINT ck_engagement_end_reason TO ck_secretarial_engagement_end_reason")
    op.execute(f"ALTER TABLE {_NEW} RENAME CONSTRAINT ck_engagement_status TO ck_secretarial_engagement_status")
    op.execute(f"ALTER TABLE {_NEW} RENAME CONSTRAINT ck_engagement_secretarial_access TO ck_secretarial_engagement_access")

    op.execute('ALTER INDEX "ix_engagements_client" RENAME TO "ix_secretarial_engagements_client"')
    op.execute('ALTER INDEX "ix_engagements_firm" RENAME TO "ix_secretarial_engagements_firm"')
    op.execute('ALTER INDEX "uq_engagement_active" RENAME TO "uq_secretarial_engagement_active"')

    op.execute(f"ALTER TABLE {_NEW} NO FORCE ROW LEVEL SECURITY")
    op.rename_table(_NEW, _OLD)
