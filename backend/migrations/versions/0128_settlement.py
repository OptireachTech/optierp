"""Settlement: every part of an invoice closes (docs/BANK_RECONCILIATION_SETTLEMENT_PLAN.md §3).

* ``customers`` gain what they withhold when they pay us: ``tds_category_id`` (income-tax
  TDS, on the taxable value), ``tan`` (to find it in Form 26AS), ``deducts_gst_tds``
  (s.51 CGST Act, government buyers) and ``is_ecommerce_operator`` (s.52 TCS + 194-O).
* ``suppliers`` gain ``tax_withholding_category_id``: the TDS their bills default to.
* ``payment_terms_templates`` gain early-payment discount terms (``discount_percentage``
  within ``discount_days``, booked as a GST credit note or a financial discount) and late
  interest (``interest_rate`` % a year after ``interest_grace_days``).
* ``payment_entry_deductions`` say what each deduction is (``kind``), which invoice it
  belongs to, the TDS section/rate/base, the GST inside it, the document it created (a
  credit note, an interest invoice) and when its loop closed (seen in 26AS, credited to
  the GST cash ledger, retention released).
* ``tax_payments``: a TDS, TCS or GST deposit made from the bank, with its challan
  identifiers. RLS ``company_isolation`` with FORCE.

Revision ID: 0128_settlement
Revises: 0127_bank_statements_and_matches
Create Date: 2026-12-07
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision: str = "0128_settlement"
down_revision: Union[str, None] = "0127_bank_statements_and_matches"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_POLICY = "USING (company_id = NULLIF(current_setting('app.company_id', true), '')::uuid)"

_DEDUCTION_COLUMNS = (
    ("kind", sa.String(30)),
    ("reference_doctype", sa.String(60)),
    ("reference_id", UUID(as_uuid=True)),
    ("section_code", sa.String(20)),
    ("rate", sa.Numeric(8, 4)),
    ("base_amount", sa.Numeric(21, 6)),
    ("created_doctype", sa.String(60)),
    ("created_id", UUID(as_uuid=True)),
    ("closed_on", sa.Date()),
    ("closure_ref", sa.String(140)),
)


def upgrade() -> None:
    op.add_column("customers", sa.Column(
        "tds_category_id", UUID(as_uuid=True),
        sa.ForeignKey("tax_withholding_categories.id", ondelete="SET NULL"), nullable=True))
    op.add_column("customers", sa.Column("tan", sa.String(10), nullable=True))
    op.add_column("customers", sa.Column(
        "deducts_gst_tds", sa.Boolean(), nullable=False, server_default=sa.text("false")))
    op.add_column("customers", sa.Column(
        "is_ecommerce_operator", sa.Boolean(), nullable=False, server_default=sa.text("false")))
    op.add_column("suppliers", sa.Column(
        "tax_withholding_category_id", UUID(as_uuid=True),
        sa.ForeignKey("tax_withholding_categories.id", ondelete="SET NULL"), nullable=True))

    op.add_column("payment_terms_templates", sa.Column(
        "discount_percentage", sa.Numeric(8, 4), nullable=False, server_default=sa.text("0")))
    op.add_column("payment_terms_templates", sa.Column(
        "discount_days", sa.Integer(), nullable=False, server_default=sa.text("0")))
    op.add_column("payment_terms_templates", sa.Column(
        "discount_gst_mode", sa.String(20), nullable=False, server_default=sa.text("'Credit Note'")))
    op.add_column("payment_terms_templates", sa.Column(
        "interest_rate", sa.Numeric(8, 4), nullable=False, server_default=sa.text("0")))
    op.add_column("payment_terms_templates", sa.Column(
        "interest_grace_days", sa.Integer(), nullable=False, server_default=sa.text("0")))

    for name, type_ in _DEDUCTION_COLUMNS:
        op.add_column("payment_entry_deductions", sa.Column(name, type_, nullable=True))
    op.add_column("payment_entry_deductions", sa.Column(
        "gst_amount", sa.Numeric(21, 6), nullable=False, server_default=sa.text("0")))
    op.add_column("payment_entry_deductions", sa.Column(
        "gst_account_id", UUID(as_uuid=True), sa.ForeignKey("accounts.id"), nullable=True))
    op.create_index("ix_payment_entry_deductions_kind", "payment_entry_deductions", ["kind", "closed_on"])

    op.create_table(
        "tax_payments",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("creation", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("modified", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("docstatus", sa.SmallInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("owner", UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("modified_by", UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("company_id", UUID(as_uuid=True), sa.ForeignKey("companies.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("kind", sa.String(10), nullable=False),  # TDS | TCS | GST
        sa.Column("payment_date", sa.Date(), nullable=False),
        sa.Column("period_from", sa.Date(), nullable=False),
        sa.Column("period_to", sa.Date(), nullable=False),
        sa.Column("section_code", sa.String(20), nullable=True),
        sa.Column("challan_no", sa.String(40), nullable=True),  # challan serial / CPIN
        sa.Column("bsr_code", sa.String(20), nullable=True),
        sa.Column("cin", sa.String(40), nullable=True),
        sa.Column("amount", sa.Numeric(21, 6), nullable=False),
        sa.Column("heads", JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("bank_transaction_id", UUID(as_uuid=True),
                  sa.ForeignKey("bank_transactions.id", ondelete="SET NULL"), nullable=True),
        sa.Column("journal_entry_id", UUID(as_uuid=True), nullable=True),
        sa.Column("remarks", sa.String(300), nullable=True),
    )
    op.create_index("ix_tax_payments_company_id", "tax_payments", ["company_id"])
    op.create_index("ix_tax_payments_kind_period", "tax_payments", ["company_id", "kind", "period_to"])
    op.execute("ALTER TABLE tax_payments ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE tax_payments FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY company_isolation ON tax_payments {_POLICY}")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON tax_payments TO erp_app")


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS company_isolation ON tax_payments")
    op.drop_table("tax_payments")
    op.drop_index("ix_payment_entry_deductions_kind", table_name="payment_entry_deductions")
    op.drop_column("payment_entry_deductions", "gst_account_id")
    op.drop_column("payment_entry_deductions", "gst_amount")
    for name, _type in reversed(_DEDUCTION_COLUMNS):
        op.drop_column("payment_entry_deductions", name)
    for col in ("interest_grace_days", "interest_rate", "discount_gst_mode", "discount_days",
                "discount_percentage"):
        op.drop_column("payment_terms_templates", col)
    op.drop_column("suppliers", "tax_withholding_category_id")
    for col in ("is_ecommerce_operator", "deducts_gst_tds", "tan", "tds_category_id"):
        op.drop_column("customers", col)
