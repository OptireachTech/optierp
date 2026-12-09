"""Own documents only (docs/USER_AND_ACCESS_MANAGEMENT_PLAN.md §20, Phase 6).

An owner can limit a team member, per area, to the documents they raised (``owner``). The limit
is enforced by Postgres: each table below carries restrictive ``own_documents_*`` policies
(migration 0133) that pass a row only if the table is not in the transaction's ``app.own_only``
setting or the row's ``owner`` is ``app.user_id``. ``get_tenant_db`` sets both per request.

The migration copies these tables; ``tests/unit/test_document_scopes.py`` keeps them in step.
"""

from __future__ import annotations

# area -> {doctype: table}
OWN_DOCUMENT_AREAS: dict[str, dict[str, str]] = {
    "selling": {
        "Quotation": "quotations",
        "Sales Order": "sales_orders",
        "Delivery Note": "delivery_notes",
        "Sales Invoice": "sales_invoices",
    },
    "buying": {
        "Material Request": "material_requests",
        "Request for Quotation": "requests_for_quotation",
        "Supplier Quotation": "supplier_quotations",
        "Purchase Order": "purchase_orders",
        "Purchase Receipt": "purchase_receipts",
        "Purchase Invoice": "purchase_invoices",
    },
}

AREA_LABELS = {"selling": "Sales documents", "buying": "Purchase documents"}

SCOPED_TABLES: frozenset[str] = frozenset(t for docs in OWN_DOCUMENT_AREAS.values() for t in docs.values())


def own_only_setting(areas: set[str] | list[str]) -> str:
    """The ``app.own_only`` value for these areas: ``,table,table,`` (empty for none).

    Built only from the constant table names above, so it is safe to put in SQL text.
    """
    tables = sorted({t for a in areas for t in OWN_DOCUMENT_AREAS.get(a, {}).values()})
    return "," + ",".join(tables) + "," if tables else ""


def area_of(doctype: str) -> str | None:
    return next((a for a, docs in OWN_DOCUMENT_AREAS.items() if doctype in docs), None)
