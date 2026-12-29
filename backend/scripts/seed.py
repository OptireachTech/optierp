"""Idempotent bootstrap seeding: masters, roles, default permissions, admin user.

Usage:
    python -m scripts.seed --admin-email admin@example.com --admin-password <pw>

(or set ADMIN_EMAIL / ADMIN_PASSWORD environment variables)
"""

import argparse
import asyncio
import json
import os
import sys
import uuid
from datetime import date
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.database import async_session_factory  # noqa: E402
from app.core.permission_catalogue import CATALOGUE  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.models.core import (  # noqa: E402
    Country,
    Currency,
    HsnCode,
    Role,
    RolePermission,
    UOM,
    User,
    UserRole,
)
from app.registry import REGISTRY  # noqa: E402 — descriptor-declared default permissions
from app.services.system_actor import SYSTEM_ACTOR_EMAIL, SYSTEM_ACTOR_FULL_NAME  # noqa: E402

SEED_DIR = Path(__file__).resolve().parent.parent / "data" / "seeds"
ROLE_CLASSIFICATION_FIELDS = ("kind", "module", "level", "assignable")

# Default permission matrix: (role, doctype, allowed actions).
# Extended by later modules as their doctypes are migrated.
# Managers delete drafts (draft_documents.delete_draft refuses anything submitted) and no longer
# carry "amend", which no route checks (docs/RBAC_SIMULATION_2026-12-29.md, F4 and F5).
_ACCOUNTS_TXN_ALL = ["read", "write", "create", "delete", "submit", "cancel", "print", "email", "report"]
_ACCOUNTS_TXN_USER = ["read", "write", "create", "submit", "print", "email", "report"]

# --- Module 13 (Secretarial) ------------------------------------------------------
# Every doctype in the module, and who may do what with it.
_SECRETARIAL_DOCTYPES = (
    "Secretarial Entity",
    "Secretarial Person",
    "Secretarial Member",
    "Secretarial Committee",
    "Secretarial Group Link",
    "Secretarial Related Party",
    "Secretarial Beneficial Owner",
    "Secretarial Auditor",
    "Secretarial Charge",
    "Secretarial DSC",
    "Attachment",
    "Secretarial Compliance Item",
    # Phases 2-4
    "Secretarial Document",
    "Secretarial Meeting",
    "Secretarial Circular Resolution",
    "Secretarial Certified True Copy",
    "Secretarial Filing",
    # Phase 5 — capital. Appended to the same tuple on purpose: every role and every
    # engagement projection below is built by iterating it, so the new doctypes inherit
    # the whole matrix without a single new rule.
    "Secretarial Share Transfer",
    "Secretarial Share Certificate",
    "Secretarial Capital Event",
    "Secretarial s.186 Entry",
    # Phase 6 — practice operations. In the same tuple for the same reason the
    # capital doctypes are: every role and engagement projection below is built by
    # iterating it, so these inherit the whole matrix without a new rule.
    "Secretarial Task",
)

_CS_FULL = ["read", "write", "create", "delete", "submit", "cancel", "print", "email", "report"]
_CS_ASSOCIATE = ["read", "write", "create", "print", "report"]
_CS_TRAINEE = ["read", "report"]

# The read-only financial ladder of plan §2.2.1. These roles exist purely as
# engagement projections and are created/destroyed by the grant lifecycle — never
# assigned by hand. `can_read` and nothing else, by construction: there is no code
# path that could turn a delegated grant into write access on the books.
_PREREQUISITE_READS: list[tuple[str, str, list[str]]] = [
    (role, doctype, ["read"])
    for role, doctypes in (
        # Delivery Note / Purchase Receipt pick a customer or supplier, address and contact.
        ("Stock User", ("Customer", "Supplier", "Address", "Contact")),
        ("Stock Manager", ("Customer", "Supplier", "Address", "Contact")),
        # BOM, Work Order, Production Plan, Subcontract Job pick items, warehouses, suppliers,
        # and a Work Order its operating cost account.
        ("Manufacturing Manager", ("Item", "Warehouse", "Supplier", "Account")),
        # The Customer / Supplier forms pick a group and a territory; a Budget picks a monthly
        # distribution (a Selling master, so only the Sales roles read it before).
        ("Accounts Manager", ("Customer Group", "Territory", "Supplier Group", "Monthly Distribution")),
        ("Accounts User", ("Monthly Distribution",)),
        # Quotations, orders and invoices pick a sales or purchase tax template.
        ("Sales Manager", ("Tax Template",)),
        ("Sales User", ("Tax Template",)),
        ("Purchase Manager", ("Tax Template",)),
        ("Purchase User", ("Tax Template",)),
        # Baseline (permission_catalogue.BASELINE_READ): every assignable role reads the company.
        *(
            (role, ("Company",))
            for role in (
                "Stock Manager", "Stock User", "Purchase Manager", "Purchase User", "Sales Manager",
                "Sales User", "Manufacturing Manager", "Company Secretary", "CS Associate", "CS Trainee",
                "Compliance Reviewer", "Practice Staff",
            )
        ),
    )
    for doctype in doctypes
]

# Phase 1 (migration 0130, docs/USER_AND_ACCESS_MANAGEMENT_PLAN.md §5): the shop-floor half of the
# manufacturing pair. Enters and submits work orders, job cards, stock entries and inspections;
# reads BOMs, plans and subcontract jobs; cancels, deletes and sets up nothing (the Manager does).
_MANUFACTURING_USER_PERMISSIONS: list[tuple[str, str, list[str]]] = [
    *[("Manufacturing User", dt, _ACCOUNTS_TXN_USER)
      for dt in ("Work Order", "Job Card", "Stock Entry", "Quality Inspection")],
    *[("Manufacturing User", dt, ["read", "report", "print"])
      for dt in ("BOM", "Production Plan", "Subcontract Job")],
    *[("Manufacturing User", dt, ["read", "report"]) for dt in ("Routing", "Operation", "Workstation")],
    *[("Manufacturing User", dt, ["read"]) for dt in ("Item", "Warehouse", "Account", "Company")],
]

