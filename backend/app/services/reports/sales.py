"""Sales & customer reports: trend, concentration, credit exposure, order backlog.

"Sales" here means submitted, non-opening Sales Invoices at their pre-tax company-currency
value (``base_net_total``). Credit notes carry negative amounts, so they net off automatically.
"""

import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ValidationError
from app.models.accounts import SalesInvoice
from app.models.selling import Customer, SalesOrder
from app.schemas.report_envelope import ChartHint, Column, DrillLink, ReportResult
from app.services.reports import common
from app.services.reports.common import HUNDRED, ZERO, money
from app.services.reports.registry import Param, register_report


def _sales_filters(company_id: uuid.UUID):
    return (
        SalesInvoice.company_id == company_id,
        SalesInvoice.docstatus == 1,
        SalesInvoice.is_opening.is_(False),
    )


def _months_back(d: date, months: int) -> date:
    """First day of the month ``months`` before the month of ``d``."""
    index = d.year * 12 + (d.month - 1) - months
    return date(index // 12, index % 12 + 1, 1)


# --- B2 Sales Trend ---------------------------------------------------------------------


@register_report(
    id="sales-trend",
    title="Sales Trend",
    description="Net sales month by month, with growth against the previous month and the same "
    "month last year, and a moving average to show direction.",
    category="Sales & customers",
    permission=("Sales Invoice", "report"),
    params=(
        Param("from_date", "From", "date"),
        Param("to_date", "To", "date"),
        Param("window", "Moving average (months)", "int", default=3),
    ),
)
async def sales_trend(
    db: AsyncSession,
    company_id: uuid.UUID,
    *,
    from_date: date | None = None,
    to_date: date | None = None,
    window: int = 3,
) -> ReportResult:
    to_date = to_date or date.today()
    from_date = from_date or _months_back(to_date, 11)  # last 12 months
    if from_date > to_date:
        raise ValidationError("from_date must be on or before to_date")
    if not 1 <= window <= 12:
        raise ValidationError("window must be between 1 and 12 months")

    shown_from = from_date.replace(day=1)
    # Pull a year of history before the window so year-on-year and the moving average
    # have something to compare with on the first displayed month.
    history_from = date(shown_from.year - 1, shown_from.month, 1)
    year = func.extract("year", SalesInvoice.posting_date)
    month = func.extract("month", SalesInvoice.posting_date)
    rows = (
        await db.execute(
            select(
                year, month,
                func.coalesce(func.sum(SalesInvoice.base_net_total), 0),
                func.count().filter(SalesInvoice.is_return.is_(False)),
            )
            .where(
                *_sales_filters(company_id),
                SalesInvoice.posting_date >= history_from,
                SalesInvoice.posting_date <= to_date,
            )
            .group_by(year, month)
        )
    ).all()
    by_month = {date(int(y), int(m), 1): (Decimal(net), int(n)) for y, m, net, n in rows}

    months = common.month_starts(common.Period(history_from, to_date))
    net = [by_month.get(m, (ZERO, 0))[0] for m in months]
    average = common.moving_average(net, window)
    position = {m: i for i, m in enumerate(months)}

    out = []
    for m in months:
        if m < shown_from:
            continue
        i = position[m]
        last_year = net[position[date(m.year - 1, m.month, 1)]]
        out.append(
            {
                "month": m,
                "net_sales": money(net[i]),
                "invoices": by_month.get(m, (ZERO, 0))[1],
                "mom_change_pct": _round(common.pct_change(net[i], net[i - 1])) if i else None,
                "yoy_change_pct": _round(common.pct_change(net[i], last_year)),
                "moving_average": None if average[i] is None else money(average[i]),
            }
        )
    total = sum((r["net_sales"] for r in out), ZERO)
    return ReportResult(
        id="sales-trend",
        title="Sales Trend",
        from_date=shown_from,
        to_date=to_date,
        filters={"window": window},
        columns=[
            Column(key="month", label="Month", type="date"),
            Column(key="net_sales", label="Net sales", type="money"),
            Column(key="invoices", label="Invoices", type="int"),
            Column(key="mom_change_pct", label="vs prev month", type="percent"),
            Column(key="yoy_change_pct", label="vs same month last year", type="percent"),
            Column(key="moving_average", label=f"{window}-month average", type="money"),
        ],
        rows=out,
        totals={
            "total_net_sales": money(total),
            "average_per_month": money(total / len(out)) if out else money(ZERO),
        },
        notes=[
            "Net sales = pre-tax value of submitted sales invoices, less credit notes, in company currency.",
            "Change % = (this month − comparison month) ÷ |comparison month| × 100; blank when the "
            "comparison month had no sales.",
            f"{window}-month average = mean of the latest {window} months including this one; "
            "blank until that many months exist.",
            "Invoices counts sales invoices only (credit notes are not counted).",
        ],
        chart=ChartHint(kind="line", x="month", y=["net_sales", "moving_average"]),
    )


def _round(value: Decimal | None) -> Decimal | None:
    return None if value is None else money(value)


# --- B3 Top Customers & Pareto ----------------------------------------------------------


@register_report(
    id="top-customers",
    title="Top Customers (Pareto / ABC)",
    description="Customers ranked by net sales with running share, so you can see which few "
    "customers bring most of the revenue.",
    category="Sales & customers",
    permission=("Sales Invoice", "report"),
    params=(
        Param("from_date", "From", "date"),
        Param("to_date", "To", "date"),
        Param("top_n", "Show top", "int", default=20),
    ),
)
async def top_customers(
    db: AsyncSession,
    company_id: uuid.UUID,
    *,
    from_date: date | None = None,
    to_date: date | None = None,
    top_n: int = 20,
) -> ReportResult:
    to_date = to_date or date.today()
    from_date = from_date or common.indian_fy(to_date).from_date
    if from_date > to_date:
        raise ValidationError("from_date must be on or before to_date")
    if top_n < 1:
        raise ValidationError("top_n must be at least 1")

    net = func.coalesce(func.sum(SalesInvoice.base_net_total), 0)
    rows = (
        await db.execute(
            select(Customer.id, Customer.customer_name, net)
            .join(Customer, Customer.id == SalesInvoice.customer_id)
            .where(
                *_sales_filters(company_id),
                SalesInvoice.posting_date >= from_date,
                SalesInvoice.posting_date <= to_date,
            )
            .group_by(Customer.id, Customer.customer_name)
            .having(net > 0)
            .order_by(net.desc(), Customer.customer_name)
        )
    ).all()
    total = sum((Decimal(r[2]) for r in rows), ZERO)

    ranked, cumulative = [], ZERO
    for rank, (customer_id, name, amount) in enumerate(rows, start=1):
        amount = Decimal(amount)
        before = cumulative
        cumulative += amount
        # A customer is class A if the customers ranked above it have not yet reached 80% of
        # sales — so the customer that crosses the 80% line is still class A.
        before_pct = common.pct(before, total) or ZERO
        ranked.append(
            {
                "rank": rank,
                "customer_id": str(customer_id),
                "customer_name": name,
                "net_sales": money(amount),
                "share_pct": money(common.pct(amount, total) or ZERO),
                "cumulative_pct": money(common.pct(cumulative, total) or ZERO),
                "abc_class": "A" if before_pct < 80 else "B" if before_pct < 95 else "C",
            }
        )

    def top_share(n: int) -> Decimal | None:
        if total == ZERO:
            return None
        return money(common.pct(sum((Decimal(r[2]) for r in rows[:n]), ZERO), total) or ZERO)

    return ReportResult(
        id="top-customers",
        title="Top Customers (Pareto / ABC)",
        from_date=from_date,
        to_date=to_date,
        filters={"top_n": top_n},
        columns=[
            Column(key="rank", label="#", type="int"),
            Column(key="customer_name", label="Customer"),
            Column(key="net_sales", label="Net sales", type="money"),
            Column(key="share_pct", label="Share", type="percent"),
            Column(key="cumulative_pct", label="Cumulative", type="percent"),
            Column(key="abc_class", label="Class"),
        ],
        rows=ranked[:top_n],
        totals={
            "total_net_sales": money(total),
            "customers": len(rows),
            "top_1_share": top_share(1),
            "top_5_share": top_share(5),
            "top_10_share": top_share(10),
            "hhi": _round(common.hhi(Decimal(r[2]) for r in rows)),
        },
        total_types={
            "top_1_share": "percent", "top_5_share": "percent", "top_10_share": "percent", "hhi": "qty",
        },
        notes=[
            "Net sales = pre-tax value of submitted sales invoices, less credit notes. Customers whose "
            "returns exceed their sales are left out.",
            "Class A = customers that together bring the first 80% of sales, B = the next 15%, C = the rest. "
            "The customer that crosses a line belongs to the higher class.",
            common.HHI.text,
        ],
        drill=[DrillLink(label="Customer", doctype="Customer", id_key="customer_id")],
        chart=ChartHint(kind="bar", x="customer_name", y=["net_sales"]),
    )


# --- B7 Credit Limit Utilisation --------------------------------------------------------

_NEAR_LIMIT_PCT = Decimal("80")


@register_report(
    id="credit-limit-utilisation",
    title="Credit Limit Utilisation",
    description="For every customer with a credit limit: what they owe, what is on order but not "
    "yet billed, and how much of the limit that uses.",
    category="Sales & customers",
    permission=("Sales Invoice", "report"),
    params=(
        Param(
            "min_utilisation_pct", "Only at or above (%)", "decimal", default=Decimal("0"),
        ),
    ),
)
async def credit_limit_utilisation(
    db: AsyncSession, company_id: uuid.UUID, *, min_utilisation_pct: Decimal = ZERO
) -> ReportResult:
    customers = (
        await db.execute(
            select(Customer.id, Customer.customer_name, Customer.credit_limit).where(
                Customer.company_id == company_id,
                Customer.disabled.is_(False),
                Customer.credit_limit.is_not(None),
                Customer.credit_limit > 0,
            )
        )
    ).all()
    without_limit = (
        await db.execute(
            select(func.count()).where(
                Customer.company_id == company_id,
                Customer.disabled.is_(False),
                (Customer.credit_limit.is_(None)) | (Customer.credit_limit <= 0),
            )
        )
    ).scalar_one()

    outstanding = dict(
        (
            await db.execute(
                select(SalesInvoice.customer_id, func.sum(SalesInvoice.outstanding_amount))
                .where(SalesInvoice.company_id == company_id, SalesInvoice.docstatus == 1)
                .group_by(SalesInvoice.customer_id)
            )
        ).all()
    )
    unbilled = dict(
        (
            await db.execute(
                select(
                    SalesOrder.customer_id,
                    func.sum(SalesOrder.base_grand_total * (HUNDRED - SalesOrder.per_billed) / HUNDRED),
                )
                .where(
                    SalesOrder.company_id == company_id,
                    SalesOrder.docstatus == 1,
                    SalesOrder.status.notin_(("Closed", "Completed")),
                )
                .group_by(SalesOrder.customer_id)
            )
        ).all()
    )

    out, total_exposure = [], ZERO
    for customer_id, name, limit in customers:
        limit = Decimal(str(limit))
        owed = Decimal(outstanding.get(customer_id) or 0)
        on_order = Decimal(unbilled.get(customer_id) or 0)
        exposure = owed + on_order
        utilisation = common.pct(exposure, limit) or ZERO
        if utilisation < min_utilisation_pct:
            continue
        total_exposure += exposure
        out.append(
            {
                "customer_id": str(customer_id),
                "customer_name": name,
                "credit_limit": money(limit),
                "outstanding": money(owed),
                "unbilled_orders": money(on_order),
                "exposure": money(exposure),
                "available": money(limit - exposure),
                "utilisation_pct": money(utilisation),
                "status": "Over limit" if exposure > limit
                else "Near limit" if utilisation >= _NEAR_LIMIT_PCT else "OK",
            }
        )
    out.sort(key=lambda r: (-r["utilisation_pct"], r["customer_name"]))
    return ReportResult(
        id="credit-limit-utilisation",
        title="Credit Limit Utilisation",
        filters={"min_utilisation_pct": min_utilisation_pct},
        columns=[
            Column(key="customer_name", label="Customer"),
            Column(key="credit_limit", label="Credit limit", type="money"),
            Column(key="outstanding", label="Outstanding", type="money"),
            Column(key="unbilled_orders", label="Unbilled orders", type="money"),
            Column(key="exposure", label="Exposure", type="money"),
            Column(key="available", label="Available", type="money"),
            Column(key="utilisation_pct", label="Used", type="percent"),
            Column(key="status", label="Status"),
        ],
        rows=out,
        totals={
            "customers_with_limit": len(customers),
            "over_limit": sum(1 for r in out if r["status"] == "Over limit"),
            "near_limit": sum(1 for r in out if r["status"] == "Near limit"),
            "total_exposure": money(total_exposure),
        },
        notes=[
            "Exposure = unpaid invoices (net of credit notes) + submitted orders not yet billed, "
            "the same test used for the warning when a sales order is submitted.",
            "Unbilled order value = order total × (100 − % billed) ÷ 100; closed and completed orders are ignored.",
            "Payments received but not yet matched to an invoice are not deducted until they are allocated.",
            f"Near limit = {_NEAR_LIMIT_PCT}% or more of the limit used. Available can be negative.",
            f"{without_limit} active customer(s) have no credit limit set and are not listed.",
        ],
        drill=[DrillLink(label="Customer", doctype="Customer", id_key="customer_id")],
    )


# --- B8 Open Sales Orders / Order Backlog -----------------------------------------------


@register_report(
    id="open-sales-orders",
    title="Open Sales Orders (Backlog)",
    description="Submitted sales orders still to deliver or bill, by promised date, with the "
    "value still to be billed and which are late.",
    category="Sales & customers",
    permission=("Sales Order", "report"),
    params=(
        Param("as_of", "As on", "date"),
        Param("only_late", "Only late orders", "bool", default=False),
    ),
)
async def open_sales_orders(
    db: AsyncSession, company_id: uuid.UUID, *, as_of: date | None = None, only_late: bool = False
) -> ReportResult:
    as_of = as_of or date.today()
    orders = (
        await db.execute(
            select(SalesOrder, Customer.customer_name)
            .join(Customer, Customer.id == SalesOrder.customer_id)
            .where(
                SalesOrder.company_id == company_id,
                SalesOrder.docstatus == 1,
                SalesOrder.status.notin_(("Closed", "Completed")),
            )
            .order_by(SalesOrder.delivery_date.asc().nulls_last(), SalesOrder.name)
        )
    ).all()

    out, to_bill, late_value = [], ZERO, ZERO
    for so, customer_name in orders:
        pending_delivery = so.base_grand_total * (HUNDRED - so.per_delivered) / HUNDRED
        pending_billing = so.base_grand_total * (HUNDRED - so.per_billed) / HUNDRED
        days_late = (
            (as_of - so.delivery_date).days
            if so.delivery_date and so.delivery_date < as_of and so.per_delivered < HUNDRED
            else 0
        )
        if only_late and days_late <= 0:
            continue
        to_bill += pending_billing
        if days_late > 0:
            late_value += pending_delivery
        out.append(
            {
                "order_id": str(so.id),
                "order_no": so.name,
                "customer_name": customer_name,
                "order_date": so.posting_date,
                "delivery_date": so.delivery_date,
                "order_value": money(so.base_grand_total),
                "per_delivered": money(so.per_delivered),
                "per_billed": money(so.per_billed),
                "pending_delivery_value": money(pending_delivery),
                "pending_billing_value": money(pending_billing),
                "days_late": days_late,
                "status": so.status,
            }
        )
    return ReportResult(
        id="open-sales-orders",
        title="Open Sales Orders (Backlog)",
        as_of=as_of,
        filters={"only_late": only_late},
        columns=[
            Column(key="order_no", label="Order"),
            Column(key="customer_name", label="Customer"),
            Column(key="order_date", label="Order date", type="date"),
            Column(key="delivery_date", label="Delivery due", type="date"),
            Column(key="order_value", label="Order value", type="money"),
            Column(key="per_delivered", label="Delivered", type="percent"),
            Column(key="per_billed", label="Billed", type="percent"),
            Column(key="pending_billing_value", label="Still to bill", type="money"),
            Column(key="days_late", label="Days late", type="int"),
            Column(key="status", label="Status"),
        ],
        rows=out,
        totals={
            "open_orders": len(out),
            "still_to_bill": money(to_bill),
            "late_orders": sum(1 for r in out if r["days_late"] > 0),
            "late_value_to_deliver": money(late_value),
        },
        notes=[
            "Open = submitted and not closed or completed. Still to bill = order value × (100 − % billed) ÷ 100.",
            "Late = delivery due date has passed and the order is not fully delivered; days late counts "
            "from the due date to the 'as on' date.",
            "Orders with no delivery date are listed last and are never counted as late.",
        ],
        drill=[DrillLink(label="Sales Order", doctype="Sales Order", id_key="order_id")],
    )
