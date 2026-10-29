"""B1 Sales Analysis and C1 Purchase Analysis: one report on mirrored tables.

Pick a dimension (customer, item, item group, territory, party group or month) and get the
period's net value per member, its share, and the change against an earlier period.
"""

import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ValidationError
from app.schemas.report_envelope import ChartHint, Column, DrillLink, ReportResult
from app.services.reports import common, dimensions
from app.services.reports.common import ZERO, money
from app.services.reports.registry import Param, register_report

_COMPARE = ("previous_period", "same_period_last_year", "none")


def _pct(value: Decimal | None) -> Decimal | None:
    return None if value is None else money(value)


async def _analyse(
    db: AsyncSession,
    company_id: uuid.UUID,
    *,
    side: str,
    report_id: str,
    title: str,
    noun: str,
    group_by: str,
    from_date: date | None,
    to_date: date | None,
    compare: str,
    top_n: int,
) -> ReportResult:
    to_date = to_date or date.today()
    from_date = from_date or common.indian_fy(to_date).from_date
    if from_date > to_date:
        raise ValidationError("from_date must be on or before to_date")
    if top_n < 1:
        raise ValidationError("top_n must be at least 1")

    period = common.Period(from_date, to_date)
    # Months are the members themselves, so there is no like-for-like earlier month to set against.
    comparing = compare != "none" and group_by != "month"
    compare_period = None
    if comparing:
        compare_period = (
            common.same_period_last_year(period)
            if compare == "same_period_last_year"
            else common.previous_period(period)
        )

    now = await dimensions.summarise(db, company_id, side=side, dimension=group_by, period=period)
    earlier = (
        await dimensions.summarise(db, company_id, side=side, dimension=group_by, period=compare_period)
        if compare_period
        else None
    )
    merged = dimensions.merge_rows(now, earlier)
    if group_by == "month":
        merged.sort(key=lambda r: r[0])

    total = sum((a.amount for a in now.values()), ZERO)
    earlier_total = sum((a.amount for a in earlier.values()), ZERO) if earlier is not None else None

    rows = []
    for rank, (key, name, agg, before) in enumerate(merged, start=1):
        if agg.amount == ZERO and not before:
            continue
        rows.append(
            {
                "rank": rank,
                "key": key,
                "name": name,
                "amount": money(agg.amount),
                "share_pct": _pct(common.pct(agg.amount, total)),
                "qty": agg.qty,
                "invoices": agg.documents,
                "previous_amount": None if before is None else money(before),
                "change": None if before is None else money(agg.amount - before),
                "change_pct": None if before is None else _pct(common.pct_change(agg.amount, before)),
            }
        )
    shown = rows if group_by == "month" else rows[:top_n]

    columns = [
        Column(key="rank", label="#", type="int"),
        Column(key="name", label=(dimensions.SALES_DIMENSIONS | dimensions.PURCHASE_DIMENSIONS)[group_by]),
        Column(key="amount", label="Net value", type="money"),
        Column(key="share_pct", label="Share", type="percent"),
    ]
    if group_by == "item":
        columns.append(Column(key="qty", label="Qty", type="qty"))
    columns.append(Column(key="invoices", label="Invoices", type="int"))
    if comparing:
        columns += [
            Column(key="previous_amount", label="Compared with", type="money"),
            Column(key="change", label="Change", type="money"),
            Column(key="change_pct", label="Change %", type="percent"),
        ]
    drill_doctype = {"customer": "Customer", "supplier": "Supplier", "item": "Item"}.get(group_by)
    notes = [
        f"{noun} = pre-tax value of submitted {side} invoice lines in company currency, less "
        f"{'credit' if side == 'sales' else 'debit'} notes. Opening invoices are excluded.",
        "Share = member's value ÷ total value × 100. Change % = (this period − compared period) ÷ |compared "
        "period| × 100; blank when the compared period had none.",
        "Invoices counts the invoices that include the member (credit / debit notes are not counted); an invoice "
        "with lines for several items appears under each, so the counts can add up to more than the invoices raised.",
    ]
    if compare_period:
        notes.append(f"Compared with {compare_period.from_date:%d-%m-%Y} to {compare_period.to_date:%d-%m-%Y}.")
    if group_by == "month":
        notes.append("Months are listed in date order and are not compared with an earlier period.")
    if group_by == "item":
        notes.append("Free-text lines with no item master are grouped by the name typed on the invoice.")
    if len(rows) > len(shown):
        notes.append(f"Showing the top {top_n} of {len(rows)}; the totals cover all of them.")

    return ReportResult(
        id=report_id,
        title=title,
        from_date=from_date,
        to_date=to_date,
        filters={
            "group_by": group_by, "compare": compare, "top_n": top_n,
            **({"compare_from": compare_period.from_date, "compare_to": compare_period.to_date} if compare_period else {}),
        },
        columns=columns,
        rows=shown,
        totals={
            "total_value": money(total),
            "members": len(rows),
            **(
                {
                    "compared_total": money(earlier_total),
                    "change": money(total - earlier_total),
                    "change_pct": _pct(common.pct_change(total, earlier_total)),
                }
                if earlier_total is not None
                else {}
            ),
        },
        total_types={"members": "int", "change_pct": "percent"},
        notes=notes,
        drill=[DrillLink(label=drill_doctype, doctype=drill_doctype, id_key="key")] if drill_doctype else [],
        chart=ChartHint(kind="line" if group_by == "month" else "bar", x="name", y=["amount"]),
    )