# Viewer (migration 0130): reads and prints every business record, changes nothing. No PII or
# restricted fields (masked), no export, nothing secretarial, practice or administrative.
# Phase 4 (migration 0132, docs/USER_AND_ACCESS_MANAGEMENT_PLAN.md §8): the firm's own roles. A
# Practice Manager sees every client and assigns staff through two permission-only doctypes
# (services/practice/assignments.can_see_all / can_assign); an Article works on assigned clients
# at View or Prepare. Partners stay System Manager.
_PRACTICE_FIRM_PERMISSIONS: list[tuple[str, str, list[str]]] = [
    ("Practice Manager", "Practice Client", ["read", "write", "report"]),
    ("Practice Manager", "Client Assignment", ["read", "write"]),
    ("Practice Manager", "All Practice Clients", ["read"]),
    ("Practice Manager", "Company", ["read"]),
    ("Practice Article", "Practice Client", ["read", "write", "report"]),
    ("Practice Article", "Company", ["read"]),
]

VIEWER_MODULES = ("selling", "buying", "stock", "manufacturing", "accounting", "taxation", "assets")
_VIEWER_SETUP_READS = ("Company", "Currency", "Address", "Contact")


def viewer_permissions() -> list[tuple[str, str, list[str]]]:
    """Viewer's rows, from the catalogue: a doctype added to a business module is readable by a
    Viewer on new databases without another rule (existing ones need a migration)."""
    rows = [
        ("Viewer", e.doctype, ["read", "report", "print"] if e.submittable else ["read", "report"])
        for e in sorted(CATALOGUE.values(), key=lambda e: e.doctype)
        if e.module in VIEWER_MODULES
    ]
    return [*rows, *(("Viewer", dt, ["read"]) for dt in _VIEWER_SETUP_READS)]


_LEDGER_DOCTYPES = ("GL Entry", "Journal Entry", "Sales Invoice", "Purchase Invoice")
_REPORT_DOCTYPES = ("Account", "Cost Center", "Fiscal Year")
_BANKING_DOCTYPES = ("Bank Account", "Bank Transaction", "Payment Entry")

