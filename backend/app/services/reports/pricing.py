"""B12 Discount & Price Realisation: how far below the list price the goods were actually sold.

For each invoice line the list price (``price_list_rate``) is set against the rate charged after the line discount.
Credit notes and opening invoices are left out; discounts given on the whole invoice are not part of a line's rate,
so they are not counted here.
"""

import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ValidationError
from app.schemas.report_envelope import ChartHint, Column, ReportResult
from app.services.reports import common, dimensions
from app.services.reports.common import ZERO, money
from app.services.reports.registry import Param, register_report


def _round(value: Decimal | None) -> Decimal | None:
    return None if value is None else money(value)


@register_report(
    id="discount-realisation",
    title="Discount & Price Realisation",
    description="Sales at list price against what was actually charged: the discount given and the price realised, "
    "by customer, item, item group or month.",
    category="Sales & customers",
    permission=("Sales Invoice", "report"),
    params=(
        Param("from_date", "From", "date"),
        Param("to_date", "To", "date"),
        Param("group_by", "Break down by", "str", default="customer", choices=tuple(dimensions.SALES_DIMENSIONS)),
        Param("top_n", "Show top", "int", default=50),
    ),
)
async def discount_realisation(
    db: AsyncSession,
    company_id: uuid.UUID,
    *,
    from_date: date | None = None,
    to_date: date | None = None,
    group_by: str = "customer",
    top_n: int = 50,
) -> ReportResult:
    to_date = to_date or date.today()
    from_date = from_date or common.indian_fy(to_date).from_date
    if from_date > to_date:
        raise ValidationError("from_date must be on or before to_date")
    if top_n < 1:
        raise ValidationError("top_n must be at least 1")
    if group_by not in dimensions.SALES_DIMENSIONS:
        raise ValidationError(f"group_by must be one of: {', '.join(dimensions.SALES_DIMENSIONS)}")

    invoice, line, key, name, joins = dimensions.dimension_parts("sales", group_by)
    # A line with no list price recorded is taken to have been sold at the rate charged (no discount).
    list_rate = case((line.base_price_list_rate > 0, line.base_price_list_rate), else_=line.base_rate)
    list_value = func.coalesce(func.sum(list_rate * line.qty), 0)
    charged = func.coalesce(func.sum(line.base_rate * line.qty), 0)
    stmt = (
        select(
            key, name, list_value, charged, func.coalesce(func.sum(line.qty), 0),
            func.count(case((list_rate - line.base_rate > Decimal("0.005"), line.id))),
        )
        .select_from(line)
        .join(invoice, invoice.id == line.invoice_id)
    )
    for target, on, outer in joins:
        stmt = stmt.outerjoin(target, on) if outer else stmt.join(target, on)
    stmt = stmt.where(
        invoice.company_id == company_id,
        invoice.docstatus == 1,
        invoice.is_opening.is_(False),
        invoice.is_return.is_(False),
        invoice.posting_date >= from_date,
        invoice.posting_date <= to_date,
    ).group_by(key, name)

    rows, total_list, total_charged = [], ZERO, ZERO
    for _key, label, listed, got, qty, discounted_lines in (await db.execute(stmt)).all():
        listed, got = Decimal(listed), Decimal(got)
        total_list += listed
        total_charged += got
        rows.append(
            {
                "name": label,
                "qty": Decimal(qty),
                "list_value": money(listed),
                "charged": money(got),
                "discount": money(listed - got),
                "discount_pct": _round(common.pct(listed - got, listed)),
                "realisation_pct": _round(common.pct(got, listed)),
                "discounted_lines": int(discounted_lines),
            }
        )
    rows.sort(key=lambda r: (-r["discount"], r["name"]))
    label = dimensions.SALES_DIMENSIONS[group_by]
    return ReportResult(
        id="discount-realisation",
        title="Discount & Price Realisation",
        from_date=from_date,
        to_date=to_date,
        filters={"group_by": group_by, "top_n": top_n},
        columns=[
            Column(key="name", label=label),
            Column(key="qty", label="Qty", type="qty"),
            Column(key="list_value", label="At list price", type="money"),
            Column(key="charged", label="Actually charged", type="money"),
            Column(key="discount", label="Discount given", type="money"),
            Column(key="discount_pct", label="Discount %", type="percent"),
            Column(key="realisation_pct", label="Price realised %", type="percent"),
            Column(key="discounted_lines", label="Lines discounted", type="int"),
        ],
        rows=rows[:top_n],
        totals={
            "list_value": money(total_list),
            "charged": money(total_charged),
            "discount": money(total_list - total_charged),
            "discount_pct": _round(common.pct(total_list - total_charged, total_list)),
            "realisation_pct": _round(common.pct(total_charged, total_list)),
            "members": len(rows),
        },
        total_types={"discount_pct": "percent", "realisation_pct": "percent", "members": "int"},
        notes=[
            "At list price = list price × quantity on each submitted sales invoice line; actually charged = the rate on "
            "the line after its discount × quantity, both before tax and in company currency. Discount % = discount ÷ "
            "list value × 100; price realised % = 100 − discount %.",
            "A line with no list price recorded counts as sold at the rate charged, so it adds no discount.",
            "Discounts given on the whole invoice (not on a line) and credit notes are not included, so this can understate "
            "total discounting. Rows are ordered by the amount of discount given.",
            *([f"Showing the top {top_n} of {len(rows)}; the totals cover all of them."] if len(rows) > top_n else []),
        ],
        chart=ChartHint(kind="bar", x="name", y=["discount"]),
    )
