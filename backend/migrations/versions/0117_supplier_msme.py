"""Supplier MSME category and Udyam number.

Payments to Micro and Small suppliers are due within 45 days under the MSMED Act, and s.43B(h)
of the Income-tax Act disallows the expense if it is paid later. The MSME 45-day tracker report
needs to know which suppliers are Micro or Small, so the supplier master records the category
and the Udyam registration number. Both are optional; existing suppliers are untouched.

NOTE: on feat/secretarial-complete this revision follows 0116_csr2_applicability. When that branch and this
one are merged, change down_revision to "0116_csr2_applicability" so the chain keeps a single head.

Revision ID: 0117_supplier_msme
Revises: 0102_data_migration_rename
Create Date: 2026-10-29
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0117_supplier_msme"
down_revision: Union[str, None] = "0102_data_migration_rename"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("suppliers", sa.Column("msme_category", sa.String(length=10), nullable=True))
    op.add_column("suppliers", sa.Column("udyam_number", sa.String(length=30), nullable=True))


def downgrade() -> None:
    op.drop_column("suppliers", "udyam_number")
    op.drop_column("suppliers", "msme_category")