_SECRETARIAL_PERMISSIONS: list[tuple[str, str, list[str]]] = [
    *[("Company Secretary", dt, _CS_FULL) for dt in _SECRETARIAL_DOCTYPES],
    *[("CS Associate", dt, _CS_ASSOCIATE) for dt in _SECRETARIAL_DOCTYPES],
    *[("CS Trainee", dt, _CS_TRAINEE) for dt in _SECRETARIAL_DOCTYPES],
    # An associate drafts and circulates but does not certify: issuing a CTC puts a
    # document into a bank's hands, so it stays with the Company Secretary. That falls
    # out of `submit` — which POST /secretarial/ctcs requires and `_CS_ASSOCIATE` does
    # not carry. Listing the doctype again with a narrower action list would achieve
    # nothing: `_grant` only ever turns permissions on, never off.
    #
    # Privacy Phase 2: `download`/`export` aren't in `_CS_FULL`/`_CS_ASSOCIATE`/
    # `_CS_TRAINEE` — they're meaningful for Attachment only (no other doctype in this
    # module has those routes), so granting them via the bulk comprehensions above
    # would put unused flags on every other secretarial doctype's permission row for
    # no reason. Export (the bulk-exfiltration path) stays with the Company Secretary;
    # an associate can hand over one file at a time but not bulk-pull everything.
    ("Company Secretary", "Attachment", ["download", "export"]),
    ("CS Associate", "Attachment", ["download"]),
    *[("Compliance Reviewer", dt, ["read", "report"]) for dt in _SECRETARIAL_DOCTYPES],
    # Publishing statutory content and signing off completion is the reviewer's job.
    ("Compliance Reviewer", "Secretarial Compliance Rule", ["read", "write", "submit", "report"]),
    ("Compliance Reviewer", "Secretarial Compliance Item", ["read", "write", "submit", "report"]),
    # Content packs sit behind the same publish gate as the rules, and the review
    # endpoint is gated on `submit` against Secretarial Document. Without this the role
    # designed to publish statutory content cannot publish half of it.
    ("Compliance Reviewer", "Secretarial Document", ["read", "write", "submit", "report"]),
    ("Company Secretary", "Secretarial Compliance Rule", ["read", "report"]),
    ("CS Associate", "Secretarial Compliance Rule", ["read", "report"]),
    ("CS Trainee", "Secretarial Compliance Rule", ["read", "report"]),
    # Delegation is granted and revoked by whoever owns the data, not by the firm.
    ("Company Secretary", "Engagement", ["read", "report"]),
    ("Accounts Manager", "Engagement", _CS_FULL),
    # A practice has to be able to *ask* a prospective client for access — issuing and
    # withdrawing an invitation is the firm side of the handshake, and without create
    # and cancel here the CS role can see engagements but never start one.
    # Maker-checker. Deliberately NOT in _SECRETARIAL_DOCTYPES: the point of a
    # second signature is that not everyone who can do the thing can also approve
    # it. `submit` is the decision atom, and an associate does not get it — nor does
    # any delegated role, because an outside firm approving its own work inside a
    # client's tenant is the exact arrangement the control exists to prevent.
    ("Company Secretary", "Secretarial Approval", ["read", "write", "submit", "report"]),
    ("Compliance Reviewer", "Secretarial Approval", ["read", "write", "submit", "report"]),
    ("Accounts Manager", "Secretarial Approval", ["read", "write", "submit", "report"]),
    ("CS Associate", "Secretarial Approval", ["read", "write", "report"]),
    ("CS Trainee", "Secretarial Approval", ["read", "report"]),
    ("Company Secretary", "Engagement Invitation", _CS_FULL),
    ("Accounts Manager", "Engagement Invitation", _CS_FULL),
    ("CS Associate", "Engagement Invitation", ["read", "report"]),
    ("Accounts Manager", "Secretarial Entity", ["read", "report"]),
    # --- Engagement projections (read-only, never assigned manually) --------------
    *[("Delegated CS Secretarial", dt, _CS_ASSOCIATE) for dt in _SECRETARIAL_DOCTYPES],
    *[("Delegated CS Observer", dt, _CS_TRAINEE) for dt in _SECRETARIAL_DOCTYPES],
    ("Delegated CS Secretarial", "Secretarial Compliance Rule", ["read", "report"]),
    ("Delegated CS Observer", "Secretarial Compliance Rule", ["read", "report"]),
    # --- Financial facts: turnover, net profit, net worth, paid-up capital --------
    #
    # Deliberately NOT in _SECRETARIAL_DOCTYPES, and that is the whole point of the
    # ladder's bottom rung. Until migration 0109 the figures were gated on
    # Secretarial Compliance Item, so every secretarial grant read them by accident
    # while "Delegated CS Facts" — the rung whose entire job is "summary figures and
    # nothing else" — held no RolePermission row at all and granted less than
    # nothing. Giving the figures their own doctype makes `derived_only` mean
    # something and stops `scope='secretarial'` from quietly implying it.
    #
    # A client's own people get them as part of ordinary secretarial work; an
    # outside firm gets them only when the grant says so.
    ("Company Secretary", "Secretarial Financial Facts", _CS_FULL),
    ("CS Associate", "Secretarial Financial Facts", _CS_ASSOCIATE),
    ("CS Trainee", "Secretarial Financial Facts", _CS_TRAINEE),
    ("Compliance Reviewer", "Secretarial Financial Facts", ["read", "report"]),
    ("Accounts Manager", "Secretarial Financial Facts", _CS_FULL),
    # Every rung from derived_only upward, cumulative like the rest of the ladder.
    ("Delegated CS Facts", "Secretarial Financial Facts", ["read", "report"]),
    ("Delegated CS Reports", "Secretarial Financial Facts", ["read", "report"]),
    ("Delegated CS Ledger", "Secretarial Financial Facts", ["read", "report"]),
    *[("Delegated CS Reports", dt, ["read", "report"]) for dt in _REPORT_DOCTYPES],
    *[("Delegated CS Ledger", dt, ["read", "report"]) for dt in _LEDGER_DOCTYPES],
    *[("Delegated CS Banking", dt, ["read", "report"]) for dt in _BANKING_DOCTYPES],
    # Privacy Phase 5: the one write-capable rung in the whole ladder — an
    # accounting-scoped engagement's "ledger_write" financial_access, gated to
    # only be reachable that way (migration 0108's ck_engagement_ledger_write_scope).
    # These four rows were the whole rung until 2026-11-20 (no cancel/amend). The rung
    # is now widened by _mirror_role below to an in-house accountant's work minus
    # delete, because a connected CA could otherwise not import data, file returns or
    # correct a posted entry. The consent sentence the client sees says exactly that
    # (services/secretarial/engagement.py _FINANCIAL_WORDING["ledger_write"]).
    *[("Delegated CA Bookkeeping", dt, ["read", "write", "create", "submit", "report"]) for dt in _LEDGER_DOCTYPES],
    # Phase 3 (migration 0124): one role per return service, projected only when the owner
    # chose that service, on top of the read rung. Bookkeeping alone does not reach them.
    ("Delegated GST Returns", "GST Return", ["read", "report"]),
    ("Delegated TDS Returns", "TDS Return", ["read", "report"]),
    ("Delegated Income Tax", "Income Tax Computation", ["read", "write", "create", "submit", "report"]),
    # Practice staff work on assigned clients: answer checklists and run tie-outs, but
    # neither add clients nor see unassigned ones (the service filters by assignment).
    ("Practice Staff", "Practice Client", ["read", "write", "report"]),
    # A business's own Getting started checklist is a Practice Client row too (relationship
    # "self"). Its accountant does the import and tie-out, its company secretary the
    # secretarial items, and data entry can at least follow along. Visibility is still
    # decided by assignments.can_see: a self row is visible inside its own business only.
    ("Accounts Manager", "Practice Client", ["read", "write", "report"]),
    ("Company Secretary", "Practice Client", ["read", "write", "report"]),
    ("Accounts User", "Practice Client", ["read", "report"]),
]

