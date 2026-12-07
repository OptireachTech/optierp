"""Customer reports: B5 Customer Profitability and B6 New vs Repeat vs Lapsed Customers.

Both read submitted, non-opening sales invoices. Profitability uses each item's latest stock valuation rate as the cost
(the same basis as Item Profitability), so margins on older periods are approximate when costs have moved.
"""

import uuid
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ValidationError
from app.models.accounts import SalesInvoice, SalesInvoiceItem
from app.models.selling import Customer
from app.models.stock import StockLedgerEntry
from app.schemas.report_envelope import ChartHint, Column, ReportResult
from app.services.reports import common
from app.services.reports.common import ZERO, money
from app.services.reports.registry import Param, register_report

_SEGMENTS = ("New", "Repeat", "Lapsed")


def _round(value: Decimal | None) -> Decimal | None:
    return None if value is None else money(value)


def _period(from_date: date | None, to_date: date | None) -> tuple[date, date]:
    to_date = to_date or date.today()
    from_date = from_date or common.indian_fy(to_date).from_date
    if from_date > to_date:
        raise ValidationError("from_date must be on or before to_date")
    return from_date, to_date


# --- B5 Customer Profitability ---------------------------------------------------------------


async def _latest_valuation(db: AsyncSession, company_id: uuid.UUID, item_ids: set[uuid.UUID]) -> dict[uuid.UUID, Decimal]:
    """The most recent stock-ledger valuation rate per item (what Item Profitability uses as cost)."""
    if not item_ids:
        return {}
    rows = (
        await db.execute(
            select(StockLedgerEntry.item_id, StockLedgerEntry.valuation_rate)
            .where(StockLedgerEntry.company_id == company_id, StockLedgerEntry.item_id.in_(item_ids))
            .distinct(StockLedgerEntry.item_id)
            .order_by(StockLedgerEntry.item_id, StockLedgerEntry.posting_date.desc(), StockLedgerEntry.creation.desc())
        )
    ).all()
    return {i: Decimal(rate) for i, rate in rows}


