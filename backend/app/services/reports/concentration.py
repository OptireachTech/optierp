"""C2 Supplier Concentration & Dependency: how much of the spend sits with a few suppliers, and which items have only one.

The purchasing mirror of Top Customers (B3): ranked spend with running share and ABC class, plus the Herfindahl index.
The second view lists items bought from a single supplier in the period, which is where a supply failure hurts most.
"""

import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import String, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ValidationError
from app.models.accounts import PurchaseInvoice, PurchaseInvoiceItem
from app.models.buying import Supplier
from app.models.stock import Item
from app.schemas.report_envelope import ChartHint, Column, DrillLink, ReportResult
from app.services.reports import common, dimensions
from app.services.reports.common import ZERO, money
from app.services.reports.registry import Param, register_report


def _round(value: Decimal | None) -> Decimal | None:
    return None if value is None else money(value)


@register_report(
    id="supplier-concentration",
    title="Supplier Concentration & Dependency",
    description="How much of your spend sits with a few suppliers (ranked, with share and the Herfindahl index), and "
    "which items you buy from only one supplier.",
    category="Purchasing & suppliers",
    permission=("Purchase Invoice", "report"),
    params=(
        Param("from_date", "From", "date"),
        Param("to_date", "To", "date"),
        Param("view", "Show", "str", default="suppliers", choices=("suppliers", "single_source_items")),
        Param("top_n", "Show top", "int", default=20),
    ),
)
async def supplier_concentration(
    db: AsyncSession,
    company_id: uuid.UUID,
    *,
    from_date: date | None = None,
    to_date: date | None = None,
    view: str = "suppliers",
    top_n: int = 20,
) -> ReportResult:
    to_date = to_date or date.today()
    from_date = from_date or common.indian_fy(to_date).from_date
    if from_date > to_date:
        raise ValidationError("from_date must be on or before to_date")
    if top_n < 1:
        raise ValidationError("top_n must be at least 1")
    period = common.Period(from_date, to_date)

    spend = await dimensions.summarise(db, company_id, side="purchase", dimension="supplier", period=period)
    ranked_all = sorted(((k, a) for k, a in spend.items() if a.amount > ZERO), key=lambda kv: (-kv[1].amount, kv[1].name))
    total = sum((a.amount for _k, a in ranked_all), ZERO)

    def top_share(n: int) -> Decimal | None:
        return None if total == ZERO else _round(common.pct(sum((a.amount for _k, a in ranked_all[:n]), ZERO), total))

    singles = await _single_source(db, company_id, period)
    totals = {
        "total_spend": money(total),
        "suppliers": len(ranked_all),
        "top_1_share": top_share(1),
        "top_5_share": top_share(5),
        "top_10_share": top_share(10),
        "hhi": _round(common.hhi(a.amount for _k, a in ranked_all)),
        "single_source_items": len(singles),
        "single_source_spend": money(sum((s["spend"] for s in singles), ZERO)),
    }
    total_types = {
        "suppliers": "int", "top_1_share": "percent", "top_5_share": "percent", "top_10_share": "percent",
        "hhi": "qty", "single_source_items": "int",
    }
    notes = [
        "Spend = pre-tax value of submitted purchase invoices, less debit notes, in company currency. Suppliers whose "
        "debit notes exceed their purchases are left out.",
        "Class A = suppliers that together take the first 80% of spend, B = the next 15%, C = the rest. The supplier that "
        "crosses a line belongs to the higher class.",
        common.HHI.text,
        "A single-source item was bought from only one supplier in the period. Items typed in free text on an invoice "
        "(no item record) are not checked, and an item may have another supplier outside the period.",
    ]

    if view == "single_source_items":
        rows = sorted(singles, key=lambda s: (-s["spend"], s["item_name"]))
        shown = rows[:top_n]
        return ReportResult(
            id="supplier-concentration",
            title="Supplier Concentration & Dependency",
            from_date=from_date,
            to_date=to_date,
            filters={"view": view, "top_n": top_n},
            columns=[
                Column(key="item_name", label="Item"),
                Column(key="supplier_name", label="Only supplier"),
                Column(key="spend", label="Spend", type="money"),
                Column(key="invoices", label="Invoices", type="int"),
                Column(key="supplier_share_pct", label="Share of that supplier's spend", type="percent"),
            ],
            rows=[{**s, "spend": money(s["spend"])} for s in shown],
            totals=totals,
            total_types=total_types,
            notes=[*notes, *([f"Showing the top {top_n} of {len(rows)}."] if len(rows) > top_n else [])],
            drill=[DrillLink(label="Supplier", doctype="Supplier", id_key="supplier_id")],
            chart=ChartHint(kind="bar", x="item_name", y=["spend"]),
        )

    out, cumulative = [], ZERO
    for rank, (key, agg) in enumerate(ranked_all, start=1):
        before = cumulative
        cumulative += agg.amount
        before_pct = common.pct(before, total) or ZERO
        out.append(
            {
                "rank": rank,
                "supplier_id": key,
                "supplier_name": agg.name,
                "spend": money(agg.amount),
                "share_pct": _round(common.pct(agg.amount, total)),
                "cumulative_pct": _round(common.pct(cumulative, total)),
                "abc_class": common.abc_class(before_pct),
            }
        )
    return ReportResult(
        id="supplier-concentration",
        title="Supplier Concentration & Dependency",
        from_date=from_date,
        to_date=to_date,
        filters={"view": view, "top_n": top_n},
        columns=[
            Column(key="rank", label="#", type="int"),
            Column(key="supplier_name", label="Supplier"),
            Column(key="spend", label="Spend", type="money"),
            Column(key="share_pct", label="Share", type="percent"),
            Column(key="cumulative_pct", label="Cumulative", type="percent"),
            Column(key="abc_class", label="Class"),
        ],
        rows=out[:top_n],
        totals=totals,
        total_types=total_types,
        notes=[*notes, *([f"Showing the top {top_n} of {len(out)}; the totals cover all suppliers."] if len(out) > top_n else [])],
        drill=[DrillLink(label="Supplier", doctype="Supplier", id_key="supplier_id")],
        chart=ChartHint(kind="bar", x="supplier_name", y=["spend"]),
    )