DEFAULT_PERMISSIONS: list[tuple[str, str, list[str]]] = [
    # Document capture inbox and the business contacts list (migration 0137). Approving a capture
    # also needs `create` on the document it makes; that is checked against the document's own doctype.
    # Deleting stays with the managers, like every other document type (test_role_classification).
    *[
        (role, doctype, ["read", "write", "create", "delete"] if role.endswith("Manager") else ["read", "write", "create"])
        for role in ("Sales Manager", "Sales User", "Accounts Manager", "Accounts User",
                     "Purchase Manager", "Purchase User")
        for doctype in ("Document Capture", "Business Contact")
    ],
    # Module 01 — Core / Setup
    ("Accounts Manager", "Company", ["read"]),
    ("Accounts Manager", "Account", ["read", "write", "create", "report"]),
    ("Accounts Manager", "Currency", ["read"]),
    ("Accounts Manager", "Currency Exchange", ["read", "write", "create"]),
    ("Accounts User", "Company", ["read"]),
    ("Accounts User", "Account", ["read", "report"]),
    ("Accounts User", "Currency", ["read"]),
    ("Accounts User", "Currency Exchange", ["read"]),
    ("Stock Manager", "UOM", ["read", "write", "create"]),
    ("Stock User", "UOM", ["read"]),
    ("Employee", "Company", ["read"]),
    # Module 02 — Accounts
    ("Accounts Manager", "Customer", ["read", "write", "create", "report"]),
    ("Accounts Manager", "Supplier", ["read", "write", "create", "report"]),
    ("Accounts Manager", "Tax Category", ["read", "write", "create"]),
    ("Accounts Manager", "Tax Template", ["read", "write", "create", "delete"]),
    ("Accounts Manager", "Budget", ["read", "write", "create", "submit", "cancel", "report"]),
    ("Accounts Manager", "Journal Entry", _ACCOUNTS_TXN_ALL),
    ("Accounts Manager", "Sales Invoice", _ACCOUNTS_TXN_ALL),
    ("Accounts Manager", "Purchase Invoice", _ACCOUNTS_TXN_ALL),
    ("Accounts Manager", "Payment Entry", _ACCOUNTS_TXN_ALL),
    ("Accounts Manager", "Bank Transaction", ["read", "write", "create", "delete", "report"]),
    ("Accounts Manager", "Payment Request", _ACCOUNTS_TXN_ALL),
    ("Accounts Manager", "Subscription", ["read", "write", "create", "delete", "report"]),
    ("Accounts Manager", "Share Transfer", ["read", "write", "create", "submit", "cancel", "report"]),
    ("Accounts Manager", "Income Tax Computation", ["read", "write", "create", "submit", "cancel", "report"]),
    # The return screens have their own permission (docs/CA_CS_ADVISOR_CONSENT_PLAN.md Phase 3,
    # migration 0124): before, they rode on Sales / Purchase Invoice "report".
    ("Accounts Manager", "GST Return", ["read", "write", "create", "submit", "report"]),
    ("Accounts Manager", "TDS Return", ["read", "write", "create", "submit", "report"]),
    ("Accounts Manager", "Asset", ["read", "write", "create", "submit", "cancel", "report"]),
    ("Accounts Manager", "Period Closing Voucher", ["read", "create", "submit"]),
    ("Accounts Manager", "GL Entry", ["read", "report"]),
    ("Accounts User", "Customer", ["read"]),
    ("Accounts User", "Supplier", ["read"]),
    ("Accounts User", "Tax Category", ["read"]),
    ("Accounts User", "Tax Template", ["read"]),
    ("Accounts User", "Budget", ["read"]),
    ("Accounts User", "Journal Entry", _ACCOUNTS_TXN_USER),
    ("Accounts User", "Sales Invoice", _ACCOUNTS_TXN_USER),
    ("Accounts User", "Purchase Invoice", _ACCOUNTS_TXN_USER),
    ("Accounts User", "Payment Entry", _ACCOUNTS_TXN_USER),
    ("Accounts User", "Bank Transaction", ["read", "write", "create", "report"]),
    ("Accounts User", "Payment Request", _ACCOUNTS_TXN_USER),
    ("Accounts User", "Subscription", ["read", "write", "create", "report"]),
    ("Accounts User", "Share Transfer", ["read", "report"]),
    ("Accounts User", "Income Tax Computation", ["read", "report"]),
    ("Accounts User", "GST Return", ["read", "report"]),
    ("Accounts User", "TDS Return", ["read", "report"]),
    ("Accounts User", "Asset", ["read", "write", "create", "submit", "report"]),
    ("Accounts User", "GL Entry", ["read", "report"]),
    ("Sales User", "Customer", ["read", "write", "create"]),
    ("Sales User", "Sales Invoice", ["read", "create", "print", "report"]),
    ("Sales User", "GST Return", ["read", "report"]),
    ("Purchase User", "Supplier", ["read", "write", "create"]),
    ("Purchase User", "Purchase Invoice", ["read", "create", "print", "report"]),
    ("Purchase User", "GST Return", ["read", "report"]),
    ("Purchase User", "TDS Return", ["read", "report"]),
    # Module 03 — Stock
    ("Stock Manager", "Item Group", ["read", "write", "create"]),
    ("Stock Manager", "Warehouse", ["read", "write", "create"]),
    ("Stock Manager", "Item", ["read", "write", "create", "report"]),
    ("Stock Manager", "Price List", ["read", "write", "create"]),
    ("Stock Manager", "Item Price", ["read", "write", "create"]),
    ("Stock Manager", "Stock Entry", _ACCOUNTS_TXN_ALL),
    ("Stock Manager", "Stock Reconciliation", _ACCOUNTS_TXN_ALL),
    ("Stock Manager", "Service Credit", ["read", "write", "create", "report"]),
    ("Stock Manager", "Material Request", _ACCOUNTS_TXN_ALL),
    ("Stock Manager", "Purchase Receipt", _ACCOUNTS_TXN_ALL),
    ("Stock Manager", "Delivery Note", _ACCOUNTS_TXN_ALL),
    ("Stock Manager", "Serial No", ["read", "report"]),
    ("Stock Manager", "Stock Ledger Entry", ["read", "report"]),
    ("Stock User", "Item Group", ["read"]),
    ("Stock User", "Warehouse", ["read"]),
    ("Stock User", "Item", ["read", "report"]),
    ("Stock User", "Price List", ["read"]),
    ("Stock User", "Item Price", ["read"]),
    ("Stock User", "Stock Entry", _ACCOUNTS_TXN_USER),
    ("Stock User", "Stock Reconciliation", _ACCOUNTS_TXN_USER),
    ("Stock User", "Service Credit", ["read", "write", "create", "report"]),
    ("Stock User", "Material Request", _ACCOUNTS_TXN_USER),
    ("Stock User", "Purchase Receipt", _ACCOUNTS_TXN_USER),
    ("Stock User", "Delivery Note", _ACCOUNTS_TXN_USER),
    ("Stock User", "Serial No", ["read", "report"]),
    ("Stock User", "Stock Ledger Entry", ["read", "report"]),
    # Module 04 — Buying
    ("Purchase Manager", "Supplier", ["read", "write", "create", "report"]),
    ("Purchase Manager", "Item", ["read", "report"]),
    ("Purchase Manager", "Warehouse", ["read"]),
    ("Purchase Manager", "Purchase Order", _ACCOUNTS_TXN_ALL),
    ("Purchase Manager", "Request for Quotation", _ACCOUNTS_TXN_ALL),
    ("Purchase Manager", "Supplier Quotation", _ACCOUNTS_TXN_ALL),
    ("Purchase Manager", "Purchase Receipt", _ACCOUNTS_TXN_ALL),
    ("Purchase Manager", "Purchase Invoice", _ACCOUNTS_TXN_ALL),
    ("Purchase Manager", "GST Return", ["read", "report"]),
    ("Purchase Manager", "TDS Return", ["read", "report"]),
    ("Purchase Manager", "Material Request", _ACCOUNTS_TXN_ALL),
    ("Purchase Manager", "Stock Ledger Entry", ["read", "report"]),
    ("Purchase User", "Item", ["read"]),
    ("Purchase User", "Warehouse", ["read"]),
    ("Purchase User", "Purchase Order", _ACCOUNTS_TXN_USER),
    ("Purchase User", "Request for Quotation", _ACCOUNTS_TXN_USER),
    ("Purchase User", "Supplier Quotation", _ACCOUNTS_TXN_USER),
    ("Purchase User", "Purchase Receipt", _ACCOUNTS_TXN_USER),
    ("Purchase User", "Material Request", _ACCOUNTS_TXN_USER),
    # Module 05 — Selling
    ("Sales Manager", "Customer", ["read", "write", "create", "report"]),
    ("Sales Manager", "Item", ["read", "report"]),
    ("Sales Manager", "Warehouse", ["read"]),
    ("Sales Manager", "Quotation", _ACCOUNTS_TXN_ALL),
    ("Sales Manager", "Sales Order", _ACCOUNTS_TXN_ALL),
    ("Sales Manager", "Contribution Margin Plan", _ACCOUNTS_TXN_ALL),
    ("Sales Manager", "Delivery Note", _ACCOUNTS_TXN_ALL),
    ("Sales Manager", "Sales Invoice", _ACCOUNTS_TXN_ALL),
    ("Sales Manager", "GST Return", ["read", "report"]),
    ("Sales Manager", "Stock Ledger Entry", ["read", "report"]),
    ("Sales User", "Item", ["read"]),
    ("Sales User", "Warehouse", ["read"]),
    ("Sales User", "Quotation", _ACCOUNTS_TXN_USER),
    ("Sales User", "Sales Order", _ACCOUNTS_TXN_USER),
    ("Sales User", "Contribution Margin Plan", _ACCOUNTS_TXN_USER),
    ("Sales User", "Delivery Note", _ACCOUNTS_TXN_USER),
    # Accounts roles need read access to the new doctypes for invoice linking
    ("Accounts Manager", "Item", ["read"]),
    ("Accounts Manager", "Contribution Margin Plan", ["read", "report"]),
    ("Accounts Manager", "Purchase Order", ["read", "report"]),
    ("Accounts Manager", "Purchase Receipt", ["read", "report"]),
    ("Accounts Manager", "Sales Order", ["read", "report"]),
    ("Accounts Manager", "Delivery Note", ["read", "report"]),
    ("Accounts User", "Item", ["read"]),
    ("Accounts User", "Contribution Margin Plan", ["read", "report"]),
    ("Accounts User", "Purchase Order", ["read"]),
    ("Accounts User", "Purchase Receipt", ["read"]),
    ("Accounts User", "Sales Order", ["read"]),
    ("Accounts User", "Delivery Note", ["read"]),
    # Manufacturing
    ("Manufacturing Manager", "BOM", _ACCOUNTS_TXN_ALL),
    ("Manufacturing Manager", "Work Order", _ACCOUNTS_TXN_ALL),
    ("Manufacturing Manager", "Job Card", _ACCOUNTS_TXN_ALL),
    ("Manufacturing Manager", "Production Plan", _ACCOUNTS_TXN_ALL),
    ("Manufacturing Manager", "Subcontract Job", _ACCOUNTS_TXN_ALL),
    ("Manufacturing Manager", "Quality Inspection", _ACCOUNTS_TXN_ALL),
    ("Manufacturing Manager", "Stock Entry", _ACCOUNTS_TXN_USER),
    # Module 12 — Data Migration (Tally import). Running an import creates
    # masters *and* posts vouchers across every module, so only Accounts Manager
    # gets the write/submit/cancel actions; other managers can watch the run. Not delete: that
    # removes an import session, mapping or saved workbook, not a draft (System Manager keeps it).
    ("Accounts Manager", "Data Migration", [a for a in _ACCOUNTS_TXN_ALL if a != "delete"]),
    ("Accounts User", "Data Migration", ["read", "report"]),
    ("Stock Manager", "Data Migration", ["read", "report"]),
    ("Sales Manager", "Data Migration", ["read", "report"]),
    ("Purchase Manager", "Data Migration", ["read", "report"]),
    # Module 13 — Company Secretarial & Governance.
    *_SECRETARIAL_PERMISSIONS,
    # Prerequisite reads (migration 0129, app/core/permission_catalogue.py `needs_read`): a role
    # that can raise a document must be able to read the masters its form picks from. Read
    # only; PII fields stay masked (no can_read_pii).
    *_PREREQUISITE_READS,
    *_MANUFACTURING_USER_PERMISSIONS,
    *viewer_permissions(),
    *_PRACTICE_FIRM_PERMISSIONS,
]


