"""Role descriptions that say who each built-in role is for and what it may do.

docs/USER_AND_ACCESS_MANAGEMENT_PLAN.md §21. The New User form and the Team dialogs show these
under each role; the old ones ("Manage sales") did not help anyone choose, and CS Trainee's
("draft entries") was wrong: the role only reads. Each line was checked against what the role
grants by default (``POST /organisation/access-preview`` shows the effect, a company's own copy
included). ``data/seeds/roles.json`` carries the same text for a new database.

Revision ID: 0134_role_descriptions
Revises: 0133_own_document_scopes
Create Date: 2026-12-11
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0134_role_descriptions"
down_revision: Union[str, None] = "0133_own_document_scopes"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

DESCRIPTIONS = {
    "System Manager": "The owner: everything in every module, plus people, roles, settings and advisors.",
    "Accounts Manager": "Runs the books: journals, payments, invoices, budgets, banks, assets and tax computations, including cancelling and amending them.",
    "Accounts User": "An accounts clerk: enters and submits journals, payments and invoices; cannot cancel, amend or delete anything.",
    "Sales Manager": "Runs sales: quotations, sales orders, deliveries and invoices, including cancelling and amending them; customers and pricing.",
    "Sales User": "A salesperson: raises quotations, sales orders and deliveries, and drafts invoices; cannot cancel, amend or delete anything.",
    "Purchase Manager": "Runs buying: material requests, RFQs, purchase orders, receipts and supplier invoices, including cancelling and amending them; suppliers.",
    "Purchase User": "A buyer: raises material requests, RFQs, purchase orders and receipts, and drafts supplier invoices; cannot cancel, amend or delete anything.",
    "Stock Manager": "Runs the store: receipts, deliveries, stock entries and stock counts, including cancelling them; items and price lists.",
    "Stock User": "A store keeper: records receipts, deliveries, stock entries and stock counts; cannot cancel, amend or delete anything.",
    "Manufacturing Manager": "Runs production: BOMs, production plans, work orders, job cards and inspections, including cancelling them; routings and workstations.",
    "Manufacturing User": "On the shop floor: enters and submits work orders, job cards, stock entries and inspections; cannot cancel, amend or delete anything.",
    "Company Secretary": "Runs statutory records, registers, meetings and compliance, including cancelling and amending them.",
    "CS Associate": "Prepares secretarial records and registers; cannot submit, cancel, waive obligations or issue certified copies.",
    "CS Trainee": "Reads secretarial records and registers; changes nothing.",
    "Compliance Reviewer": "Reviews compliance: approves items and publishes statutory content; reads the other secretarial records.",
    "Viewer": "Reads, prints and reports on every business record; changes nothing.",
}

PREVIOUS = {
    "System Manager": "Full administrative access (superuser)",
    "Accounts Manager": "Manage accounting masters and transactions",
    "Accounts User": "Create accounting transactions",
    "Stock Manager": "Manage inventory masters and transactions",
    "Stock User": "Create stock transactions",
    "Purchase Manager": "Manage procurement",
    "Purchase User": "Create purchase documents",
    "Sales Manager": "Manage sales",
    "Sales User": "Create sales documents",
    "Manufacturing Manager": "Manage BOMs and work orders",
    "Manufacturing User": "Enter and submit work orders, job cards, stock entries and inspections",
    "Company Secretary": "Manage statutory records, registers and compliance (Module 13)",
    "CS Associate": "Create and edit secretarial records; cannot waive obligations or issue certified copies",
    "CS Trainee": "Read secretarial records and draft entries",
    "Compliance Reviewer": "Review and publish statutory content; approve compliance completion",
    "Viewer": "Read and print every business record; change nothing",
}


def _apply(descriptions: dict[str, str]) -> None:
    for name, description in descriptions.items():
        op.execute(
            sa.text("UPDATE roles SET description = :description WHERE name = :name AND is_system")
            .bindparams(name=name, description=description)
        )


def upgrade() -> None:
    _apply(DESCRIPTIONS)


def downgrade() -> None:
    _apply(PREVIOUS)
