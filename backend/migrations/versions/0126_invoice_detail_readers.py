"""Accounts and Purchase roles may read Address, Contact and Terms Template.

Every invoice shows its party's address and contact and the terms printed on it, but
only the Selling roles could read those masters. A bookkeeper (Accounts User) opening
an invoice got three silent 403s. The grant is read only; PII fields stay masked
(no ``can_read_pii``). New databases get it from the descriptors through
``scripts/seed.py``; this applies it to existing ones.

Revision ID: 0126_invoice_detail_readers
Revises: 0125_account_links
Create Date: 2026-12-04
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0126_invoice_detail_readers"
down_revision: Union[str, None] = "0125_account_links"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

ROLES = ("Accounts Manager", "Accounts User", "Purchase Manager", "Purchase User")
DOCTYPES = ("Address", "Contact", "Terms Template")


def upgrade() -> None:
    for role in ROLES:
        for doctype in DOCTYPES:
            params = {"role": role, "doctype": doctype}
            op.execute(
                sa.text(
                    "UPDATE role_permissions SET can_read = true "
                    "WHERE role = :role AND doctype = :doctype AND company_id IS NULL"
                ).bindparams(**params)
            )
            op.execute(
                sa.text(
                    "INSERT INTO role_permissions (id, role, doctype, company_id, can_read) "
                    "SELECT gen_random_uuid(), :role, :doctype, NULL, true "
                    # On a fresh database roles are seeded after migrating (scripts/seed.py
                    # grants this from the descriptors), so there is nothing to add to yet.
                    "WHERE EXISTS (SELECT 1 FROM roles WHERE name = :role) "
                    "AND NOT EXISTS (SELECT 1 FROM role_permissions WHERE role = :role "
                    "AND doctype = :doctype AND company_id IS NULL)"
                ).bindparams(**params)
            )


def downgrade() -> None:
    # Rows that carry nothing but this read go; any other row keeps its other flags.
    for role in ROLES:
        for doctype in DOCTYPES:
            params = {"role": role, "doctype": doctype}
            op.execute(
                sa.text(
                    "DELETE FROM role_permissions WHERE role = :role AND doctype = :doctype "
                    "AND company_id IS NULL AND can_read AND NOT (can_write OR can_create OR "
                    "can_delete OR can_submit OR can_cancel OR can_amend OR can_print OR can_email "
                    "OR can_report OR can_read_pii OR can_read_restricted OR can_download OR can_export)"
                ).bindparams(**params)
            )
            op.execute(
                sa.text(
                    "UPDATE role_permissions SET can_read = false "
                    "WHERE role = :role AND doctype = :doctype AND company_id IS NULL"
                ).bindparams(**params)
            )