def _load(name: str) -> list[dict]:
    return json.loads((SEED_DIR / name).read_text(encoding="utf-8"))


async def seed_masters(db: AsyncSession) -> None:
    existing_currencies = set((await db.execute(select(Currency.code))).scalars().all())
    for row in _load("currencies.json"):
        if row["code"] not in existing_currencies:
            db.add(Currency(**row))

    existing_countries = set((await db.execute(select(Country.code))).scalars().all())
    for row in _load("countries.json"):
        if row["code"] not in existing_countries:
            db.add(Country(**row))

    existing_uoms = set((await db.execute(select(UOM.uom_name))).scalars().all())
    for row in _load("uoms.json"):
        if row["uom_name"] not in existing_uoms:
            db.add(UOM(**row))

    existing_roles = {r.name: r for r in (await db.execute(select(Role))).scalars().all()}
    for row in _load("roles.json"):
        role = existing_roles.get(row["name"])
        if role is None:
            db.add(Role(**row))
        else:
            # The classification is the product's, not the tenant's: keep it in step with
            # roles.json on every seed (migration 0129 set it on existing databases).
            for key in ROLE_CLASSIFICATION_FIELDS:
                setattr(role, key, row[key])
            # So is a built-in role's description: screens show it to whoever gives the role
            # (migration 0134 set it on existing databases).
            if role.is_system:
                role.description = row["description"]
    await db.flush()

    await _seed_hsn_codes(db)
    await _seed_secretarial_rules(db)
    await _seed_secretarial_packs(db)


