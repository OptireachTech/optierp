"""The permission catalogue: every document type the permission matrix knows, by module.

docs/USER_AND_ACCESS_MANAGEMENT_PLAN.md §6.2. ``role_permissions.doctype`` is a free string,
so until now nothing said which module a doctype belongs to, which actions make sense on it,
or what else a person must be able to *read* to use it. This module is that list. It is read
by:

* the Team screen and the launcher (which modules a person can reach),
* the role editor (grouping, which action boxes to show, prerequisites),
* ``tests/unit/test_permission_catalogue.py``, which fails when a doctype is checked anywhere
  in the code but missing here, or when a built-in role can create or change a document but
  cannot read what that document's screen needs (the gap migrations 0126 and 0129 closed).

``needs_read`` lists the masters a person picks from while *creating or changing* the
document (its link fields), not everything the record touches: an Accounts User must pick a
customer on a Sales Invoice, but a Sales User does not need the chart of accounts to raise
one because the receivable account is defaulted from the company.
"""

from __future__ import annotations

from dataclasses import dataclass

# Module keys match the launcher tiles (frontend/src/views/dashboard/LauncherView.vue).
MODULES: dict[str, str] = {
    "selling": "Sales",
    "buying": "Purchase",
    "stock": "Inventory",
    "manufacturing": "Manufacturing",
    "accounting": "Accounts",
    "taxation": "Taxation",
    "assets": "Assets",
    "secretarial": "Secretarial",
    "data_migration": "Data Migration",
    "practice": "Practice",
    "setup": "Setup",
}

BASE_ACTIONS = ("read", "write", "create", "delete", "print", "email", "report", "download", "export")
# No "amend": no route ever checked it, and amending is cancelling and entering the document
# again (docs/RBAC_SIMULATION_2026-12-29.md, F5). The column stays in role_permissions, unused.
DOCUMENT_ACTIONS = ("submit", "cancel")
# The actions that change a document. A role holding any of these needs `needs_read`.
CHANGING_ACTIONS = frozenset({"write", "create", "submit"})
# What every role a person can be given must read, whatever its module: nearly every form
# shows or picks the company (a Stock User's Delivery Note had an empty Company field).
BASELINE_READ: tuple[str, ...] = ("Company",)


@dataclass(frozen=True)
class CatalogueEntry:
    doctype: str
    module: str
    # Submittable documents have a draft → submitted → cancelled life (docstatus) and so the
    # submit / cancel actions; masters and settings do not.
    submittable: bool = False
    needs_read: tuple[str, ...] = ()
    # Holds personal data (PAN, phone, bank details, DIN…), or guards a route that returns
    # some: the editor offers the PII / restricted toggles on it (Privacy Phase 1), and
    # tests/unit/test_field_masking.py fails when a guarding doctype is not marked.
    sensitive: bool = False

    @property
    def actions(self) -> tuple[str, ...]:
        return BASE_ACTIONS + (DOCUMENT_ACTIONS if self.submittable else ())


def _e(doctype: str, module: str, *, sub: bool = False, needs: tuple[str, ...] = (), pii: bool = False) -> CatalogueEntry:
    return CatalogueEntry(doctype, module, sub, needs, pii)


# The order and invoice forms pick a sales / purchase tax template (GET /tax-templates).
_SALES_DOC = ("Customer", "Item", "Address", "Contact", "Terms Template", "Payment Terms Template",
              "Tax Category", "Item Tax Template", "Tax Template")
_PURCHASE_DOC = ("Supplier", "Item", "Address", "Contact", "Terms Template", "Payment Terms Template",
                 "Tax Category", "Item Tax Template", "Tax Template")

_SECRETARIAL_DOCTYPES = (
    "Approval", "Auditor", "Beneficial Owner", "Capital Event", "Certified True Copy", "Charge",
    "Circular Resolution", "Committee", "Compliance Item", "Compliance Rule", "DSC", "Document",
    "Entity", "Filing", "Financial Facts", "Group Link", "Meeting", "Member", "Person",
    "Related Party", "Share Certificate", "Share Transfer", "Task", "s.186 Entry",
)
_SECRETARIAL_PII = frozenset({
    "Auditor", "Beneficial Owner", "Certified True Copy", "DSC", "Entity", "Meeting", "Member", "Person",
})

