"""Drafts waiting for the signed-in person to submit, across document types.

One UNION over each document table's drafts (``docstatus = 0``). Two things narrow it for the
caller, both the ones the rest of the API already applies:

* the doctype must carry the ``submit`` action for one of their roles (an ``if_owner`` grant
  narrows that doctype to their own drafts);
* "own documents only" members are limited by Postgres itself (migration 0133's restrictive
  policies, armed by ``get_tenant_db``), so the query needs no extra code for it.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import Select, String, cast, func, literal, null, select, union_all
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import has_permission
from app.core.security import CurrentUser
from app.models.accounts.gl import JournalEntry
from app.models.accounts.invoicing import PurchaseInvoice, SalesInvoice
from app.models.accounts.payments import PaymentEntry
from app.models.buying import PurchaseOrder
from app.models.core import User
from app.models.selling import Customer, Quotation, SalesOrder
from app.models.buying import Supplier
from app.models.stock import DeliveryNote, MaterialRequest, PurchaseReceipt, StockEntry, StockReconciliation


@dataclass(frozen=True)
class _Spec:
    doctype: str
    model: type
    path: str  # the API collection the document lives at
    party: object | None = None  # a column or SQL expression giving the party's name
    amount: object | None = None


def _customer_name(col):
    return select(Customer.customer_name).where(Customer.id == col).scalar_subquery()


def _supplier_name(col):
    return select(Supplier.supplier_name).where(Supplier.id == col).scalar_subquery()


def _specs() -> list[_Spec]:
    from sqlalchemy import case  # noqa: PLC0415

    return [
        _Spec("Quotation", Quotation, "/quotations", _customer_name(Quotation.customer_id), Quotation.grand_total),
        _Spec("Sales Order", SalesOrder, "/sales-orders", _customer_name(SalesOrder.customer_id), SalesOrder.grand_total),
        _Spec("Sales Invoice", SalesInvoice, "/sales-invoices", _customer_name(SalesInvoice.customer_id), SalesInvoice.grand_total),
        _Spec("Delivery Note", DeliveryNote, "/delivery-notes", _customer_name(DeliveryNote.customer_id), DeliveryNote.grand_total),
        _Spec("Purchase Order", PurchaseOrder, "/purchase-orders", _supplier_name(PurchaseOrder.supplier_id), PurchaseOrder.grand_total),
        _Spec("Purchase Invoice", PurchaseInvoice, "/purchase-invoices", _supplier_name(PurchaseInvoice.supplier_id), PurchaseInvoice.grand_total),
        _Spec("Purchase Receipt", PurchaseReceipt, "/purchase-receipts", _supplier_name(PurchaseReceipt.supplier_id), PurchaseReceipt.grand_total),
        _Spec(
            "Payment Entry", PaymentEntry, "/payment-entries",
            case(
                (PaymentEntry.party_type == "Customer", _customer_name(PaymentEntry.party_id)),
                (PaymentEntry.party_type == "Supplier", _supplier_name(PaymentEntry.party_id)),
                else_=null(),
            ),
            PaymentEntry.paid_amount,
        ),
        _Spec("Journal Entry", JournalEntry, "/journal-entries", None, JournalEntry.total_debit),
        _Spec("Stock Entry", StockEntry, "/stock-entries", None, StockEntry.total_amount),
        _Spec("Material Request", MaterialRequest, "/material-requests"),
        _Spec("Stock Reconciliation", StockReconciliation, "/stock-reconciliations"),
    ]


async def _allowed(db: AsyncSession, user: CurrentUser, doctype: str) -> tuple[bool, bool]:
    """(may submit, only their own drafts)."""
    if await has_permission(db, user, doctype, "submit"):
        return True, False
    if await has_permission(db, user, doctype, "submit", doc_owner=user.id):
        return True, True
    return False, False


async def _selects(db: AsyncSession, user: CurrentUser, doctype: str | None) -> list[Select]:
    parts: list[Select] = []
    for spec in _specs():
        if doctype and spec.doctype != doctype:
            continue
        ok, own_only = await _allowed(db, user, spec.doctype)
        if not ok:
            continue
        m = spec.model
        stmt = select(
            literal(spec.doctype).label("doctype"),
            cast(m.id, String).label("id"),
            m.name.label("name"),
            (spec.party if spec.party is not None else null()).label("party_name"),
            (spec.amount if spec.amount is not None else null()).label("amount"),
            m.posting_date.label("posting_date"),
            cast(m.owner, String).label("created_by_id"),
            m.creation.label("creation"),
            literal(spec.path).label("path"),
        ).where(m.company_id == user.company_id, m.docstatus == 0)
        if own_only:
            stmt = stmt.where(m.owner == user.id)
        parts.append(stmt)
    return parts


async def list_pending(
    db: AsyncSession, user: CurrentUser, *, page: int, page_size: int, doctype: str | None = None
) -> dict:
    parts = await _selects(db, user, doctype)
    if not parts:
        return {"items": [], "total": 0, "page": page, "page_size": page_size, "by_doctype": {}}
    union = union_all(*parts).subquery()

    total = (await db.execute(select(func.count()).select_from(union))).scalar_one()
    by_doctype = dict(
        (await db.execute(select(union.c.doctype, func.count()).group_by(union.c.doctype))).all()
    )
    rows = (
        await db.execute(
            select(union).order_by(union.c.creation.desc(), union.c.id).limit(page_size).offset((page - 1) * page_size)
        )
    ).mappings().all()

    owner_ids = {uuid.UUID(r["created_by_id"]) for r in rows if r["created_by_id"]}
    names: dict[uuid.UUID, str] = {}
    if owner_ids:
        for u in (await db.execute(select(User).where(User.id.in_(owner_ids)))).scalars():
            names[u.id] = u.full_name
    items = [
        {
            "doctype": r["doctype"],
            "id": r["id"],
            "number": r["name"],
            "party_name": r["party_name"],
            "amount": Decimal(r["amount"]) if r["amount"] is not None else None,
            "posting_date": r["posting_date"],
            "created_at": r["creation"],
            "created_by_id": r["created_by_id"],
            "created_by_name": names.get(uuid.UUID(r["created_by_id"])) if r["created_by_id"] else None,
            "path": f"{r['path']}/{r['id']}",
        }
        for r in rows
    ]
    return {"items": items, "total": total, "page": page, "page_size": page_size, "by_doctype": by_doctype}


async def count_pending(db: AsyncSession, user: CurrentUser) -> dict:
    parts = await _selects(db, user, None)
    if not parts:
        return {"total": 0, "by_doctype": {}}
    union = union_all(*parts).subquery()
    by_doctype = dict((await db.execute(select(union.c.doctype, func.count()).group_by(union.c.doctype))).all())
    return {"total": sum(by_doctype.values()), "by_doctype": by_doctype}
