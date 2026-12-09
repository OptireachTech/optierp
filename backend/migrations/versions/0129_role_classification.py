"""Classify roles (kind, module, level, assignable) and grant prerequisite reads.

docs/USER_AND_ACCESS_MANAGEMENT_PLAN.md Phase 0.

1. ``roles`` gains ``kind``, ``module``, ``level`` and ``assignable``, so screens can show
   built-in roles as a module grid and the services can refuse to hand out a delegated or
   projected role (those are only ever written by engagement / assignment code; one assigned
   by hand is explained by no grant and is deleted at the next resync). New databases get
   the same values from ``data/seeds/roles.json`` through ``scripts/seed.py``; the table
   below must stay in step with it. Roles not listed (a tenant's own, made through
   ``POST /roles``) keep the defaults: kind ``extra``, assignable.
2. Prerequisite reads found by ``tests/unit/test_permission_catalogue.py``: a Stock User
   could raise a Delivery Note but not read the customer list, a Manufacturing Manager could
   make a Work Order but not read items or warehouses, an Accounts Manager could edit a
   customer but not read its group or territory. Read only; PII stays masked.

Revision ID: 0129_role_classification
Revises: 0128_settlement
Create Date: 2026-12-08
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0129_role_classification"
down_revision: Union[str, None] = "0128_settlement"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# name -> (kind, module, level, assignable). Delegated roles are matched by prefix below.
CLASSIFICATION = {
    "System Manager": ("owner", None, None, True),
    "Accounts Manager": ("module", "accounting", "manager", True),
    "Accounts User": ("module", "accounting", "user", True),
    "Stock Manager": ("module", "stock", "manager", True),
    "Stock User": ("module", "stock", "user", True),
    "Purchase Manager": ("module", "buying", "manager", True),
    "Purchase User": ("module", "buying", "user", True),
    "Sales Manager": ("module", "selling", "manager", True),
    "Sales User": ("module", "selling", "user", True),
    "Manufacturing Manager": ("module", "manufacturing", "manager", True),
    "Company Secretary": ("module", "secretarial", "manager", True),
    "CS Associate": ("module", "secretarial", "user", True),
    "CS Trainee": ("extra", "secretarial", None, True),
    "Compliance Reviewer": ("extra", "secretarial", None, True),
    "Practice Staff": ("practice", "practice", None, True),
    "Practice Accountant": ("projected", None, None, False),
    "HR Manager": ("inactive", None, None, False),
    "HR User": ("inactive", None, None, False),
    "Projects Manager": ("inactive", None, None, False),
    "Quality Manager": ("inactive", None, None, False),
    "Support Team": ("inactive", None, None, False),
    "Employee": ("inactive", None, None, False),
}

PREREQUISITE_READS = {
    "Stock User": ("Customer", "Supplier", "Address", "Contact", "Company"),
    "Stock Manager": ("Customer", "Supplier", "Address", "Contact", "Company"),
    "Manufacturing Manager": ("Item", "Warehouse", "Supplier", "Account", "Company"),
    "Accounts Manager": ("Customer Group", "Territory", "Supplier Group"),
    # Baseline: every assignable role reads the company (permission_catalogue.BASELINE_READ).
    **{role: ("Company",) for role in (
        "Purchase Manager", "Purchase User", "Sales Manager", "Sales User", "Company Secretary",
        "CS Associate", "CS Trainee", "Compliance Reviewer", "Practice Staff",
    )},
}

_OTHER_FLAGS = (
    "can_write OR can_create OR can_delete OR can_submit OR can_cancel OR can_amend OR can_print OR "
    "can_email OR can_report OR can_read_pii OR can_read_restricted OR can_download OR can_export"
)


def upgrade() -> None:
    op.add_column("roles", sa.Column("kind", sa.String(20), nullable=False, server_default=sa.text("'extra'")))
    op.add_column("roles", sa.Column("module", sa.String(30), nullable=True))
    op.add_column("roles", sa.Column("level", sa.String(10), nullable=True))
    op.add_column("roles", sa.Column("assignable", sa.Boolean(), nullable=False, server_default=sa.text("true")))
    op.create_check_constraint(
        "ck_roles_kind", "roles",
        "kind IN ('owner', 'module', 'extra', 'practice', 'delegated', 'projected', 'inactive')",
    )
    op.create_check_constraint("ck_roles_level", "roles", "level IS NULL OR level IN ('manager', 'user')")

    for name, (kind, module, level, assignable) in CLASSIFICATION.items():
        op.execute(
            sa.text(
                "UPDATE roles SET kind = :kind, module = :module, level = :level, assignable = :assignable "
                "WHERE name = :name"
            ).bindparams(name=name, kind=kind, module=module, level=level, assignable=assignable)
        )
    op.execute("UPDATE roles SET kind = 'delegated', assignable = false WHERE name LIKE 'Delegated %'")

    for role, doctypes in PREREQUISITE_READS.items():
        for doctype in doctypes:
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
                    "WHERE EXISTS (SELECT 1 FROM roles WHERE name = :role) AND NOT EXISTS ("
                    "SELECT 1 FROM role_permissions WHERE role = :role AND doctype = :doctype "
                    "AND company_id IS NULL)"
                ).bindparams(**params)
            )


def downgrade() -> None:
    # A row that carries nothing but this read goes; any other row keeps its other flags. A read
    # the role held before 0129 cannot be told apart and is left in place.
    for role, doctypes in PREREQUISITE_READS.items():
        for doctype in doctypes:
            op.execute(
                sa.text(
                    "DELETE FROM role_permissions WHERE role = :role AND doctype = :doctype "
                    f"AND company_id IS NULL AND can_read AND NOT ({_OTHER_FLAGS})"
                ).bindparams(role=role, doctype=doctype)
            )
    op.drop_constraint("ck_roles_level", "roles", type_="check")
    op.drop_constraint("ck_roles_kind", "roles", type_="check")
    for column in ("assignable", "level", "module", "kind"):
        op.drop_column("roles", column)