async def _single_source(db: AsyncSession, company_id: uuid.UUID, period: common.Period) -> list[dict]:
    """Items bought from exactly one supplier in the period, with that supplier and the spend."""
    invoice, line = PurchaseInvoice, PurchaseInvoiceItem
    spend = func.coalesce(func.sum(line.base_net_amount), 0)
    found = (
        await db.execute(
            select(
                line.item_id,
                func.count(func.distinct(invoice.supplier_id)),
                func.max(cast(invoice.supplier_id, String)),
                spend,
                func.count(func.distinct(invoice.id)),
            )
            .join(invoice, invoice.id == line.invoice_id)
            .where(
                invoice.company_id == company_id,
                invoice.docstatus == 1,
                invoice.is_opening.is_(False),
                invoice.is_return.is_(False),
                invoice.posting_date >= period.from_date,
                invoice.posting_date <= period.to_date,
                line.item_id.is_not(None),
            )
            .group_by(line.item_id)
            .having(func.count(func.distinct(invoice.supplier_id)) == 1, spend > 0)
        )
    ).all()
    if not found:
        return []
    names = dict((await db.execute(select(Item.id, Item.item_name).where(Item.id.in_([r[0] for r in found])))).all())
    suppliers = {
        str(sid): name
        for sid, name in (
            await db.execute(select(Supplier.id, Supplier.supplier_name).where(Supplier.company_id == company_id))
        ).all()
    }
    per_supplier: dict[str, Decimal] = {}
    for _item, _n, supplier_id, amount, _docs in found:
        per_supplier[supplier_id] = per_supplier.get(supplier_id, ZERO) + Decimal(amount)
    spend_by_supplier = await dimensions.summarise(db, company_id, side="purchase", dimension="supplier", period=period)
    return [
        {
            "item_name": names.get(item_id, "(unnamed item)"),
            "supplier_id": supplier_id,
            "supplier_name": suppliers.get(supplier_id, "(unnamed supplier)"),
            "spend": Decimal(amount),
            "invoices": int(docs),
            "supplier_share_pct": _round(
                common.pct(Decimal(amount), spend_by_supplier[supplier_id].amount)
                if supplier_id in spend_by_supplier else None
            ),
        }
        for item_id, _n, supplier_id, amount, docs in found
    ]