@register_report(
    id="sales-analysis",
    title="Sales Analysis",
    description="Net sales broken down by customer, item, item group, territory, customer group or month, "
    "with share and the change against an earlier period.",
    category="Sales & customers",
    permission=("Sales Invoice", "report"),
    params=(
        Param("from_date", "From", "date"),
        Param("to_date", "To", "date"),
        Param("group_by", "Break down by", "str", default="customer", choices=tuple(dimensions.SALES_DIMENSIONS)),
        Param("compare", "Compare with", "str", default="previous_period", choices=_COMPARE),
        Param("top_n", "Show top", "int", default=50),
    ),
)
async def sales_analysis(
    db: AsyncSession,
    company_id: uuid.UUID,
    *,
    from_date: date | None = None,
    to_date: date | None = None,
    group_by: str = "customer",
    compare: str = "previous_period",
    top_n: int = 50,
) -> ReportResult:
    return await _analyse(
        db, company_id, side="sales", report_id="sales-analysis", title="Sales Analysis", noun="Net sales",
        group_by=group_by, from_date=from_date, to_date=to_date, compare=compare, top_n=top_n,
    )


@register_report(
    id="purchase-analysis",
    title="Purchase Analysis",
    description="Net purchases broken down by supplier, item, item group, supplier group or month, "
    "with share and the change against an earlier period.",
    category="Purchasing & suppliers",
    permission=("Purchase Invoice", "report"),
    params=(
        Param("from_date", "From", "date"),
        Param("to_date", "To", "date"),
        Param("group_by", "Break down by", "str", default="supplier", choices=tuple(dimensions.PURCHASE_DIMENSIONS)),
        Param("compare", "Compare with", "str", default="previous_period", choices=_COMPARE),
        Param("top_n", "Show top", "int", default=50),
    ),
)
async def purchase_analysis(
    db: AsyncSession,
    company_id: uuid.UUID,
    *,
    from_date: date | None = None,
    to_date: date | None = None,
    group_by: str = "supplier",
    compare: str = "previous_period",
    top_n: int = 50,
) -> ReportResult:
    return await _analyse(
        db, company_id, side="purchase", report_id="purchase-analysis", title="Purchase Analysis",
        noun="Net purchases", group_by=group_by, from_date=from_date, to_date=to_date, compare=compare, top_n=top_n,
    )