def _statutory_seed_row(row: dict) -> tuple[int, date | None, dict]:
    """Split a catalogue row into (version, law_as_at, the model's other fields).

    An amendment arrives as a new ``version`` of a code in the JSON; ``law_as_at`` is the day its
    wording was last checked against the law."""
    fields = dict(row)
    version = int(fields.pop("version", 1))
    law = fields.pop("law_as_at", None)
    return version, (date.fromisoformat(law) if law else None), fields


async def _seed_statutory_catalogue(db: AsyncSession, model, filename: str, validate=None) -> tuple[int, int]:
    """Insert each (code, version) of a statutory catalogue that is missing, as a **draft**.

    An existing row is never rewritten: published wording stays exactly as it was reviewed. A newer
    version is added beside it, waiting for a named reviewer, and publishing it supersedes the old one
    (services/secretarial/content.py). The one thing filled in on an existing row is a missing
    ``law_as_at``, and only on the very same (code, version), whose wording the date describes.
    Returns (added, dated)."""
    existing = {
        (r.code, r.version): r
        for r in (
            await db.execute(select(model).where(model.company_id.is_(None)))
        ).scalars().all()
    }
    added = dated = 0
    for raw in _load(filename):
        version, law_as_at, fields = _statutory_seed_row(raw)
        current = existing.get((fields["code"], version))
        if current is not None:
            if current.law_as_at is None and law_as_at is not None:
                current.law_as_at = law_as_at
                dated += 1
            continue
        if validate:
            validate(fields)
        extra = {"is_active": True, "authority": "MCA"} if hasattr(model, "authority") else {}
        db.add(
            model(
                company_id=None,
                version=version,
                law_as_at=law_as_at,
                is_system=True,
                review_status="draft",
                **extra,
                **fields,
            )
        )
        added += 1
    if added or dated:
        await db.flush()
    return added, dated


async def _seed_secretarial_packs(db: AsyncSession) -> None:
    """Load the document content packs as **draft**, same gate as the rules.

    Each pack's fragments are validated as block trees on load rather than at render
    time, so a malformed pack is a seeding failure a developer sees, never a broken
    document a client sees.
    """
    from app.models.secretarial import SecretarialContentPack
    from app.services.secretarial import blocks as block_lib

    def validate(fields: dict) -> None:
        for name, tree in (fields.get("fragments") or {}).items():
            block_lib.validate_tree(tree, where=f"{fields['code']}.{name}")

    added, dated = await _seed_statutory_catalogue(
        db, SecretarialContentPack, "secretarial_content_packs.json", validate
    )
    if added:
        print(f"Seeded {added} secretarial content packs (draft — awaiting legal review)")
    if dated:
        print(f"Recorded the law-as-at date on {dated} secretarial content packs")
    # The resolution and agenda library: the same packs, the same gate (resolution_library.py).
    added, dated = await _seed_statutory_catalogue(
        db, SecretarialContentPack, "secretarial_resolution_library.json", validate
    )
    if added:
        print(f"Seeded {added} resolution library entries (draft — awaiting legal review)")
    if dated:
        print(f"Recorded the law-as-at date on {dated} resolution library entries")


async def _seed_secretarial_rules(db: AsyncSession) -> None:
    """Load the Companies Act / LLP Act compliance catalogue as **draft** rules.

    Deliberately not published. Plan §2.12: statutory wording and applicability are
    reviewed by a qualified Company Secretary, and only ``published`` rules generate
    calendar rows. Seeding them as drafts means the whole engine is testable from day
    one while it remains impossible for unreviewed text to reach a client's calendar.

    To publish after review:
        python -m scripts.publish_secretarial_content --reviewer-name "..." \\
            --reviewer-credential "ACS 12345"
    """
    from app.models.secretarial import SecretarialComplianceRule

    added, dated = await _seed_statutory_catalogue(
        db, SecretarialComplianceRule, "secretarial_compliance_rules.json"
    )
    if added:
        print(f"Seeded {added} secretarial compliance rules (draft — awaiting legal review)")
    if dated:
        print(f"Recorded the law-as-at date on {dated} secretarial compliance rules")


async def _seed_hsn_codes(db: AsyncSession) -> None:
    """Load the global HSN → GST-rate reference master (~7.5k rows).

    Two sources: ``hsn_codes.json`` (parsed from the official rate schedule PDF)
    plus ``hsn_codes_supplement.json`` (curated rows for chapters that PDF omits —
    textiles/apparel, footwear, jewellery, misc, fertilizers). Idempotent on
    (hsn_code, description): only missing rows are inserted, so a re-run after
    adding codes tops up without duplicating. Uses a Core bulk INSERT (server
    defaults fill id/creation/modified) — fast enough to run on every bootstrap."""
    existing = set(
        (await db.execute(select(HsnCode.hsn_code, HsnCode.description))).all()
    )
    new_rows = [
        {
            "hsn_code": row["hsn_code"],
            "description": row["description"],
            "gst_rate": row["gst_rate"],
            "gst_treatment": row["gst_treatment"],
            "chapter": row["chapter"],
            "schedule": row["schedule"],
        }
        for name in ("hsn_codes.json", "hsn_codes_supplement.json")
        for row in _load(name)
        if (row["hsn_code"], row["description"]) not in existing
    ]
    if new_rows:
        await db.execute(HsnCode.__table__.insert(), new_rows)
        print(f"Seeded {len(new_rows)} HSN codes")


