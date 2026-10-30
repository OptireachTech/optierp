"""B13 Sales Returns and C9 Purchase Returns: what came back, against what was invoiced, by customer / supplier / item.

The same query as Sales and Purchase Analysis, split into ordinary invoices and credit / debit notes
(``dimensions.summarise(returns=...)``), so the figures tie to those reports.
"""

import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ValidationError
from app.schemas.report_envelope import ChartHint, Column, ReportResult
from app.services.reports import common, dimensions
from app.services.reports.common import ZERO, money
from app.services.reports.registry import Param, register_report

_DIMENSIONS = {
    "sales": ("customer", "item", "item_group", "customer_group", "territory", "month"),
    "purchase": ("supplier", "item", "item_group", "supplier_group", "month"),
}


async def _returns(
    db: AsyncSession, company_id: uuid.UUID, *, side: str, report_id: str, title: str,
    from_date: date | None, to_date: date | None, group_by: str, top_n: int,
) -> ReportResult:
    sales = side == "sales"
    to_date = to_date or date.today()
    from_date = from_date or common.indian_fy(to_date).from_date
    if from_date > to_date:
        raise ValidationError("from_date must be on or before to_date")
    if top_n < 1:
        raise ValidationError("top_n must be at least 1")
    period = common.Period(from_date, to_date)

    invoiced = await dimensions.summarise(db, company_id, side=side, dimension=group_by, period=period, returns=False)
    returned = await dimensions.summarise(db, company_id, side=side, dimension=group_by, period=period, returns=True)
    total_invoiced = sum((a.amount for a in invoiced.values()), ZERO)
    total_returned = -sum((a.amount for a in returned.values()), ZERO)  # notes carry negative amounts

    rows = []
    for key, back in returned.items():
        value = -back.amount
        base = invoiced.get(key)
        rows.append(
            {
                "name": back.name,
                "invoiced": money(base.amount if base else ZERO),
                "returned": money(value),
                "return_pct": None if base is None else _round(common.pct(value, base.amount)),
                "returned_qty": -back.qty,
                "notes": back.documents,
                "share_pct": _round(common.pct(value, total_returned)),
            }
        )
    rows.sort(key=lambda r: (-r["returned"], r["name"]))
    shown = rows[:top_n]
    word = "credit notes" if sales else "debit notes"
    label = {"customer": "Customer", "supplier": "Supplier", "item": "Item", "item_group": "Item group",
             "customer_group": "Customer group", "supplier_group": "Supplier group", "territory": "Territory",
             "month": "Month"}[group_by]
    return ReportResult(
        id=report_id,
        title=title,
        from_date=from_date,
        to_date=to_date,
        filters={"group_by": group_by, "top_n": top_n},
        columns=[
            Column(key="name", label=label),
            Column(key="invoiced", label="Invoiced" if sales else "Bought", type="money"),
            Column(key="returned", label="Returned", type="money"),
            Column(key="return_pct", label="Returned as % of invoiced", type="percent"),
            Column(key="returned_qty", label="Qty returned", type="qty"),
            Column(key="notes", label=word.capitalize(), type="int"),
            Column(key="share_pct", label="Share of all returns", type="percent"),
        ],
        rows=shown,
        totals={
            "invoiced": money(total_invoiced),
            "returned": money(total_returned),
            "return_pct": _round(common.pct(total_returned, total_invoiced)),
            "notes": sum(a.documents for a in returned.values()),
            "members": len(rows),
        },
        total_types={"return_pct": "percent", "notes": "int", "members": "int"},
        notes=[
            f"Returned = the pre-tax value of submitted {word} dated in the period. Invoiced = the pre-tax value of "
            "ordinary invoices in the same period, in company currency.",
            f"A {word[:-1]} can undo an invoice from an earlier period, so the percentage can exceed 100 for a period "
            "or a single customer or item.",
            "Only rows with returns are listed, largest first; the totals cover everything invoiced in the period. "
            "The return reason is not recorded in OptiERP, so returns cannot be broken down by reason.",
            *([f"Showing the top {top_n} of {len(rows)}."] if len(rows) > top_n else []),
        ],
        chart=ChartHint(kind="bar", x="name", y=["returned"]),
    )


def _round(value: Decimal | None) -> Decimal | None:
    return None if value is None else money(value)


@register_report(
    id="sales-returns-analysis",
    title="Sales Returns Analysis",
    description="What customers sent back (credit notes) against what was invoiced, by customer, item or month — "
    "to spot quality or delivery problems.",
    category="Sales & customers",
    permission=("Sales Invoice", "report"),
    params=(
        Param("from_date", "From", "date"),
        Param("to_date", "To", "date"),
        Param("group_by", "Break down by", "str", default="customer", choices=_DIMENSIONS["sales"]),
        Param("top_n", "Show top", "int", default=50),
    ),
)
async def sales_returns_analysis(
    db: AsyncSession, company_id: uuid.UUID, *, from_date: date | None = None, to_date: date | None = None,
    group_by: str = "customer", top_n: int = 50,
) -> ReportResult:
    return await _returns(
        db, company_id, side="sales", report_id="sales-returns-analysis", title="Sales Returns Analysis",
        from_date=from_date, to_date=to_date, group_by=group_by, top_n=top_n,
    )


@register_report(
    id="purchase-returns-analysis",
    title="Purchase Returns Analysis",
    description="What you sent back to suppliers (debit notes) against what you bought, by supplier, item or month.",
    category="Purchasing & suppliers",
    permission=("Purchase Invoice", "report"),
    params=(
        Param("from_date", "From", "date"),
        Param("to_date", "To", "date"),
        Param("group_by", "Break down by", "str", default="supplier", choices=_DIMENSIONS["purchase"]),
        Param("top_n", "Show top", "int", default=50),
    ),
)
async def purchase_returns_analysis(
    db: AsyncSession, company_id: uuid.UUID, *, from_date: date | None = None, to_date: date | None = None,
    group_by: str = "supplier", top_n: int = 50,
) -> ReportResult:
    return await _returns(
        db, company_id, side="purchase", report_id="purchase-returns-analysis", title="Purchase Returns Analysis",
        from_date=from_date, to_date=to_date, group_by=group_by, top_n=top_n,
    )
