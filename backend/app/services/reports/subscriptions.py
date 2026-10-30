"""B15 Subscription / Recurring Revenue: monthly recurring revenue (MRR), new and ended subscriptions and upcoming renewals.

Each subscription's plans are converted to a monthly value (a yearly plan counts one twelfth, a plan billed every three
months one third) so that different billing cycles add up.
"""

import uuid
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.exceptions import ValidationError
from app.models.accounts import Subscription, SubscriptionPlan
from app.models.selling import Customer
from app.schemas.report_envelope import ChartHint, Column, DrillLink, ReportResult
from app.services.reports.common import ZERO, money
from app.services.reports.registry import Param, register_report

_PER_MONTH = {"Day": Decimal(365) / 12, "Week": Decimal(52) / 12, "Month": Decimal(1), "Year": Decimal(1) / 12}


def monthly_value(price: Decimal, qty: Decimal, interval: str, every: int) -> Decimal:
    """What one plan line contributes per month: price × quantity × billings per month."""
    return price * qty * _PER_MONTH[interval] / max(every, 1)


@register_report(
    id="subscription-mrr",
    title="Subscription / Recurring Revenue (MRR)",
    description="Monthly recurring revenue from subscriptions, what was added and lost in the last weeks, and the "
    "subscriptions that will bill soon.",
    category="Sales & customers",
    permission=("Subscription", "report"),
    params=(
        Param("as_of", "As on", "date"),
        Param("window_days", "New / ended in the last (days)", "int", default=30),
    ),
)
async def subscription_mrr(
    db: AsyncSession, company_id: uuid.UUID, *, as_of: date | None = None, window_days: int = 30
) -> ReportResult:
    as_of = as_of or date.today()
    if not 1 <= window_days <= 366:
        raise ValidationError("window_days must be between 1 and 366")
    since = as_of - timedelta(days=window_days)
    plans = {p.id: p for p in (await db.execute(select(SubscriptionPlan).where(SubscriptionPlan.company_id == company_id))).scalars()}
    customers = {c.id: c.customer_name for c in (await db.execute(select(Customer).where(Customer.company_id == company_id))).scalars()}
    subs = (
        await db.execute(
            select(Subscription).options(selectinload(Subscription.plans)).where(
                Subscription.company_id == company_id, Subscription.start_date <= as_of
            ).order_by(Subscription.name)
        )
    ).scalars().all()

    rows, mrr, new_mrr, ended_mrr, upcoming = [], ZERO, ZERO, ZERO, ZERO
    live = 0
    for s in subs:
        value = sum(
            (monthly_value(Decimal(plans[d.plan_id].price), Decimal(d.qty), plans[d.plan_id].billing_interval, plans[d.plan_id].interval_count)
             for d in s.plans if d.plan_id in plans), ZERO,
        )
        ended = s.status in ("Cancelled", "Completed") or (s.end_date is not None and s.end_date < as_of)
        ended_on = s.end_date if s.end_date is not None else None
        if not ended:
            live += 1
            mrr += value
            due_soon = s.next_invoice_date is not None and as_of <= s.next_invoice_date <= as_of + timedelta(days=30)
            if due_soon:
                upcoming += value
        else:
            due_soon = False
            if ended_on is not None and since < ended_on <= as_of:
                ended_mrr += value
        if s.start_date > since:
            new_mrr += value
        rows.append(
            {
                "subscription_id": str(s.id), "subscription": s.name, "customer": customers.get(s.customer_id),
                "plans": ", ".join(plans[d.plan_id].plan_name for d in s.plans if d.plan_id in plans),
                "monthly_value": money(value), "annual_value": money(value * 12), "start_date": s.start_date,
                "next_invoice_date": None if ended else s.next_invoice_date, "end_date": s.end_date,
                "status": "Ended" if ended else s.status, "counts_in_mrr": not ended,
            }
        )
    rows.sort(key=lambda r: (not r["counts_in_mrr"], -r["monthly_value"], r["subscription"]))
    return ReportResult(
        id="subscription-mrr",
        title="Subscription / Recurring Revenue (MRR)",
        as_of=as_of,
        filters={"window_days": window_days},
        columns=[
            Column(key="subscription", label="Subscription"),
            Column(key="customer", label="Customer"),
            Column(key="plans", label="Plans"),
            Column(key="monthly_value", label="Monthly value", type="money"),
            Column(key="annual_value", label="Annual value", type="money"),
            Column(key="start_date", label="Started", type="date"),
            Column(key="next_invoice_date", label="Next invoice", type="date"),
            Column(key="end_date", label="Ends", type="date"),
            Column(key="status", label="Status"),
        ],
        rows=rows,
        totals={
            "mrr": money(mrr), "arr": money(mrr * 12), "active_subscriptions": live,
            "new_mrr": money(new_mrr), "ended_mrr": money(ended_mrr), "net_new_mrr": money(new_mrr - ended_mrr),
            "billing_in_next_30_days": money(upcoming),
            "average_per_subscription": money(mrr / live) if live else None,
        },
        total_types={"active_subscriptions": "int"},
        notes=[
            "MRR = for every live subscription, each plan's price × quantity per month: a yearly plan counts one twelfth, a plan "
            "billed every three months one third. Prices are taken as they are on the plan, in company currency; foreign-currency "
            "plans are not converted. ARR = MRR × 12.",
            f"New = subscriptions started in the last {window_days} days; ended = subscriptions whose end date falls in that window "
            "(a cancelled subscription with no end date is not counted as ended in the window). A subscription is live from its start "
            "date until it is cancelled, completed or past its end date.",
            "Plan upgrades and downgrades are not recorded as events, so expansion and contraction revenue cannot be shown, and "
            "'billing in the next 30 days' is the monthly value of subscriptions whose next invoice date falls then, not the invoice amount.",
        ],
        drill=[DrillLink(label="Subscription", doctype="Subscription", id_key="subscription_id")],
        chart=ChartHint(kind="bar", x="subscription", y=["monthly_value"]),
    )

