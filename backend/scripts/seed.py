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
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.database import async_session_factory  # noqa: E402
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

# Default permission matrix: (role, doctype, allowed actions).
# Extended by later modules as their doctypes are migrated.
_ACCOUNTS_TXN_ALL = ["read", "write", "create", "submit", "cancel", "amend", "print", "email", "report"]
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
    # gets the write/submit/cancel actions; other managers can watch the run.
    ("Accounts Manager", "Data Migration", _ACCOUNTS_TXN_ALL),
    ("Accounts User", "Data Migration", ["read", "report"]),
    ("Stock Manager", "Data Migration", ["read", "report"]),
    ("Sales Manager", "Data Migration", ["read", "report"]),
    ("Purchase Manager", "Data Migration", ["read", "report"]),
    # Module 13 — Company Secretarial & Governance.
    *_SECRETARIAL_PERMISSIONS,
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

    existing_roles = set((await db.execute(select(Role.name))).scalars().all())
    for row in _load("roles.json"):
        if row["name"] not in existing_roles:
            db.add(Role(**row))
    await db.flush()

    await _seed_hsn_codes(db)
    await _seed_secretarial_rules(db)
    await _seed_secretarial_packs(db)


async def _seed_secretarial_packs(db: AsyncSession) -> None:
    """Load the document content packs as **draft**, same gate as the rules.

    Each pack's fragments are validated as block trees on load rather than at render
    time, so a malformed pack is a seeding failure a developer sees, never a broken
    document a client sees.
    """
    from app.models.secretarial import SecretarialContentPack
    from app.services.secretarial import blocks as block_lib

    existing = set(
        (
            await db.execute(
                select(SecretarialContentPack.code, SecretarialContentPack.version).where(
                    SecretarialContentPack.company_id.is_(None)
                )
            )
        ).all()
    )
    added = 0
    for row in _load("secretarial_content_packs.json"):
        if (row["code"], 1) in existing:
            continue
        for name, tree in (row.get("fragments") or {}).items():
            block_lib.validate_tree(tree, where=f"{row['code']}.{name}")
        db.add(
            SecretarialContentPack(
                company_id=None,
                version=1,
                is_system=True,
                review_status="draft",
                **row,
            )
        )
        added += 1
    if added:
        await db.flush()
        print(f"Seeded {added} secretarial content packs (draft — awaiting legal review)")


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

    existing = set(
        (
            await db.execute(
                select(SecretarialComplianceRule.code, SecretarialComplianceRule.version).where(
                    SecretarialComplianceRule.company_id.is_(None)
                )
            )
        ).all()
    )
    added = 0
    for row in _load("secretarial_compliance_rules.json"):
        if (row["code"], 1) in existing:
            continue
        db.add(
            SecretarialComplianceRule(
                company_id=None,
                version=1,
                is_system=True,
                is_active=True,
                review_status="draft",
                authority="MCA",
                **row,
            )
        )
        added += 1
    if added:
        await db.flush()
        print(f"Seeded {added} secretarial compliance rules (draft — awaiting legal review)")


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
    perm = await db.scalar(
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
_ROLE_MIRRORS: tuple[tuple[str, tuple[str, ...], frozenset[str], frozenset[str]], ...] = (
    ("Practice Accountant", _ACCOUNTING_WORK_SOURCES, frozenset({"can_read_restricted"}), frozenset()),
    ("Delegated CA Bookkeeping", _ACCOUNTING_WORK_SOURCES, frozenset({"can_delete", "can_read_restricted"}),
     _RETURN_DOCTYPES),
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


async def seed_permissions(db: AsyncSession) -> None:
    for role, doctype, actions in DEFAULT_PERMISSIONS:
        await _grant(db, role, doctype, actions)
    # Metadata-engine masters declare their own default permissions on the
    # descriptor, so adding a descriptor also seeds its RolePermission rows.
    for descriptor in REGISTRY.values():
        for role, actions in descriptor.permissions.items():
            await _grant(db, role, descriptor.permission_name, actions)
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
    print("Seeding complete.")


if __name__ == "__main__":
    asyncio.run(main())
