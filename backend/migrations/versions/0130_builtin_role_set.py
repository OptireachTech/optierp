"""Complete the built-in role set: Manufacturing User and Viewer.

docs/USER_AND_ACCESS_MANAGEMENT_PLAN.md Phase 1.

* **Manufacturing User** is the user half of the manufacturing pair (the module had only a
  Manager): enters and submits work orders, job cards, stock entries and quality inspections,
  reads BOMs, production plans and subcontract jobs, and reads the items, warehouses and
  accounts those forms pick from. It cancels, amends and sets up nothing.
* **Viewer** reads, reports on and prints every record of the business modules (sales,
  purchase, stock, manufacturing, accounts, taxation, assets) and changes nothing. No PII or
  restricted fields (they stay masked), no export, nothing secretarial or administrative.

New databases get the same rows from ``scripts/seed.py`` (Viewer's from the permission
catalogue); ``tests/unit/test_role_classification.py`` keeps the two in step.

Revision ID: 0130_builtin_role_set
Revises: 0129_role_classification
Create Date: 2026-12-08
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0130_builtin_role_set"
down_revision: Union[str, None] = "0129_role_classification"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# name -> (description, kind, module, level, assignable)
ROLES = {
    "Manufacturing User": ("Enter and submit work orders, job cards, stock entries and inspections",
                           "module", "manufacturing", "user", True),
    "Viewer": ("Read and print every business record; change nothing", "extra", None, None, True),
}

_TXN_USER = ("read", "write", "create", "submit", "print", "email", "report")
_READ_REPORT = ("read", "report")
_READ_REPORT_PRINT = ("read", "report", "print")

# role -> {actions: doctypes}
GRANTS: dict[str, dict[tuple[str, ...], tuple[str, ...]]] = {
    "Manufacturing User": {
        _TXN_USER: ("Work Order", "Job Card", "Stock Entry", "Quality Inspection"),
        _READ_REPORT_PRINT: ("BOM", "Production Plan", "Subcontract Job"),
        _READ_REPORT: ("Routing", "Operation", "Workstation"),
        ("read",): ("Item", "Warehouse", "Account", "Company"),
    },
    "Viewer": {
        _READ_REPORT: (
            "Account", "Asset Category", "Asset Maintenance", "Bank", "Bank Account", "Bank Transaction",
            "Batch", "Blanket Order", "Campaign", "Cost Center", "Coupon Code", "Currency Exchange",
            "Customer", "Customer Group", "Dunning Type", "Fiscal Year", "Item", "Item Alternative",
            "Item Group", "Item Price", "Item Tax Template", "Location", "Mode of Payment",
            "Monthly Distribution", "Operation", "Payment Terms Template", "Price List", "Pricing Rule",
            "Product Bundle", "Promotional Scheme", "Recurring Commitment", "Routing", "Sales Partner",
            "Sales Person", "Serial No", "Service Credit", "Share Type", "Shareholder", "Shipping Rule",
            "Stock Ledger Entry", "Subscription", "Subscription Plan", "Supplier", "Supplier Group",
            "Tax Category", "Tax Template", "Tax Withholding Category", "Terms Template", "Territory",
            "UOM", "UTM Source", "Warehouse", "Workstation",
        ),
        _READ_REPORT_PRINT: (
            "Asset", "BOM", "Budget", "Contribution Margin Plan", "Delivery Note", "GL Entry", "GST Return",
            "Income Tax Computation", "Job Card", "Journal Entry", "Material Request", "Payment Entry",
            "Payment Request", "Period Closing Voucher", "Production Plan", "Purchase Invoice",
            "Purchase Order", "Purchase Receipt", "Quality Inspection", "Quotation", "Request for Quotation",
            "Sales Invoice", "Sales Order", "Share Transfer", "Stock Entry", "Stock Reconciliation",
            "Subcontract Job", "Supplier Quotation", "TDS Return", "Work Order",
        ),
        ("read",): ("Company", "Currency", "Address", "Contact"),
    },
}


def grant_rows() -> set[tuple[str, str, frozenset[str]]]:
    return {
        (role, doctype, frozenset(actions))
        for role, by_actions in GRANTS.items()
        for actions, doctypes in by_actions.items()
        for doctype in doctypes
    }


def upgrade() -> None:
    for name, (description, kind, module, level, assignable) in ROLES.items():
        op.execute(
            sa.text(
                "INSERT INTO roles (id, name, description, is_system, kind, module, level, assignable) "
                "VALUES (gen_random_uuid(), :name, :description, true, :kind, :module, :level, :assignable) "
                "ON CONFLICT (name) DO UPDATE SET kind = EXCLUDED.kind, module = EXCLUDED.module, "
                "level = EXCLUDED.level, assignable = EXCLUDED.assignable"
            ).bindparams(name=name, description=description, kind=kind, module=module, level=level,
                         assignable=assignable)
        )
    for role, doctype, actions in sorted(grant_rows(), key=lambda r: (r[0], r[1])):
        flags = sorted(f"can_{a}" for a in actions)
        sets = ", ".join(f"{f} = true" for f in flags)
        params = {"role": role, "doctype": doctype}
        op.execute(
            sa.text(
                f"UPDATE role_permissions SET {sets} "
                "WHERE role = :role AND doctype = :doctype AND company_id IS NULL"
            ).bindparams(**params)
        )
        op.execute(
            sa.text(
                f"INSERT INTO role_permissions (id, role, doctype, company_id, {', '.join(flags)}) "
                f"SELECT gen_random_uuid(), :role, :doctype, NULL, {', '.join('true' for _ in flags)} "
                "WHERE NOT EXISTS (SELECT 1 FROM role_permissions WHERE role = :role AND doctype = :doctype "
                "AND company_id IS NULL)"
            ).bindparams(**params)
        )


def downgrade() -> None:
    names = tuple(ROLES)
    for table, column in (("role_permissions", "role"), ("user_roles", "role"), ("roles", "name")):
        op.execute(sa.text(f"DELETE FROM {table} WHERE {column} IN :names").bindparams(
            sa.bindparam("names", value=names, expanding=True)))