@register_report(
    id="customer-profitability",
    title="Customer Profitability",
    description="Gross profit by customer: sales less the cost of the goods sold to them, with the discounts they were "
    "given, so you can see who is worth the most to you.",
    category="Sales & customers",
    permission=("Sales Invoice", "report"),
    params=(
        Param("from_date", "From", "date"),
        Param("to_date", "To", "date"),
        Param("top_n", "Show top", "int", default=50),
    ),
)
async def customer_profitability(
    db: AsyncSession, company_id: uuid.UUID, *, from_date: date | None = None, to_date: date | None = None, top_n: int = 50,
) -> ReportResult:
    from_date, to_date = _period(from_date, to_date)
    if top_n < 1:
        raise ValidationError("top_n must be at least 1")
    invoice, line = SalesInvoice, SalesInvoiceItem
    lines = (
        await db.execute(
            select(invoice.customer_id, Customer.customer_name, line.item_id, line.qty, line.base_net_amount,
                   case((invoice.is_return.is_(False) & (line.base_price_list_rate > 0),
                         (line.base_price_list_rate - line.base_rate) * line.qty), else_=0))
            .select_from(line)
            .join(invoice, invoice.id == line.invoice_id)
            .join(Customer, Customer.id == invoice.customer_id)
            .where(invoice.company_id == company_id, invoice.docstatus == 1, invoice.is_opening.is_(False),
                   invoice.posting_date >= from_date, invoice.posting_date <= to_date)
        )
    ).all()
    cost = await _latest_valuation(db, company_id, {r[2] for r in lines if r[2] is not None})

    groups: dict[uuid.UUID, dict] = defaultdict(
        lambda: {"name": "", "revenue": ZERO, "discount": ZERO, "cogs": ZERO, "uncosted": 0}
    )
    for customer_id, name, item_id, qty, amount, discount in lines:
        g = groups[customer_id]
        g["name"] = name
        g["revenue"] += Decimal(amount)
        g["discount"] += max(Decimal(discount), ZERO)
        if item_id is None or item_id not in cost:
            g["uncosted"] += 1  # free-text and service lines carry no cost
        else:
            g["cogs"] += cost[item_id] * Decimal(qty)
    total_profit = sum((g["revenue"] - g["cogs"] for g in groups.values() if g["revenue"] - g["cogs"] > ZERO), ZERO)
    rows = []
    for g in groups.values():
        profit = g["revenue"] - g["cogs"]
        rows.append(
            {
                "customer": g["name"], "revenue": money(g["revenue"]), "discount_given": money(g["discount"]),
                "cogs": money(g["cogs"]), "gross_profit": money(profit), "margin_pct": _round(common.pct(profit, g["revenue"])),
                "profit_share_pct": _round(common.pct(profit, total_profit)) if profit > ZERO else None,
                "lines_without_cost": g["uncosted"],
            }
        )
    rows.sort(key=lambda r: (-r["gross_profit"], r["customer"]))
    for rank, row in enumerate(rows, start=1):
        row["rank"] = rank
    revenue = sum((g["revenue"] for g in groups.values()), ZERO)
    cogs = sum((g["cogs"] for g in groups.values()), ZERO)
    return ReportResult(
        id="customer-profitability",
        title="Customer Profitability",
        from_date=from_date,
        to_date=to_date,
        filters={"top_n": top_n},
        columns=[
            Column(key="rank", label="#", type="int"),
            Column(key="customer", label="Customer"),
            Column(key="revenue", label="Net sales", type="money"),
            Column(key="discount_given", label="Discounts given", type="money"),
            Column(key="cogs", label="Cost of goods", type="money"),
            Column(key="gross_profit", label="Gross profit", type="money"),
            Column(key="margin_pct", label="Margin", type="percent"),
            Column(key="profit_share_pct", label="Share of profit", type="percent"),
            Column(key="lines_without_cost", label="Lines with no cost", type="int"),
        ],
        rows=rows[:top_n],
        totals={
            "customers": len(rows), "net_sales": money(revenue), "cost_of_goods": money(cogs),
            "gross_profit": money(revenue - cogs), "margin_pct": _round(common.pct(revenue - cogs, revenue)),
            "loss_making_customers": sum(1 for r in rows if r["gross_profit"] < ZERO),
        },
        total_types={"customers": "int", "margin_pct": "percent", "loss_making_customers": "int"},
        notes=[
            "Net sales = the pre-tax value of submitted sales invoices and credit notes in the period. Cost of goods = quantity "
            "× each item's CURRENT valuation rate (not the cost on the day of sale), so older periods are approximate.",
            "Discounts given = list price less the rate charged on each invoice line, already taken off net sales; shown "
            "to explain the margin, not subtracted again. Whole-invoice discounts are not included.",
            "Free-text and service lines have no item cost, so they count as 100% margin; the number of such lines is shown "
            "so you can judge how much the margin is flattered. Selling and admin costs, and the cost of money tied up in "
            "unpaid invoices, are not allocated to customers.",
            *([f"Showing the top {top_n} of {len(rows)}; the totals cover all customers."] if len(rows) > top_n else []),
        ],
        chart=ChartHint(kind="bar", x="customer", y=["gross_profit"]),
    )


# --- B6 New vs Repeat vs Lapsed Customers ----------------------------------------------------


