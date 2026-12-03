"""The words a business owner is shown about a practice's access, from one source.

docs/CA_CS_ADVISOR_CONSENT_PLAN.md §7, §8. The consent page, the stored consent record, the
certificate and the emails all draw from here. That way the sentence someone agreed to is
the sentence they are later shown, the same principle as ``engagement.access_summary``.

Phase 1 is honest about a limit. Every books-family service (books, GST, TDS, ITR)
projects the same ``ledger_write`` rung, because the permission model has no narrower role
for GST, TDS or income-tax work yet (plan §7, Phase 3). So when those services are chosen
without bookkeeping, the page says plainly that the firm gets bookkeeping access anyway.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable

from app.core.config import get_settings

BOOKS_SERVICES = frozenset({"books", "gst", "tds", "itr"})
SERVICE_ORDER = ("books", "gst", "tds", "itr", "secretarial")

SERVICE_LABELS = {
    "books": "Bookkeeping",
    "gst": "GST returns",
    "tds": "TDS returns",
    "itr": "Income tax",
    "secretarial": "Secretarial compliance",
}

SERVICE_ACCESS = {
    "books": "Read every transaction in your accounts; record, import, cancel and correct entries; "
             "maintain customers, suppliers, items and fixed assets. Cannot delete records.",
    "gst": "Read your books, and prepare your GST returns (GSTR-1, GSTR-3B and the others that apply) and "
           "the GSTR-2B reconciliation. Cannot record or change entries.",
    "tds": "Read your books, and prepare your TDS returns (Form 26Q) and Form 16A. Cannot record or change entries.",
    "itr": "Read your books, and prepare your income-tax computation and return. Cannot record or change entries.",
    "secretarial": "Full access to statutory registers, meetings and filings for your entity. "
                   "No access to change your accounts.",
}


BANKING_INCLUDED = "Bank statements and payment details are included."
BANKING_EXCLUDED = "Bank statements and payment details are excluded."
ALWAYS_EXCLUDED = (
    "Deleting records",
    "Identity documents (KYC)",
    "Payroll",
    "Managing your users and team",
)
PERIOD = "From the date you consent until you end it. You can end it at any time from Advisors."
# A business-started request goes live when the practice accepts, not when the owner consents.
PERIOD_ON_ACCEPT = (
    "From the date the practice accepts until you end it. You can end it at any time from Advisors. "
    "If the practice does not accept within 14 days of the request, nothing is shared."
)

FIRM_KIND_LABELS = {
    "ca": "Chartered Accountants",
    "cs": "Company Secretaries",
    "ca_cs": "Chartered Accountants and Company Secretaries",
}


def ordered(services: Iterable[str]) -> list[str]:
    chosen = set(services)
    return [s for s in SERVICE_ORDER if s in chosen]


def firm_kind_label(kind: str | None) -> str:
    return FIRM_KIND_LABELS.get(kind or "", "Practice")


def terms_for(services: Iterable[str], include_banking: bool) -> dict:
    """The engagement terms a set of services needs.

    Phase 3: only "Bookkeeping" writes (``ledger_write``). GST, TDS and income-tax work read
    the books (``ledger_read``), and ``engagement.roles_for`` adds one role per return service.
    Bank statements come only with bookkeeping, which is the work that reconciles them.
    """
    chosen = set(services)
    accounting = bool(chosen & BOOKS_SERVICES)
    secretarial = "secretarial" in chosen
    scope = "both" if accounting and secretarial else ("accounting" if accounting else "secretarial")
    books = "books" in chosen
    return {
        "scope": scope,
        "secretarial_access": "write",
        "financial_access": ("ledger_write" if books else "ledger_read") if accounting else "none",
        "include_banking": bool(books and include_banking),
    }


def mask_email(email: str) -> str:
    local, _, domain = (email or "").partition("@")
    if not domain:
        return "•••"
    return f"{local[:1]}•••@{domain}"


def mask_gstin(gstin: str | None) -> str | None:
    if not gstin or len(gstin) < 15:
        return gstin
    return f"{gstin[:7]}••••{gstin[11:]}"


def request_reference(invitation_id) -> str:
    return f"REQ-{str(invitation_id).replace('-', '')[:8].upper()}"


def render_authorisation(
    *,
    client_name: str,
    firm_name: str,
    firm_kind: str | None,
    services: Iterable[str],
    include_banking: bool,
    terms_version: str,
    terms_sha256: str,
    period: str = PERIOD,
) -> str:
    """The canonical text of what the owner saw and agreed to. Stored whole in the consent
    record, hashed, and printed on the certificate."""
    chosen = ordered(services)
    lines = [
        f"AUTHORISATION OF PROFESSIONAL ACCESS ON {get_settings().product_name.upper()}",
        "",
        f"Business: {client_name}",
        f"Practice: {firm_name}, {firm_kind_label(firm_kind)}",
        "",
        "Services and access:",
        *[f"- {SERVICE_LABELS[s]}: {SERVICE_ACCESS[s]}" for s in chosen],
    ]
    if "books" in chosen:
        lines += ["", BANKING_INCLUDED if include_banking else BANKING_EXCLUDED]
    lines += [
        "",
        "Not included: " + "; ".join(ALWAYS_EXCLUDED) + ".",
        f"Period: {period}",
        f"Terms: version {terms_version} (SHA-256 {terms_sha256}).",
        "",
        "Declarations:",
        f"- I am authorised to give this consent on behalf of {client_name}.",
        "- I have read and agree to the terms.",
    ]
    return "\n".join(lines) + "\n"


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
