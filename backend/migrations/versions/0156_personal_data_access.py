"""Personal details for the roles that need them, and four permission-matrix fixes.

docs/RBAC_SIMULATION_2026-12-29.md, F2 to F6 (decided 2026-12-29):

* **F2.** Personal details (email, phone, address, PAN, bank) are now masked on every route that
  returns them, not only on /registry (``app/core/field_masking.py``). They are shown to Sales
  Manager, Accounts Manager and Practice Manager on the sensitive doctypes those roles read, and to
  Company Secretary and Delegated CS Secretarial (the CS a business appoints), which also see the
  KYC tier (DIN, date of birth) on the secretarial records. Practice Accountant, Practice Preparer
  and the two delegated CA rungs mirror the managers (``scripts/seed.py`` ``_ROLE_MIRRORS``) and so
  see them too; Practice Viewer does not.
* **F3.** The sales and purchase roles read Tax Template (the order and invoice forms pick one);
  the accounts roles read Monthly Distribution (a Budget picks one).
* **F4.** Managers delete drafts of the transactions they cancel (``DELETE …/{id}`` refuses
  anything submitted). Data Migration keeps delete with System Manager.
* **F5.** Amend goes: no route ever checked it. The column stays, false everywhere.
* **F6.** Twelve role/doctype pairs had two global rows, because the unique constraint treated
  each NULL ``company_id`` as distinct. They are merged (any flag either row had, owner-only only
  if both were) and the constraint becomes ``NULLS NOT DISTINCT``.

``GRANTS`` is the difference between the seed's matrix before and after this change. erp's global
rows matched the old matrix exactly (checked 2026-12-29); ``tests/unit/test_migration_0156.py``
keeps ``GRANTS`` and the seed in step. Company copies of customised roles are left as their owners
set them, apart from amend.

Revision ID: 0156_personal_data_access
Revises: 0155_mobile_sign_in
Create Date: 2026-12-29
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0156_personal_data_access"
down_revision: Union[str, None] = "0155_mobile_sign_in"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

FLAGS = (
    "can_read", "can_write", "can_create", "can_delete", "can_submit", "can_cancel", "can_amend",
    "can_print", "can_email", "can_report", "can_read_pii", "can_read_restricted", "can_download",
    "can_export",
)

# role -> {actions added: doctypes}. Rows with "read" are new and inserted; the others add a flag
# to a row the role already has.
GRANTS: dict[str, dict[tuple[str, ...], tuple[str, ...]]] = {
    "Accounts Manager": {
        ("delete",): (
            "Journal Entry", "Payment Entry", "Payment Request", "Purchase Invoice",
        ),
        ("delete", "read_pii"): (
            "Sales Invoice",
        ),
        ("read",): (
            "Monthly Distribution",
        ),
        ("read_pii",): (
            "Address", "Bank", "Bank Account", "Business Contact", "Company", "Contact", "Customer",
            "Document Capture", "Income Tax Computation", "Practice Client", "Secretarial Entity",
            "Shareholder", "Supplier", "TDS Return",
        ),
    },
    "Accounts User": {
        ("read",): (
            "Monthly Distribution",
        ),
    },
    "Company Secretary": {
        ("read_pii",): (
            "Company", "Practice Client",
        ),
        ("read_pii", "read_restricted"): (
            "Secretarial Auditor", "Secretarial Beneficial Owner", "Secretarial Certified True Copy",
            "Secretarial DSC", "Secretarial Entity", "Secretarial Meeting", "Secretarial Member",
            "Secretarial Person",
        ),
    },
    "Delegated CA Bookkeeping": {
        ("read_pii",): (
            "Address", "Bank", "Bank Account", "Business Contact", "Company", "Contact", "Customer",
            "Document Capture", "Practice Client", "Sales Invoice", "Secretarial Entity", "Shareholder",
            "Supplier",
        ),
    },
    "Delegated CA Preparer": {
        ("read_pii",): (
            "Address", "Bank", "Bank Account", "Business Contact", "Company", "Contact", "Customer",
            "Document Capture", "Practice Client", "Sales Invoice", "Secretarial Entity", "Shareholder",
            "Supplier",
        ),
    },
    "Delegated CS Secretarial": {
        ("read_pii", "read_restricted"): (
            "Secretarial Auditor", "Secretarial Beneficial Owner", "Secretarial Certified True Copy",
            "Secretarial DSC", "Secretarial Entity", "Secretarial Meeting", "Secretarial Member",
            "Secretarial Person",
        ),
    },
    "Manufacturing Manager": {
        ("delete",): (
            "BOM", "Job Card", "Production Plan", "Quality Inspection", "Subcontract Job", "Work Order",
        ),
    },
    "Practice Accountant": {
        ("delete",): (
            "Delivery Note", "Journal Entry", "Material Request", "Payment Entry", "Payment Request",
            "Purchase Invoice", "Purchase Order", "Purchase Receipt", "Quotation", "Request for Quotation",
            "Sales Order", "Stock Entry", "Stock Reconciliation", "Supplier Quotation",
        ),
        ("delete", "read_pii"): (
            "Sales Invoice",
        ),
        ("read_pii",): (
            "Address", "Bank", "Bank Account", "Business Contact", "Company", "Contact", "Customer",
            "Document Capture", "Income Tax Computation", "Practice Client", "Secretarial Entity",
            "Shareholder", "Supplier", "TDS Return",
        ),
    },
    "Practice Manager": {
        ("read_pii",): (
            "Company", "Practice Client",
        ),
    },
    "Practice Preparer": {
        ("read_pii",): (
            "Address", "Bank", "Bank Account", "Business Contact", "Company", "Contact", "Customer",
            "Document Capture", "Income Tax Computation", "Practice Client", "Sales Invoice",
            "Secretarial Entity", "Shareholder", "Supplier", "TDS Return",
        ),
    },
    "Purchase Manager": {
        ("delete",): (
            "Material Request", "Purchase Invoice", "Purchase Order", "Purchase Receipt",
            "Request for Quotation", "Supplier Quotation",
        ),
        ("read",): (
            "Tax Template",
        ),
    },
    "Purchase User": {
        ("read",): (
            "Tax Template",
        ),
    },
    "Sales Manager": {
        ("delete",): (
            "Delivery Note", "Quotation", "Sales Order",
        ),
        ("delete", "read_pii"): (
            "Sales Invoice",
        ),
        ("read",): (
            "Tax Template",
        ),
        ("read_pii",): (
            "Address", "Business Contact", "Company", "Contact", "Customer", "Document Capture",
            "Shareholder",
        ),
    },
    "Sales User": {
        ("read",): (
            "Tax Template",
        ),
    },
    "Stock Manager": {
        ("delete",): (
            "Delivery Note", "Material Request", "Purchase Receipt", "Stock Entry", "Stock Reconciliation",
        ),
    },
}

# The (role, doctype) pairs whose global row carried amend before (restored on downgrade).
AMEND_ROWS: dict[str, tuple[str, ...]] = {
    "Accounts Manager": (
        "Data Migration", "Journal Entry", "Payment Entry", "Payment Request", "Purchase Invoice",
        "Sales Invoice",
    ),
    "Delegated CA Bookkeeping": (
        "Contribution Margin Plan", "Data Migration", "Delivery Note", "Journal Entry", "Material Request",
        "Payment Entry", "Payment Request", "Purchase Invoice", "Purchase Order", "Purchase Receipt",
        "Quotation", "Request for Quotation", "Sales Invoice", "Sales Order", "Stock Entry",
        "Stock Reconciliation", "Supplier Quotation",
    ),
    "Manufacturing Manager": (
        "BOM", "Job Card", "Production Plan", "Quality Inspection", "Subcontract Job", "Work Order",
    ),
    "Practice Accountant": (
        "Contribution Margin Plan", "Data Migration", "Delivery Note", "Journal Entry", "Material Request",
        "Payment Entry", "Payment Request", "Purchase Invoice", "Purchase Order", "Purchase Receipt",
        "Quotation", "Request for Quotation", "Sales Invoice", "Sales Order", "Stock Entry",
        "Stock Reconciliation", "Supplier Quotation",
    ),
    "Purchase Manager": (
        "Material Request", "Purchase Invoice", "Purchase Order", "Purchase Receipt",
        "Request for Quotation", "Supplier Quotation",
    ),
    "Sales Manager": (
        "Contribution Margin Plan", "Delivery Note", "Quotation", "Sales Invoice", "Sales Order",
    ),
    "Stock Manager": (
        "Delivery Note", "Material Request", "Purchase Receipt", "Stock Entry", "Stock Reconciliation",
    ),
}


# name -> (description after, description before). data/seeds/roles.json carries the new text.
DESCRIPTIONS: dict[str, tuple[str, str]] = {
    "Accounts Manager": (
        "Runs the books: journals, payments, invoices, budgets, banks, assets and tax computations, "
        "including cancelling them and deleting drafts; sees contact, PAN and bank details.",
        "Runs the books: journals, payments, invoices, budgets, banks, assets and tax computations, "
        "including cancelling and amending them.",
    ),
    "Accounts User": (
        "An accounts clerk: enters and submits journals, payments and invoices; cannot cancel or delete "
        "anything, and sees personal details hidden.",
        "An accounts clerk: enters and submits journals, payments and invoices; cannot cancel, amend or "
        "delete anything.",
    ),
    "Sales Manager": (
        "Runs sales: quotations, sales orders, deliveries and invoices, including cancelling them and "
        "deleting drafts; customers with their contact details, and pricing.",
        "Runs sales: quotations, sales orders, deliveries and invoices, including cancelling and amending "
        "them; customers and pricing.",
    ),
    "Sales User": (
        "A salesperson: raises quotations, sales orders and deliveries, and drafts invoices; cannot cancel "
        "or delete anything, and sees customers' contact details hidden.",
        "A salesperson: raises quotations, sales orders and deliveries, and drafts invoices; cannot cancel, "
        "amend or delete anything.",
    ),
    "Purchase Manager": (
        "Runs buying: material requests, RFQs, purchase orders, receipts and supplier invoices, including "
        "cancelling them and deleting drafts; suppliers, with their contact details hidden.",
        "Runs buying: material requests, RFQs, purchase orders, receipts and supplier invoices, including "
        "cancelling and amending them; suppliers.",
    ),
    "Purchase User": (
        "A buyer: raises material requests, RFQs, purchase orders and receipts, and drafts supplier "
        "invoices; cannot cancel or delete anything.",
        "A buyer: raises material requests, RFQs, purchase orders and receipts, and drafts supplier "
        "invoices; cannot cancel, amend or delete anything.",
    ),
    "Stock Manager": (
        "Runs the store: receipts, deliveries, stock entries and stock counts, including cancelling them "
        "and deleting drafts; items and price lists.",
        "Runs the store: receipts, deliveries, stock entries and stock counts, including cancelling them; "
        "items and price lists.",
    ),
    "Stock User": (
        "A store keeper: records receipts, deliveries, stock entries and stock counts; cannot cancel or "
        "delete anything.",
        "A store keeper: records receipts, deliveries, stock entries and stock counts; cannot cancel, "
        "amend or delete anything.",
    ),
    "Manufacturing User": (
        "On the shop floor: enters and submits work orders, job cards, stock entries and inspections; "
        "cannot cancel or delete anything.",
        "On the shop floor: enters and submits work orders, job cards, stock entries and inspections; "
        "cannot cancel, amend or delete anything.",
    ),
    "Company Secretary": (
        "Runs statutory records, registers, meetings and compliance, including cancelling and deleting "
        "them; sees directors' and members' personal and KYC details.",
        "Runs statutory records, registers, meetings and compliance, including cancelling and amending them.",
    ),
    "CS Associate": (
        "Prepares secretarial records and registers; cannot submit, cancel, waive obligations or issue "
        "certified copies. Personal and KYC details are hidden.",
        "Prepares secretarial records and registers; cannot submit, cancel, waive obligations or issue "
        "certified copies.",
    ),
    "CS Trainee": (
        "Reads secretarial records and registers, with personal and KYC details hidden; changes nothing.",
        "Reads secretarial records and registers; changes nothing.",
    ),
    "Compliance Reviewer": (
        "Reviews compliance: approves items and publishes statutory content; reads the other secretarial "
        "records, with personal and KYC details hidden.",
        "Reviews compliance: approves items and publishes statutory content; reads the other secretarial "
        "records.",
    ),
    "Delegated CS Secretarial": (
        "Projection of an engagement: full secretarial access to a client's entity, personal and KYC "
        "details included. Not assigned by hand.",
        "Projection of an engagement: full secretarial access to a client's entity. Not assigned by hand.",
    ),
    "Delegated CS Observer": (
        "Projection of a read-only engagement, with personal and KYC details hidden. Not assigned by hand.",
        "Projection of a read-only engagement. Not assigned by hand.",
    ),
    "Practice Viewer": (
        "Projected into a managed client's books for a staff member at View: reads, prints and reports, "
        "with personal details hidden. Not assigned by hand.",
        "Projected into a managed client's books for a staff member at View: reads, prints and reports. "
        "Not assigned by hand.",
    ),
    "Practice Preparer": (
        "Projected into a managed client's books for a staff member at Prepare: enters drafts; cannot "
        "submit, cancel or delete. Not assigned by hand.",
        "Projected into a managed client's books for a staff member at Prepare: enters drafts; cannot "
        "submit, cancel, amend or delete. Not assigned by hand.",
    ),
    "Delegated CA Preparer": (
        "Engagement projection for a firm member at Prepare on a bookkeeping grant: enters drafts in the "
        "client's books; cannot submit, cancel or delete. Not assigned by hand.",
        "Engagement projection for a firm member at Prepare on a bookkeeping grant: enters drafts in the "
        "client's books; cannot submit, cancel, amend or delete. Not assigned by hand.",
    ),
}


def grant_rows() -> list[tuple[str, str, frozenset[str]]]:
    return sorted(
        (role, doctype, frozenset(actions))
        for role, by_actions in GRANTS.items()
        for actions, doctypes in by_actions.items()
        for doctype in doctypes
    )


def _merge_duplicates() -> None:
    """One row per (role, doctype, company), NULL company counted once (F6)."""
    groups = (
        "SELECT role, doctype, company_id, (array_agg(id ORDER BY creation, id))[1] AS keep, "
        "bool_and(if_owner) AS if_owner, " + ", ".join(f"bool_or({f}) AS {f}" for f in FLAGS)
        + " FROM role_permissions GROUP BY role, doctype, company_id HAVING count(*) > 1"
    )
    assign = ", ".join(f"{f} = g.{f}" for f in FLAGS)
    op.execute(f"UPDATE role_permissions r SET if_owner = g.if_owner, {assign} FROM ({groups}) g WHERE r.id = g.keep")
    op.execute(
        f"DELETE FROM role_permissions r USING ({groups}) g WHERE r.role = g.role AND r.doctype = g.doctype "
        "AND r.company_id IS NOT DISTINCT FROM g.company_id AND r.id <> g.keep"
    )


def _set_descriptions(index: int) -> None:
    for name, texts in DESCRIPTIONS.items():
        op.execute(
            sa.text("UPDATE roles SET description = :description WHERE name = :name AND is_system")
            .bindparams(name=name, description=texts[index])
        )


def upgrade() -> None:
    _merge_duplicates()
    op.drop_constraint("uq_role_doctype_company", "role_permissions", type_="unique")
    op.execute(
        "ALTER TABLE role_permissions ADD CONSTRAINT uq_role_doctype_company "
        "UNIQUE NULLS NOT DISTINCT (role, doctype, company_id)"
    )
    op.execute("UPDATE role_permissions SET can_amend = false WHERE can_amend")
    for role, doctype, actions in grant_rows():
        flags = sorted(f"can_{a}" for a in actions)
        if "read" in actions:
            op.execute(
                sa.text(
                    f"INSERT INTO role_permissions (id, role, doctype, company_id, {', '.join(flags)}) "
                    f"SELECT gen_random_uuid(), :role, :doctype, NULL, {', '.join('true' for _ in flags)} "
                    "WHERE EXISTS (SELECT 1 FROM roles WHERE name = :role) "
                    "ON CONFLICT ON CONSTRAINT uq_role_doctype_company DO UPDATE SET "
                    + ", ".join(f"{f} = true" for f in flags)
                ).bindparams(role=role, doctype=doctype)
            )
        else:
            op.execute(
                sa.text(
                    f"UPDATE role_permissions SET {', '.join(f'{f} = true' for f in flags)} "
                    "WHERE role = :role AND doctype = :doctype AND company_id IS NULL"
                ).bindparams(role=role, doctype=doctype)
            )
    _set_descriptions(0)


def downgrade() -> None:
    """Takes the grants back and puts amend where the seed had it. Merged duplicates stay merged."""
    _set_descriptions(1)
    for role, doctype, actions in grant_rows():
        flags = sorted(f"can_{a}" for a in actions)
        op.execute(
            sa.text(
                f"UPDATE role_permissions SET {', '.join(f'{f} = false' for f in flags)} "
                "WHERE role = :role AND doctype = :doctype AND company_id IS NULL"
            ).bindparams(role=role, doctype=doctype)
        )
        if "read" in actions:
            op.execute(
                sa.text(
                    "DELETE FROM role_permissions WHERE role = :role AND doctype = :doctype "
                    f"AND company_id IS NULL AND NOT ({' OR '.join(FLAGS)})"
                ).bindparams(role=role, doctype=doctype)
            )
    for role, doctypes in AMEND_ROWS.items():
        op.execute(
            sa.text(
                "UPDATE role_permissions SET can_amend = true "
                "WHERE role = :role AND doctype IN :doctypes AND company_id IS NULL"
            ).bindparams(sa.bindparam("doctypes", value=doctypes, expanding=True), role=role)
        )
    op.drop_constraint("uq_role_doctype_company", "role_permissions", type_="unique")
    op.create_unique_constraint("uq_role_doctype_company", "role_permissions", ["role", "doctype", "company_id"])