@register_report(
    id="customer-lifecycle",
    title="New vs Repeat vs Lapsed Customers",
    description="Customers who bought for the first time in the period, customers who came back, and customers who have "
    "not bought for a set number of days.",
    category="Sales & customers",
    permission=("Sales Invoice", "report"),
    params=(
        Param("from_date", "From", "date"),
        Param("to_date", "To", "date"),
        Param("lapsed_days", "Lapsed after (days without a purchase)", "int", default=180),
        Param("view", "Show", "str", default="summary", choices=("summary", "customers")),
    ),
)
async def customer_lifecycle(
    db: AsyncSession, company_id: uuid.UUID, *, from_date: date | None = None, to_date: date | None = None,
    lapsed_days: int = 180, view: str = "summary",
) -> ReportResult:
    from_date, to_date = _period(from_date, to_date)
    if not 1 <= lapsed_days <= 3650:
        raise ValidationError("lapsed_days must be between 1 and 3650")
    if view not in ("summary", "customers"):
        raise ValidationError("view must be one of: summary, customers")
    invoice = SalesInvoice
    in_period = (invoice.posting_date >= from_date) & (invoice.posting_date <= to_date)
    found = (
        await db.execute(
            select(
                invoice.customer_id, Customer.customer_name, func.min(invoice.posting_date), func.max(invoice.posting_date),
                func.count(case((in_period, invoice.id))), func.coalesce(func.sum(case((in_period, invoice.base_net_total), else_=0)), 0),
            )
            .join(Customer, Customer.id == invoice.customer_id)
            .where(invoice.company_id == company_id, invoice.docstatus == 1, invoice.is_opening.is_(False),
                   invoice.is_return.is_(False), invoice.posting_date <= to_date)
            .group_by(invoice.customer_id, Customer.customer_name)
        )
    ).all()
    cutoff = to_date - timedelta(days=lapsed_days)
    people = []
    for customer_id, name, first, last, invoices, revenue in found:
        if invoices:
            segment = "New" if first >= from_date else "Repeat"
        elif last < cutoff:
            segment = "Lapsed"
        else:
            continue  # bought before, not in the period, but not long enough ago to call lapsed
        people.append(
            {"customer": name, "segment": segment, "first_purchase": first, "last_purchase": last, "invoices": int(invoices),
             "revenue": money(Decimal(revenue)), "days_since_last": (to_date - last).days}
        )
    counts = {s: sum(1 for p in people if p["segment"] == s) for s in _SEGMENTS}
    revenue_by = {s: sum((p["revenue"] for p in people if p["segment"] == s), ZERO) for s in _SEGMENTS}
    active_revenue = revenue_by["New"] + revenue_by["Repeat"]
    if view == "customers":
        order = {s: i for i, s in enumerate(_SEGMENTS)}
        rows = sorted(people, key=lambda p: (order[p["segment"]], -p["revenue"], p["customer"]))
        columns = [
            Column(key="customer", label="Customer"),
            Column(key="segment", label="Segment"),
            Column(key="first_purchase", label="First purchase", type="date"),
            Column(key="last_purchase", label="Last purchase", type="date"),
            Column(key="invoices", label="Invoices in period", type="int"),
            Column(key="revenue", label="Net sales in period", type="money"),
            Column(key="days_since_last", label="Days since last purchase", type="int"),
        ]
    else:
        rows = [
            {"segment": s, "customers": counts[s], "invoices": sum(p["invoices"] for p in people if p["segment"] == s),
             "revenue": money(revenue_by[s]),
             "revenue_share_pct": _round(common.pct(revenue_by[s], active_revenue)) if s != "Lapsed" else None}
            for s in _SEGMENTS
        ]
        columns = [
            Column(key="segment", label="Segment"),
            Column(key="customers", label="Customers", type="int"),
            Column(key="invoices", label="Invoices in period", type="int"),
            Column(key="revenue", label="Net sales in period", type="money"),
            Column(key="revenue_share_pct", label="Share of period sales", type="percent"),
        ]
    active = counts["New"] + counts["Repeat"]
    return ReportResult(
        id="customer-lifecycle",
        title="New vs Repeat vs Lapsed Customers",
        from_date=from_date,
        to_date=to_date,
        filters={"lapsed_days": lapsed_days, "view": view},
        columns=columns,
        rows=rows,
        totals={
            "active_customers": active, "new_customers": counts["New"], "repeat_customers": counts["Repeat"],
            "lapsed_customers": counts["Lapsed"],
            "repeat_rate_pct": _round(common.pct(Decimal(counts["Repeat"]), Decimal(active))),
            "new_customer_sales": money(revenue_by["New"]),
        },
        total_types={"active_customers": "int", "new_customers": "int", "repeat_customers": "int", "lapsed_customers": "int",
                     "repeat_rate_pct": "percent"},
        notes=[
            "New = the customer's first-ever sales invoice falls in the period. Repeat = bought in the period and had "
            f"bought before it. Lapsed = bought earlier but not in the last {lapsed_days} days up to the 'To' date.",
            "A customer who bought before the period, not in it, and not long enough ago to be lapsed is in no segment. "
            "Repeat rate = repeat customers ÷ customers who bought in the period.",
            "Based on submitted sales invoices (credit notes and opening invoices are ignored); history before OptiERP was "
            "started is invisible, so customers carried over from another system can look new.",
        ],
        chart=ChartHint(kind="bar", x="segment", y=["customers"]) if view == "summary" else None,
    )