async def _grant(db: AsyncSession, role: str, doctype: str, actions) -> None:
    # The app's sessions do not autoflush, so a row this run added for the same pair is not in
    # the database yet: look among the pending rows first. Without this a role listed twice got
    # two global rows (docs/RBAC_SIMULATION_2026-12-29.md, F6), which the NULLS NOT DISTINCT
    # constraint of migration 0156 now refuses.
    perm = next(
        (
            row for row in db.new
            if isinstance(row, RolePermission) and row.role == role and row.doctype == doctype
            and row.company_id is None
        ),
        None,
    ) or await db.scalar(
        select(RolePermission).where(
            RolePermission.role == role,
            RolePermission.doctype == doctype,
            RolePermission.company_id.is_(None),
        )
    )
    if perm is None:
        perm = RolePermission(role=role, doctype=doctype)
        db.add(perm)
    for action in actions:
        setattr(perm, f"can_{action}", True)


# --- Practice roles (docs/CA_CS_CLIENT_ONBOARDING_PLAN.md section 12.3) -----------------
# Mirrored from existing roles rather than listed, so they keep up as modules add
# doctypes. `Practice Accountant` is what an assigned staff member gets in a *managed*
# client's books (the practice holds them); `Delegated CA Bookkeeping` is the
# `ledger_write` engagement rung in a *connected* business's books. That rung used to
# cover only GL Entry, Journal Entry, Sales Invoice and Purchase Invoice, which left a
# connected CA unable to import data, file GST/TDS returns, compute income tax or even
# record a payment. The business chose `ledger_write` to have its books kept; this is
# what keeping books takes. Delete and restricted (KYC-tier) reads stay off for an
# outside firm.
_ACCOUNTING_WORK_SOURCES = ("Accounts Manager", "Sales Manager", "Purchase Manager", "Stock Manager")
_PERMISSION_FLAGS = (
    "can_read", "can_write", "can_create", "can_delete", "can_submit", "can_cancel", "can_amend",
    "can_print", "can_email", "can_report", "can_read_pii", "can_read_restricted", "can_download",
    "can_export",
)
# Return work is a service of its own for an outside advisor (Phase 3): the bookkeeping rung
# never mirrors it, and each return has a delegated role of its own.
_RETURN_DOCTYPES = frozenset({"GST Return", "TDS Return", "Income Tax Computation"})
# Phase 4 (migration 0132): the lower per-client levels. *Prepare* enters drafts (no submit,
# cancel, amend or delete); *View* reads, prints and reports.
_UNDO_FLAGS = frozenset({"can_submit", "can_cancel", "can_amend", "can_delete"})
_ROLE_MIRRORS: tuple[tuple[str, tuple[str, ...], frozenset[str], frozenset[str]], ...] = (
    ("Practice Accountant", _ACCOUNTING_WORK_SOURCES, frozenset({"can_read_restricted"}), frozenset()),
    ("Delegated CA Bookkeeping", _ACCOUNTING_WORK_SOURCES, frozenset({"can_delete", "can_read_restricted"}),
     _RETURN_DOCTYPES),
    ("Practice Preparer", _ACCOUNTING_WORK_SOURCES, _UNDO_FLAGS | {"can_read_restricted"}, frozenset()),
    # Read-only: personal details stay masked for it (decided 2026-12-29), unlike the roles above.
    ("Practice Viewer", _ACCOUNTING_WORK_SOURCES,
     _UNDO_FLAGS | {"can_read_restricted", "can_read_pii", "can_write", "can_create", "can_email"}, frozenset()),
    ("Delegated CA Preparer", _ACCOUNTING_WORK_SOURCES, _UNDO_FLAGS | {"can_read_restricted"}, _RETURN_DOCTYPES),
)


async def _mirror_role(
    db: AsyncSession, target: str, sources: tuple[str, ...], drop: frozenset[str], skip: frozenset[str]
) -> None:
    """Give ``target`` the union of ``sources``' global permission rows, minus the ``drop``
    flags and the ``skip`` doctypes. Only ever turns flags on, like ``_grant``."""
    rows = (
        await db.scalars(
            select(RolePermission).where(RolePermission.role.in_(sources), RolePermission.company_id.is_(None))
        )
    ).all()
    union: dict[str, set[str]] = {}
    for row in rows:
        if row.doctype in skip:
            continue
        flags = union.setdefault(row.doctype, set())
        flags.update(f for f in _PERMISSION_FLAGS if getattr(row, f) and f not in drop)
    for doctype, flags in union.items():
        if flags:
            await _grant(db, target, doctype, [f.removeprefix("can_") for f in flags])


# --- Personal data (docs/RBAC_SIMULATION_2026-12-29.md, F2; decided 2026-12-29) -------------
# Who sees personal details (email, phone, address, PAN, bank) on the sensitive doctypes they read;
# everyone else gets them masked, on /registry and on the hand-written routes alike
# (app/core/field_masking.py). The CA-firm roles that mirror the managers inherit it through
# _ROLE_MIRRORS, except Practice Viewer. Practice Manager is the practice's own manager.
PERSONAL_DATA_ROLES = (
    "Sales Manager", "Accounts Manager", "Company Secretary", "Delegated CS Secretarial", "Practice Manager",
)
# ...and the KYC tier too (DIN, date of birth, KYC) on the secretarial doctypes: the company
# secretary and the CS a business appoints keep the registers and file the forms.
RESTRICTED_DATA_ROLES = ("Company Secretary", "Delegated CS Secretarial")


