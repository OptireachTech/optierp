"""Group-by-dimension helper for the sales and purchase analysis reports.

One query shape — invoice lines summed by customer / supplier / item / item group / territory /
party group / month — so B1 and C1 are the same report on mirrored tables. Amounts are the
pre-tax company-currency line value (``base_net_amount``); credit and debit notes carry negative
lines, so they net off.
"""

import uuid
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import String, case, cast, func, literal, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.accounts import PurchaseInvoice, PurchaseInvoiceItem, SalesInvoice, SalesInvoiceItem
from app.models.buying import Supplier, SupplierGroup
from app.models.selling import Customer, CustomerGroup, Territory
from app.models.stock import Item, ItemGroup
from app.services.reports.common import ZERO, Period

NO_GROUP = "(none)"

SALES_DIMENSIONS = {
    "customer": "Customer",
    "item": "Item",
    "item_group": "Item group",
    "territory": "Territory",
    "customer_group": "Customer group",
    "month": "Month",
}
PURCHASE_DIMENSIONS = {
    "supplier": "Supplier",
    "item": "Item",
    "item_group": "Item group",
    "supplier_group": "Supplier group",
    "month": "Month",
}


@dataclass(frozen=True)
class Aggregate:
    name: str
    amount: Decimal
    qty: Decimal
    documents: int  # invoices, not counting credit / debit notes


def dimension_parts(side: str, dimension: str):
    """The invoice and line models for ``side`` and, for ``dimension``, the id and display-name expressions and the
    joins it needs (``(target, onclause, outer)`` tuples). Shared by the analysis, returns and pricing queries."""
    sales = side == "sales"
    invoice, line = (SalesInvoice, SalesInvoiceItem) if sales else (PurchaseInvoice, PurchaseInvoiceItem)
    party, party_fk = (Customer, invoice.customer_id) if sales else (Supplier, invoice.supplier_id)
    party_name = Customer.customer_name if sales else Supplier.supplier_name

    # Each dimension: the id and display-name expressions, and the extra joins it needs.
    joins: list[tuple] = []  # (target, onclause, outer)
    if dimension == "customer" or dimension == "supplier":
        key, name = cast(party.id, String), party_name
        joins.append((party, party.id == party_fk, False))
    elif dimension == "item":
        key = func.coalesce(cast(line.item_id, String), literal("name:") + line.item_name)
        name = func.coalesce(Item.item_name, line.item_name)
        joins.append((Item, Item.id == line.item_id, True))
    elif dimension == "item_group":
        key = func.coalesce(cast(ItemGroup.id, String), literal(NO_GROUP))
        name = func.coalesce(ItemGroup.item_group_name, literal(NO_GROUP))
        joins += [(Item, Item.id == line.item_id, True), (ItemGroup, ItemGroup.id == Item.item_group_id, True)]
    elif dimension == "territory":
        key = func.coalesce(cast(Territory.id, String), literal(NO_GROUP))
        name = func.coalesce(Territory.territory_name, literal(NO_GROUP))
        joins += [(Customer, Customer.id == party_fk, False), (Territory, Territory.id == Customer.territory_id, True)]
    elif dimension == "customer_group":
        key = func.coalesce(cast(CustomerGroup.id, String), literal(NO_GROUP))
        name = func.coalesce(CustomerGroup.customer_group_name, literal(NO_GROUP))
        joins += [
            (Customer, Customer.id == party_fk, False),
            (CustomerGroup, CustomerGroup.id == Customer.customer_group_id, True),
        ]
    elif dimension == "supplier_group":
        key = func.coalesce(cast(SupplierGroup.id, String), literal(NO_GROUP))
        name = func.coalesce(SupplierGroup.supplier_group_name, literal(NO_GROUP))
        joins += [
            (Supplier, Supplier.id == party_fk, False),
            (SupplierGroup, SupplierGroup.id == Supplier.supplier_group_id, True),
        ]
    elif dimension == "month":
        key = name = func.to_char(invoice.posting_date, "YYYY-MM")
    else:
        raise ValueError(f"unknown dimension {dimension!r}")
    return invoice, line, key, name, joins


async def summarise(
    db: AsyncSession, company_id: uuid.UUID, *, side: str, dimension: str, period: Period,
    returns: bool | None = None,
) -> dict[str, Aggregate]:
    """Totals per dimension value for ``period``. ``side`` is "sales" or "purchase".

    ``returns`` None adds credit / debit notes into the totals (net); True keeps only the notes (their amounts are
    negative and ``documents`` counts the notes); False keeps only ordinary invoices."""
    invoice, line, key, name, joins = dimension_parts(side, dimension)

    stmt = (
        select(
            key, name,
            func.coalesce(func.sum(line.base_net_amount), 0),
            func.coalesce(func.sum(line.qty), 0),
            func.count(func.distinct(case((invoice.is_return.is_(bool(returns)), invoice.id)))),
        )
        .select_from(line)
        .join(invoice, invoice.id == line.invoice_id)
    )
    if returns is not None:
        stmt = stmt.where(invoice.is_return.is_(returns))
    for target, on, outer in joins:
        stmt = stmt.outerjoin(target, on) if outer else stmt.join(target, on)
    stmt = stmt.where(
        invoice.company_id == company_id,
        invoice.docstatus == 1,
        invoice.is_opening.is_(False),
        invoice.posting_date >= period.from_date,
        invoice.posting_date <= period.to_date,
    ).group_by(key, name)

    out: dict[str, Aggregate] = {}
    for k, label, amount, qty, documents in (await db.execute(stmt)).all():
        out[str(k)] = Aggregate(label, Decimal(amount), Decimal(qty), int(documents))
    return out


def merge_rows(
    current: dict[str, Aggregate], earlier: dict[str, Aggregate] | None
) -> list[tuple[str, str, Aggregate, Decimal | None]]:
    """(key, name, current aggregate, earlier amount or None) for every value in either period,
    largest current amount first."""
    keys = set(current) | set(earlier or {})
    rows = []
    for k in keys:
        now = current.get(k) or Aggregate((earlier or {})[k].name, ZERO, ZERO, 0)
        before = None if earlier is None else (earlier[k].amount if k in earlier else ZERO)
        rows.append((k, now.name, now, before))
    rows.sort(key=lambda r: (-r[2].amount, r[1]))
    return rows