_ENTRIES: tuple[CatalogueEntry, ...] = (
    # --- Sales ---------------------------------------------------------------------------
    _e("Quotation", "selling", sub=True, needs=_SALES_DOC),
    _e("Sales Order", "selling", sub=True, needs=(*_SALES_DOC, "Warehouse")),
    _e("Customer", "selling", needs=("Customer Group", "Territory"), pii=True),
    _e("Customer Group", "selling"),
    _e("Territory", "selling"),
    _e("Sales Person", "selling"),
    _e("Sales Partner", "selling"),
    _e("Campaign", "selling"),
    _e("Business Contact", "selling", pii=True),
    _e("UTM Source", "selling"),
    _e("Coupon Code", "selling"),
    _e("Pricing Rule", "selling"),
    _e("Promotional Scheme", "selling"),
    _e("Shipping Rule", "selling"),
    _e("Contribution Margin Plan", "selling", sub=True),
    _e("Blanket Order", "selling"),
    _e("Monthly Distribution", "selling"),
    # --- Purchase ------------------------------------------------------------------------
    _e("Material Request", "buying", sub=True, needs=("Item", "Warehouse")),
    _e("Request for Quotation", "buying", sub=True, needs=("Supplier", "Item")),
    _e("Supplier Quotation", "buying", sub=True, needs=_PURCHASE_DOC),
    _e("Purchase Order", "buying", sub=True, needs=(*_PURCHASE_DOC, "Warehouse")),
    _e("Supplier", "buying", needs=("Supplier Group",), pii=True),
    _e("Supplier Group", "buying"),
    # --- Inventory -----------------------------------------------------------------------
    _e("Item", "stock"),
    _e("Item Group", "stock"),
    _e("Item Price", "stock"),
    _e("Price List", "stock"),
    _e("Item Alternative", "stock"),
    _e("Product Bundle", "stock"),
    _e("Warehouse", "stock"),
    _e("UOM", "stock"),
    _e("Batch", "stock"),
    _e("Serial No", "stock"),
    _e("Service Credit", "stock"),
    _e("Stock Entry", "stock", sub=True, needs=("Item", "Warehouse")),
    _e("Stock Reconciliation", "stock", sub=True, needs=("Item", "Warehouse")),
    _e("Stock Ledger Entry", "stock"),
    _e("Delivery Note", "stock", sub=True, needs=("Customer", "Item", "Warehouse", "Address", "Contact")),
    _e("Purchase Receipt", "stock", sub=True, needs=("Supplier", "Item", "Warehouse", "Address", "Contact")),
    _e("Quality Inspection", "stock", sub=True, needs=("Item",)),
    # --- Manufacturing -------------------------------------------------------------------
    _e("BOM", "manufacturing", sub=True, needs=("Item", "Operation", "Workstation")),
    _e("Work Order", "manufacturing", sub=True, needs=("Item", "BOM", "Warehouse", "Account")),
    _e("Job Card", "manufacturing", sub=True, needs=("Work Order", "Operation", "Workstation")),
    _e("Production Plan", "manufacturing", sub=True, needs=("Item", "BOM", "Warehouse")),
    _e("Routing", "manufacturing", needs=("Operation", "Workstation")),
    _e("Operation", "manufacturing", needs=("Workstation",)),
    _e("Workstation", "manufacturing"),
    _e("Subcontract Job", "manufacturing", sub=True, needs=("Supplier", "Item", "Warehouse")),
    # --- Accounts (incl. banking) --------------------------------------------------------
    # pii: statements of account and dunning letters show the customer's email.
    _e("Sales Invoice", "accounting", sub=True, needs=_SALES_DOC, pii=True),
    _e("Purchase Invoice", "accounting", sub=True, needs=_PURCHASE_DOC),
    _e("Journal Entry", "accounting", sub=True, needs=("Account", "Cost Center")),
    _e("Payment Entry", "accounting", sub=True, needs=("Account", "Mode of Payment")),
    _e("Payment Request", "accounting", sub=True, needs=("Customer",)),
    _e("Period Closing Voucher", "accounting", sub=True, needs=("Account", "Fiscal Year")),
    _e("GL Entry", "accounting", sub=True),
    _e("Account", "accounting"),
    _e("Cost Center", "accounting"),
    _e("Fiscal Year", "accounting"),
    _e("Budget", "accounting", sub=True, needs=("Account", "Cost Center", "Fiscal Year", "Monthly Distribution")),
    _e("Bank", "accounting", pii=True),
    _e("Bank Account", "accounting", needs=("Bank", "Account"), pii=True),
    _e("Bank Transaction", "accounting", needs=("Bank Account",)),
    _e("Mode of Payment", "accounting"),
    _e("Payment Terms Template", "accounting"),
    _e("Terms Template", "accounting"),
    _e("Dunning Type", "accounting"),
    _e("Subscription", "accounting", needs=("Subscription Plan",)),
    _e("Subscription Plan", "accounting"),
    _e("Recurring Commitment", "accounting"),
    _e("Currency Exchange", "accounting"),
    _e("Share Transfer", "accounting", sub=True, needs=("Shareholder", "Share Type")),
    _e("Share Type", "accounting"),
    _e("Shareholder", "accounting", pii=True),
    # --- Taxation ------------------------------------------------------------------------
    _e("GST Return", "taxation", sub=True),
    _e("TDS Return", "taxation", sub=True, pii=True),
    _e("Income Tax Computation", "taxation", sub=True, pii=True),
    _e("Tax Template", "taxation"),
    _e("Item Tax Template", "taxation"),
    _e("Tax Category", "taxation"),
    _e("Tax Withholding Category", "taxation"),
    # --- Assets --------------------------------------------------------------------------
    _e("Asset", "assets", sub=True, needs=("Asset Category", "Location")),
    _e("Asset Category", "assets"),
    _e("Asset Maintenance", "assets", needs=("Asset",)),
    _e("Location", "assets"),
    # --- Secretarial ---------------------------------------------------------------------
    *(
        _e(f"Secretarial {name}", "secretarial", sub=True, pii=name in _SECRETARIAL_PII)
        for name in _SECRETARIAL_DOCTYPES
    ),
    _e("Engagement", "secretarial", sub=True),
    _e("Engagement Invitation", "secretarial", sub=True),
    # --- Data migration, practice --------------------------------------------------------
    _e("Data Migration", "data_migration", sub=True),
    _e("Practice Client", "practice", pii=True),
    # Permission-only (docs/USER_AND_ACCESS_MANAGEMENT_PLAN.md §8): read = see every client of
    # the practice, not just one's own; write = decide who works on which client.
    _e("All Practice Clients", "practice"),
    _e("Client Assignment", "practice"),
    # --- Setup and administration --------------------------------------------------------
    _e("Company", "setup", pii=True),
    _e("Currency", "setup"),
    _e("Address", "setup", pii=True),
    _e("Contact", "setup", pii=True),
    _e("Attachment", "setup", sub=True),
    _e("Document Capture", "setup", pii=True),
    _e("User", "setup", pii=True),
    _e("Role", "setup"),
    _e("System Settings", "setup", pii=True),
    _e("Naming Series", "setup"),
    _e("Workflow", "setup"),
)

CATALOGUE: dict[str, CatalogueEntry] = {}
for _entry in _ENTRIES:
    if _entry.doctype in CATALOGUE:  # pragma: no cover - guarded by the unit test too
        raise ValueError(f"Duplicate catalogue entry: {_entry.doctype}")
    if _entry.module not in MODULES:  # pragma: no cover
        raise ValueError(f"Unknown module {_entry.module!r} for {_entry.doctype}")
    CATALOGUE[_entry.doctype] = _entry


def module_of(doctype: str) -> str | None:
    entry = CATALOGUE.get(doctype)
    return entry.module if entry else None


def doctypes_in(module: str) -> list[str]:
    return [e.doctype for e in _ENTRIES if e.module == module]


def prerequisites(doctype: str) -> tuple[str, ...]:
    entry = CATALOGUE.get(doctype)
    return entry.needs_read if entry else ()