def _field_gate_grants(matrix: dict[str, dict[str, set[str]]]) -> list[tuple[str, str, list[str]]]:
    """The ``read_pii`` / ``read_restricted`` grants PERSONAL_DATA_ROLES get on top of
    ``matrix`` (the defaults and descriptors, before mirroring)."""
    out = []
    for role in PERSONAL_DATA_ROLES:
        for doctype, actions in sorted(matrix.get(role, {}).items()):
            entry = CATALOGUE.get(doctype)
            if entry is None or not entry.sensitive or "read" not in actions:
                continue
            gates = ["read_pii"]
            if role in RESTRICTED_DATA_ROLES and entry.module == "secretarial":
                gates.append("read_restricted")
            out.append((role, doctype, gates))
    return out


def _base_matrix() -> dict[str, dict[str, set[str]]]:
    """The defaults and the descriptors' own permissions, before field gates and mirrors."""
    matrix: dict[str, dict[str, set[str]]] = {}
    for role, doctype, actions in DEFAULT_PERMISSIONS:
        matrix.setdefault(role, {}).setdefault(doctype, set()).update(actions)
    for descriptor in REGISTRY.values():
        for role, actions in descriptor.permissions.items():
            matrix.setdefault(role, {}).setdefault(descriptor.permission_name, set()).update(actions)
    return matrix


def seed_permission_matrix() -> dict[str, dict[str, set[str]]]:
    """``{role: {doctype: {action, ...}}}`` exactly as ``seed_permissions`` would write the
    global rows on an empty database, without one: the default list, the descriptors' own
    permissions, then the mirrors. Actions include the field gates ``read_pii`` /
    ``read_restricted``. For tests (tests/unit/test_permission_catalogue.py)."""
    matrix: dict[str, dict[str, set[str]]] = {}

    def grant(role: str, doctype: str, actions) -> None:
        matrix.setdefault(role, {}).setdefault(doctype, set()).update(actions)

    for role, doctype, actions in DEFAULT_PERMISSIONS:
        grant(role, doctype, actions)
    for descriptor in REGISTRY.values():
        for role, actions in descriptor.permissions.items():
            grant(role, descriptor.permission_name, actions)
    for role, doctype, actions in _field_gate_grants(_base_matrix()):
        grant(role, doctype, actions)
    for target, sources, drop, skip in _ROLE_MIRRORS:
        dropped = {f.removeprefix("can_") for f in drop}
        for source in sources:
            for doctype, actions in matrix.get(source, {}).items():
                if doctype not in skip and actions - dropped:
                    grant(target, doctype, actions - dropped)
    return matrix


async def seed_permissions(db: AsyncSession) -> None:
    for role, doctype, actions in DEFAULT_PERMISSIONS:
        await _grant(db, role, doctype, actions)
    # Metadata-engine masters declare their own default permissions on the
    # descriptor, so adding a descriptor also seeds its RolePermission rows.
    for descriptor in REGISTRY.values():
        for role, actions in descriptor.permissions.items():
            await _grant(db, role, descriptor.permission_name, actions)
    for role, doctype, actions in _field_gate_grants(_base_matrix()):
        await _grant(db, role, doctype, actions)
    await db.flush()
    for target, sources, drop, skip in _ROLE_MIRRORS:
        await _mirror_role(db, target, sources, drop, skip)
    await db.flush()


async def seed_admin(db: AsyncSession, email: str, password: str) -> None:
    user = await db.scalar(select(User).where(User.email == email.lower()))
    if user is None:
        user = User(
            email=email.lower(),
            first_name="Administrator",
            hashed_password=hash_password(password),
        )
        db.add(user)
        await db.flush()
        db.add(UserRole(user_id=user.id, role="System Manager", company_id=None))
        print(f"Created admin user {email}")
    else:
        print(f"Admin user {email} already exists — skipped")


async def seed_system_actor(db: AsyncSession) -> None:
    """The one account scheduled jobs (depreciation, subscription billing) act as —
    Privacy Phase 4 (app/services/system_actor.py's own docstring has the full
    story). Global "System Manager" grant, same shape as seed_admin's own admin
    grant — a job scopes each request's *company* itself via the CurrentUser it
    forges, so this account doesn't need a separate per-company grant.

    An unguessable, never-shared random password: this account is never meant
    to log in through the normal auth flow, only to be looked up by email and
    impersonated in-process by trusted job code.
    """
    user = await db.scalar(select(User).where(User.email == SYSTEM_ACTOR_EMAIL))
    if user is None:
        first_name, _, last_name = SYSTEM_ACTOR_FULL_NAME.partition(" ")
        user = User(
            email=SYSTEM_ACTOR_EMAIL,
            first_name=first_name,
            last_name=last_name or None,
            hashed_password=hash_password(uuid.uuid4().hex),
            is_active=False,
        )
        db.add(user)
        await db.flush()
        db.add(UserRole(user_id=user.id, role="System Manager", company_id=None))
        print(f"Created system-actor user {SYSTEM_ACTOR_EMAIL}")
    else:
        print(f"System-actor user {SYSTEM_ACTOR_EMAIL} already exists — skipped")


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--admin-email", default=os.environ.get("ADMIN_EMAIL"))
    parser.add_argument("--admin-password", default=os.environ.get("ADMIN_PASSWORD"))
    args = parser.parse_args()
    if args.admin_password:
        from app.core.production_guard import check_admin_password  # noqa: PLC0415

        check_admin_password(args.admin_password)

    async with async_session_factory() as db:
        await seed_masters(db)
        await seed_permissions(db)
        await seed_system_actor(db)
        if args.admin_email and args.admin_password:
            await seed_admin(db, args.admin_email, args.admin_password)
        else:
            print("No --admin-email/--admin-password given — skipping admin creation")
        await db.commit()
    # A release that added a doctype to a built-in role reaches each company's own copy of it
    # (docs/USER_AND_ACCESS_MANAGEMENT_PLAN.md §6.3). Its own session: it sets each company's
    # RLS context in turn.
    from app.services.role_customisation import sync_all  # noqa: PLC0415

    async with async_session_factory() as db:
        for result in await sync_all(db):
            print(f"Customised {result.role} in company {result.company_id}: added {', '.join(result.added)}")
    print("Seeding complete.")


if __name__ == "__main__":
    asyncio.run(main())
