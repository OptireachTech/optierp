"""Bank statements and split matches (docs/PAYMENTS_AND_BANK_RECONCILIATION_COMPLETION_PLAN.md §3).

* ``bank_statement_imports``: one imported statement, with the period and the opening and
  closing balance the bank printed — so the reconciliation statement checks the books
  against the bank's own figure.
* ``bank_transaction_matches``: the vouchers that account for a statement line. A line can
  be matched to several vouchers, and a voucher spread over several lines. The old
  one-voucher columns on ``bank_transactions`` move here and are dropped.
* ``bank_transactions`` gains ``statement_import_id``, ``balance`` (the running balance on
  the statement), ``fingerprint`` (to skip a line imported twice), ``allocated_amount`` and
  ``unallocated_amount``.

Both new tables carry ``company_isolation`` with FORCE. The backfill runs per company with
``app.company_id`` set, because FORCE RLS hides every row from an unscoped session
(see 0103's operational note).

Revision ID: 0127_bank_statements_and_matches
Revises: 0126_invoice_detail_readers
Create Date: 2026-12-04
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision: str = "0127_bank_statements_and_matches"
down_revision: Union[str, None] = "0126_invoice_detail_readers"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_POLICY = "USING (company_id = NULLIF(current_setting('app.company_id', true), '')::uuid)"


def _meta_columns() -> list[sa.Column]:
    return [
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("creation", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("modified", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("docstatus", sa.SmallInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("owner", UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("modified_by", UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("company_id", UUID(as_uuid=True), sa.ForeignKey("companies.id", ondelete="CASCADE"),
                  nullable=False),
    ]


def _rls(table: str) -> None:
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY company_isolation ON {table} {_POLICY}")
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO erp_app")


def _per_company(sql: str) -> None:
    bind = op.get_bind()
    for (company_id,) in bind.execute(sa.text("SELECT id FROM companies")).all():
        bind.execute(sa.text("SELECT set_config('app.company_id', :cid, true)"), {"cid": str(company_id)})
        bind.execute(sa.text(sql))
    bind.execute(sa.text("SELECT set_config('app.company_id', '', true)"))


def upgrade() -> None:
    op.create_table(
        "bank_statement_imports",
        *_meta_columns(),
        sa.Column("bank_account_id", UUID(as_uuid=True), sa.ForeignKey("bank_accounts.id"), nullable=False),
        sa.Column("file_name", sa.String(255), nullable=True),
        sa.Column("file_hash", sa.String(64), nullable=True),
        sa.Column("source_format", sa.String(30), nullable=False),
        sa.Column("detected_layout", sa.String(60), nullable=True),
        sa.Column("period_from", sa.Date(), nullable=True),
        sa.Column("period_to", sa.Date(), nullable=True),
        sa.Column("opening_balance", sa.Numeric(21, 6), nullable=True),
        sa.Column("closing_balance", sa.Numeric(21, 6), nullable=True),
        sa.Column("lines_imported", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("lines_skipped", sa.Integer(), nullable=False, server_default=sa.text("0")),
    )
    op.create_index("ix_bank_statement_imports_company_id", "bank_statement_imports", ["company_id"])
    op.create_index("ix_bank_statement_imports_account", "bank_statement_imports",
                    ["bank_account_id", "period_to"])
    _rls("bank_statement_imports")

    op.create_table(
        "bank_transaction_matches",
        *_meta_columns(),
        sa.Column("bank_transaction_id", UUID(as_uuid=True),
                  sa.ForeignKey("bank_transactions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("idx", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("voucher_type", sa.String(40), nullable=False),
        sa.Column("voucher_id", UUID(as_uuid=True), nullable=False),
        sa.Column("voucher_no", sa.String(140), nullable=True),
        sa.Column("amount", sa.Numeric(21, 6), nullable=False),
        sa.Column("created_voucher", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.create_index("ix_bank_transaction_matches_company_id", "bank_transaction_matches", ["company_id"])
    op.create_index("ix_bank_transaction_matches_txn", "bank_transaction_matches", ["bank_transaction_id"])
    op.create_index("ix_bank_transaction_matches_voucher", "bank_transaction_matches",
                    ["voucher_type", "voucher_id"])
    _rls("bank_transaction_matches")

    op.add_column("bank_transactions", sa.Column(
        "statement_import_id", UUID(as_uuid=True),
        sa.ForeignKey("bank_statement_imports.id", ondelete="SET NULL"), nullable=True))
    op.add_column("bank_transactions", sa.Column("balance", sa.Numeric(21, 6), nullable=True))
    op.add_column("bank_transactions", sa.Column("fingerprint", sa.String(64), nullable=True))
    op.add_column("bank_transactions", sa.Column(
        "allocated_amount", sa.Numeric(21, 6), nullable=False, server_default=sa.text("0")))
    op.add_column("bank_transactions", sa.Column(
        "unallocated_amount", sa.Numeric(21, 6), nullable=False, server_default=sa.text("0")))
    op.create_index("ix_bank_transactions_fingerprint", "bank_transactions", ["bank_account_id", "fingerprint"])

    # Existing one-voucher matches become match rows, and every line gets its amounts.
    # The fingerprint is filled by the app the next time the line is looked at for
    # duplicates (it is a SHA-256 of normalised fields, computed in Python).
    _per_company(
        "INSERT INTO bank_transaction_matches "
        "(company_id, bank_transaction_id, idx, voucher_type, voucher_id, voucher_no, amount, created_voucher) "
        "SELECT company_id, id, 1, matched_voucher_type, matched_voucher_id, matched_voucher_no, "
        "deposit - withdrawal, created_voucher FROM bank_transactions "
        "WHERE matched_voucher_id IS NOT NULL AND status = 'Reconciled'"
    )
    _per_company(
        "UPDATE bank_transactions SET "
        "allocated_amount = CASE WHEN status = 'Reconciled' THEN deposit + withdrawal ELSE 0 END, "
        "unallocated_amount = CASE WHEN status = 'Reconciled' THEN 0 ELSE deposit + withdrawal END"
    )

    op.drop_column("bank_transactions", "matched_voucher_type")
    op.drop_column("bank_transactions", "matched_voucher_id")
    op.drop_column("bank_transactions", "matched_voucher_no")
    op.drop_column("bank_transactions", "created_voucher")


def downgrade() -> None:
    op.add_column("bank_transactions", sa.Column("matched_voucher_type", sa.String(40), nullable=True))
    op.add_column("bank_transactions", sa.Column("matched_voucher_id", UUID(as_uuid=True), nullable=True))
    op.add_column("bank_transactions", sa.Column("matched_voucher_no", sa.String(140), nullable=True))
    op.add_column("bank_transactions", sa.Column(
        "created_voucher", sa.Boolean(), nullable=False, server_default=sa.text("false")))
    # Keep the first match of each line; a line with several matches loses the rest.
    _per_company(
        "UPDATE bank_transactions t SET matched_voucher_type = m.voucher_type, "
        "matched_voucher_id = m.voucher_id, matched_voucher_no = m.voucher_no, "
        "created_voucher = m.created_voucher, "
        "status = CASE WHEN t.status = 'Partially Reconciled' THEN 'Reconciled' ELSE t.status END "
        "FROM (SELECT DISTINCT ON (bank_transaction_id) * FROM bank_transaction_matches "
        "ORDER BY bank_transaction_id, idx) m WHERE m.bank_transaction_id = t.id"
    )
    op.drop_index("ix_bank_transactions_fingerprint", table_name="bank_transactions")
    for col in ("unallocated_amount", "allocated_amount", "fingerprint", "balance", "statement_import_id"):
        op.drop_column("bank_transactions", col)
    op.execute("DROP POLICY IF EXISTS company_isolation ON bank_transaction_matches")
    op.drop_table("bank_transaction_matches")
    op.execute("DROP POLICY IF EXISTS company_isolation ON bank_statement_imports")
    op.drop_table("bank_statement_imports")
