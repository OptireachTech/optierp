"""The sales document chain: quotation -> sales order -> delivery -> invoice -> payment.

B9 Quotation Funnel, B14 Campaign Performance, B10 Order-to-Cash Cycle Time and B11 On-Time Delivery. The links come from the
documents themselves (a sales order's ``quotation_id``, and the order-item links on delivery and invoice lines).
"""

import uuid
from collections import defaultdict
from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.exceptions import ValidationError
from app.models.accounts import PaymentEntry, PaymentEntryReference, SalesInvoice, SalesInvoiceItem
from app.models.selling import Campaign, Customer, Quotation, SalesOrder, SalesOrderItem
from app.models.stock import DeliveryNote, DeliveryNoteItem, Item
from app.schemas.report_envelope import ChartHint, Column, DrillLink, ReportResult
from app.services.reports import common
from app.services.reports.common import ZERO, money
from app.services.reports.registry import Param, register_report

_NO_CAMPAIGN = "(No campaign)"
_DUST = Decimal("0.005")


def _round(value: Decimal | None) -> Decimal | None:
    return None if value is None else money(value)


def _period(from_date: date | None, to_date: date | None) -> tuple[date, date]:
    to_date = to_date or date.today()
    from_date = from_date or common.indian_fy(to_date).from_date
    if from_date > to_date:
        raise ValidationError("from_date must be on or before to_date")
    return from_date, to_date


# --- B9 Quotation Funnel ---------------------------------------------------------------------


@register_report(
    id="quotation-funnel",
    title="Quotation Funnel",
    description="How many quotations became orders, were delivered and were invoiced, with the value won, still open and "
    "lost — overall, or by campaign or customer.",
    category="Sales & customers",
    permission=("Quotation", "report"),
    params=(
        Param("from_date", "From", "date"),
        Param("to_date", "To", "date"),
        Param("as_of", "As on (for expiry)", "date"),
        Param("group_by", "Show", "str", default="stage", choices=("stage", "campaign", "customer")),
    ),
)
async def quotation_funnel(
    db: AsyncSession,
    company_id: uuid.UUID,
    *,
    from_date: date | None = None,
    to_date: date | None = None,
    as_of: date | None = None,
    group_by: str = "stage",
) -> ReportResult:
    from_date, to_date = _period(from_date, to_date)
    as_of = as_of or date.today()
    quotes = (
        await db.execute(
            select(Quotation).where(
                Quotation.company_id == company_id,
                Quotation.docstatus == 1,
                Quotation.posting_date >= from_date,
                Quotation.posting_date <= to_date,
            )
        )
    ).scalars().all()
    orders_by_quote: dict[uuid.UUID, list[SalesOrder]] = defaultdict(list)
    if quotes:
        for so in (
            await db.execute(
                select(SalesOrder).where(
                    SalesOrder.company_id == company_id,
                    SalesOrder.docstatus == 1,
                    SalesOrder.quotation_id.in_([q.id for q in quotes]),
                )
            )
        ).scalars():
            orders_by_quote[so.quotation_id].append(so)

    def stage(q: Quotation) -> dict:
        orders = orders_by_quote.get(q.id, [])
        ordered = q.status == "Ordered" or bool(orders)
        lost = not ordered and (q.status == "Expired" or (q.valid_till is not None and q.valid_till < as_of))
        return {
            "ordered": ordered,
            "delivered": any(Decimal(o.per_delivered) >= 100 for o in orders),
            "invoiced": any(Decimal(o.per_billed) >= 100 for o in orders),
            "lost": lost,
            "open": not ordered and not lost,
            "value": Decimal(q.base_net_total),
        }

    staged = [(q, stage(q)) for q in quotes]
    total_n, total_value = len(staged), sum((s["value"] for _q, s in staged), ZERO)

    if group_by == "stage":
        steps = (
            ("Quotations raised", lambda s: True),
            ("Turned into a sales order", lambda s: s["ordered"]),
            ("Delivered in full", lambda s: s["delivered"]),
            ("Invoiced in full", lambda s: s["invoiced"]),
            ("Still open (not yet decided)", lambda s: s["open"]),
            ("Lost (expired without an order)", lambda s: s["lost"]),
        )
        rows = []
        for label, test in steps:
            hits = [s for _q, s in staged if test(s)]
            value = sum((s["value"] for s in hits), ZERO)
            rows.append(
                {
                    "stage": label, "count": len(hits), "value": money(value),
                    "count_pct": _round(common.pct(Decimal(len(hits)), Decimal(total_n))),
                    "value_pct": _round(common.pct(value, total_value)),
                }
            )
        columns = [
            Column(key="stage", label="Stage"),
            Column(key="count", label="Quotations", type="int"),
            Column(key="value", label="Quoted value", type="money"),
            Column(key="count_pct", label="% of quotations", type="percent"),
            Column(key="value_pct", label="% of value", type="percent"),
        ]
        chart = ChartHint(kind="bar", x="stage", y=["count"])
    else:
        campaigns = {
            c.id: c.campaign_name
            for c in (await db.execute(select(Campaign).where(Campaign.company_id == company_id))).scalars()
        }
        customers = {
            c.id: c.customer_name
            for c in (await db.execute(select(Customer).where(Customer.company_id == company_id))).scalars()
        }
        groups: dict[str, dict] = defaultdict(
            lambda: {"quotes": 0, "quoted": ZERO, "orders": 0, "ordered": ZERO, "open": 0, "lost": 0}
        )
        for q, s in staged:
            key = (campaigns.get(q.campaign_id, _NO_CAMPAIGN) if q.campaign_id else _NO_CAMPAIGN) if group_by == "campaign" \
                else customers.get(q.customer_id, "(unnamed customer)")
            g = groups[key]
            g["quotes"] += 1
            g["quoted"] += s["value"]
            g["orders"] += s["ordered"]
            g["ordered"] += s["value"] if s["ordered"] else ZERO
            g["open"] += s["open"]
            g["lost"] += s["lost"]
        rows = [
            {
                "name": name, "quotations": g["quotes"], "quoted_value": money(g["quoted"]), "orders": g["orders"],
                "ordered_value": money(g["ordered"]),
                "conversion_pct": _round(common.pct(Decimal(g["orders"]), Decimal(g["quotes"]))),
                "value_conversion_pct": _round(common.pct(g["ordered"], g["quoted"])),
                "still_open": g["open"], "lost": g["lost"],
            }
            for name, g in groups.items()
        ]
        rows.sort(key=lambda r: (-r["quoted_value"], r["name"]))
        columns = [
            Column(key="name", label="Campaign" if group_by == "campaign" else "Customer"),
            Column(key="quotations", label="Quotations", type="int"),
            Column(key="quoted_value", label="Quoted value", type="money"),
            Column(key="orders", label="Became orders", type="int"),
            Column(key="ordered_value", label="Value won", type="money"),
            Column(key="conversion_pct", label="Conversion (count)", type="percent"),
            Column(key="value_conversion_pct", label="Conversion (value)", type="percent"),
            Column(key="still_open", label="Still open", type="int"),
            Column(key="lost", label="Lost", type="int"),
        ]
        chart = ChartHint(kind="bar", x="name", y=["quoted_value", "ordered_value"])

    won = sum((s["value"] for _q, s in staged if s["ordered"]), ZERO)
    return ReportResult(
        id="quotation-funnel",
        title="Quotation Funnel",
        from_date=from_date,
        to_date=to_date,
        as_of=as_of,
        filters={"group_by": group_by},
        columns=columns,
        rows=rows,
        totals={
            "quotations": total_n,
            "quoted_value": money(total_value),
            "orders": sum(1 for _q, s in staged if s["ordered"]),
            "value_won": money(won),
            "conversion_pct": _round(common.pct(Decimal(sum(1 for _q, s in staged if s["ordered"])), Decimal(total_n))),
            "value_conversion_pct": _round(common.pct(won, total_value)),
            "still_open": sum(1 for _q, s in staged if s["open"]),
            "lost": sum(1 for _q, s in staged if s["lost"]),
        },
        total_types={"quotations": "int", "orders": "int", "still_open": "int", "lost": "int",
                     "conversion_pct": "percent", "value_conversion_pct": "percent"},
        chart=chart,
        notes=[
            "Covers submitted quotations dated in the period; value is each quotation's pre-tax total in company currency. "
            "A quotation turned into an order if its status is Ordered or a submitted sales order refers to it.",
            "Delivered / invoiced in full = a sales order from the quotation is 100% delivered / billed. These stages follow "
            "the sales order, so a quotation split into several orders counts once.",
            "Lost = not turned into an order and either marked Expired or past its 'valid till' date on the 'as on' date. "
            "A quotation with no valid-till date stays open. OptiERP records no reason for losing a deal.",
        ],
    )


# --- B14 Campaign Performance ----------------------------------------------------------------


@register_report(
    id="campaign-performance",
    title="Campaign Performance",
    description="For each campaign: quotations raised, orders won and the revenue invoiced from those orders.",
    category="Sales & customers",
    permission=("Sales Order", "report"),
    params=(Param("from_date", "From", "date"), Param("to_date", "To", "date")),
)
async def campaign_performance(
    db: AsyncSession, company_id: uuid.UUID, *, from_date: date | None = None, to_date: date | None = None
) -> ReportResult:
    from_date, to_date = _period(from_date, to_date)
    names = {c.id: c.campaign_name for c in (await db.execute(select(Campaign).where(Campaign.company_id == company_id))).scalars()}
    label = lambda cid: names.get(cid, "(unnamed campaign)") if cid else _NO_CAMPAIGN  # noqa: E731
    groups: dict[str, dict] = defaultdict(lambda: {"quotes": 0, "quoted": ZERO, "orders": 0, "ordered": ZERO, "revenue": ZERO})

    for q in (
        await db.execute(
            select(Quotation).where(
                Quotation.company_id == company_id, Quotation.docstatus == 1,
                Quotation.posting_date >= from_date, Quotation.posting_date <= to_date,
            )
        )
    ).scalars():
        g = groups[label(q.campaign_id)]
        g["quotes"] += 1
        g["quoted"] += Decimal(q.base_net_total)
    orders = (
        await db.execute(
            select(SalesOrder).options(selectinload(SalesOrder.items)).where(
                SalesOrder.company_id == company_id, SalesOrder.docstatus == 1,
                SalesOrder.posting_date >= from_date, SalesOrder.posting_date <= to_date,
            )
        )
    ).scalars().all()
    campaign_of_item: dict[uuid.UUID, str] = {}
    for so in orders:
        g = groups[label(so.campaign_id)]
        g["orders"] += 1
        g["ordered"] += Decimal(so.base_net_total)
        for it in so.items:
            campaign_of_item[it.id] = label(so.campaign_id)
    if campaign_of_item:
        for item_id, amount in (
            await db.execute(
                select(SalesInvoiceItem.sales_order_item_id, func.coalesce(func.sum(SalesInvoiceItem.base_net_amount), 0))
                .join(SalesInvoice, SalesInvoice.id == SalesInvoiceItem.invoice_id)
                .where(
                    SalesInvoice.company_id == company_id, SalesInvoice.docstatus == 1, SalesInvoice.is_return.is_(False),
                    SalesInvoiceItem.sales_order_item_id.in_(list(campaign_of_item)),
                )
                .group_by(SalesInvoiceItem.sales_order_item_id)
            )
        ).all():
            groups[campaign_of_item[item_id]]["revenue"] += Decimal(amount)

    rows = [
        {
            "campaign": name, "quotations": g["quotes"], "quoted_value": money(g["quoted"]), "orders": g["orders"],
            "ordered_value": money(g["ordered"]), "revenue_invoiced": money(g["revenue"]),
            "invoiced_pct": _round(common.pct(g["revenue"], g["ordered"])),
        }
        for name, g in groups.items()
    ]
    rows.sort(key=lambda r: (-r["revenue_invoiced"], -r["ordered_value"], r["campaign"]))
    return ReportResult(
        id="campaign-performance",
        title="Campaign Performance",
        from_date=from_date,
        to_date=to_date,
        columns=[
            Column(key="campaign", label="Campaign"),
            Column(key="quotations", label="Quotations", type="int"),
            Column(key="quoted_value", label="Quoted value", type="money"),
            Column(key="orders", label="Sales orders", type="int"),
            Column(key="ordered_value", label="Ordered value", type="money"),
            Column(key="revenue_invoiced", label="Revenue invoiced", type="money"),
            Column(key="invoiced_pct", label="Invoiced as % of ordered", type="percent"),
        ],
        rows=rows,
        totals={
            "campaigns": sum(1 for r in rows if r["campaign"] != _NO_CAMPAIGN),
            "quoted_value": money(sum((g["quoted"] for g in groups.values()), ZERO)),
            "ordered_value": money(sum((g["ordered"] for g in groups.values()), ZERO)),
            "revenue_invoiced": money(sum((g["revenue"] for g in groups.values()), ZERO)),
        },
        total_types={"campaigns": "int"},
        notes=[
            "Quotations and orders are counted by their own date in the period, under the campaign set on each document. "
            "Orders are pre-tax values.",
            "Revenue invoiced = the pre-tax value of sales invoice lines that refer to the campaign's orders, whenever they "
            "were invoiced (so it can include invoices dated after the period). Invoices raised without an order are not "
            "attributed to any campaign.",
            "A campaign is attributed by the field on the document; OptiERP does not record marketing spend, so there is no "
            "return-on-spend figure.",
        ],
        chart=ChartHint(kind="bar", x="campaign", y=["ordered_value", "revenue_invoiced"]),
    )


# --- B10 Order-to-Cash Cycle Time ------------------------------------------------------------


def _days(later: date | None, earlier: date | None) -> int | None:
    return None if later is None or earlier is None else (later - earlier).days


@register_report(
    id="order-to-cash-cycle",
    title="Order-to-Cash Cycle Time",
    description="For each sales order: the days from quotation to order, order to first delivery, delivery to invoice and "
    "invoice to final payment — where the cash cycle slows down.",
    category="Sales & customers",
    permission=("Sales Order", "report"),
    params=(Param("from_date", "Orders from", "date"), Param("to_date", "Orders to", "date")),
)
async def order_to_cash_cycle(
    db: AsyncSession, company_id: uuid.UUID, *, from_date: date | None = None, to_date: date | None = None
) -> ReportResult:
    from_date, to_date = _period(from_date, to_date)
    orders = (
        await db.execute(
            select(SalesOrder).options(selectinload(SalesOrder.items)).where(
                SalesOrder.company_id == company_id, SalesOrder.docstatus == 1,
                SalesOrder.posting_date >= from_date, SalesOrder.posting_date <= to_date,
            ).order_by(SalesOrder.posting_date, SalesOrder.name)
        )
    ).scalars().all()
    item_ids = [it.id for so in orders for it in so.items]
    quote_dates = {
        q_id: d for q_id, d in (
            await db.execute(select(Quotation.id, Quotation.posting_date).where(
                Quotation.id.in_([so.quotation_id for so in orders if so.quotation_id])))
        ).all()
    } if any(so.quotation_id for so in orders) else {}
    first_delivery: dict[uuid.UUID, date] = {}
    invoice_of_item: dict[uuid.UUID, list[uuid.UUID]] = defaultdict(list)
    invoice_info: dict[uuid.UUID, tuple[date, Decimal]] = {}
    paid_on: dict[uuid.UUID, date] = {}
    if item_ids:
        for so_item, d in (
            await db.execute(
                select(DeliveryNoteItem.sales_order_item_id, func.min(DeliveryNote.posting_date))
                .join(DeliveryNote, DeliveryNote.id == DeliveryNoteItem.delivery_note_id)
                .where(DeliveryNote.company_id == company_id, DeliveryNote.docstatus == 1, DeliveryNote.is_return.is_(False),
                       DeliveryNoteItem.sales_order_item_id.in_(item_ids))
                .group_by(DeliveryNoteItem.sales_order_item_id)
            )
        ).all():
            first_delivery[so_item] = d
        for so_item, inv_id, d, outstanding in (
            await db.execute(
                select(SalesInvoiceItem.sales_order_item_id, SalesInvoice.id, SalesInvoice.posting_date, SalesInvoice.outstanding_amount)
                .join(SalesInvoice, SalesInvoice.id == SalesInvoiceItem.invoice_id)
                .where(SalesInvoice.company_id == company_id, SalesInvoice.docstatus == 1, SalesInvoice.is_return.is_(False),
                       SalesInvoiceItem.sales_order_item_id.in_(item_ids))
            )
        ).all():
            invoice_of_item[so_item].append(inv_id)
            invoice_info[inv_id] = (d, Decimal(outstanding))
        if invoice_info:
            for inv_id, d in (
                await db.execute(
                    select(PaymentEntryReference.reference_id, func.max(PaymentEntry.posting_date))
                    .join(PaymentEntry, PaymentEntry.id == PaymentEntryReference.payment_entry_id)
                    .where(PaymentEntry.company_id == company_id, PaymentEntry.docstatus == 1,
                           PaymentEntryReference.reference_doctype == "Sales Invoice",
                           PaymentEntryReference.reference_id.in_(list(invoice_info)))
                    .group_by(PaymentEntryReference.reference_id)
                )
            ).all():
                paid_on[inv_id] = d
    customers = {c.id: c.customer_name for c in (await db.execute(select(Customer).where(Customer.company_id == company_id))).scalars()}

    rows = []
    for so in orders:
        quoted = quote_dates.get(so.quotation_id)
        deliveries = [first_delivery[i.id] for i in so.items if i.id in first_delivery]
        delivered = min(deliveries) if deliveries else None
        invoice_ids = {inv for i in so.items for inv in invoice_of_item.get(i.id, [])}
        invoiced = min((invoice_info[i][0] for i in invoice_ids), default=None)
        settled = bool(invoice_ids) and all(invoice_info[i][1] <= _DUST for i in invoice_ids)
        paid = max((paid_on[i] for i in invoice_ids if i in paid_on), default=None) if settled else None
        stamps = [d for d in (quoted, so.posting_date, delivered, invoiced, paid) if d is not None]
        rows.append(
            {
                "order_id": str(so.id), "order_no": so.name, "customer": customers.get(so.customer_id),
                "quotation_date": quoted, "order_date": so.posting_date, "delivery_date": delivered,
                "invoice_date": invoiced, "paid_date": paid,
                "quote_to_order": _days(so.posting_date, quoted), "order_to_delivery": _days(delivered, so.posting_date),
                "delivery_to_invoice": _days(invoiced, delivered), "invoice_to_payment": _days(paid, invoiced),
                "total_days": _days(max(stamps), min(stamps)) if len(stamps) > 1 else None,
                "stage": "Paid" if paid else "Invoiced" if invoiced else "Delivered" if delivered else "Ordered",
            }
        )

    def average(key: str) -> Decimal | None:
        values = [r[key] for r in rows if r[key] is not None]
        return None if not values else money(Decimal(sum(values)) / len(values))

    return ReportResult(
        id="order-to-cash-cycle",
        title="Order-to-Cash Cycle Time",
        from_date=from_date,
        to_date=to_date,
        columns=[
            Column(key="order_no", label="Sales order"),
            Column(key="customer", label="Customer"),
            Column(key="quotation_date", label="Quoted", type="date"),
            Column(key="order_date", label="Ordered", type="date"),
            Column(key="delivery_date", label="First delivery", type="date"),
            Column(key="invoice_date", label="Invoiced", type="date"),
            Column(key="paid_date", label="Fully paid", type="date"),
            Column(key="quote_to_order", label="Quote → order (days)", type="int"),
            Column(key="order_to_delivery", label="Order → delivery (days)", type="int"),
            Column(key="delivery_to_invoice", label="Delivery → invoice (days)", type="int"),
            Column(key="invoice_to_payment", label="Invoice → payment (days)", type="int"),
            Column(key="total_days", label="Quote to cash (days)", type="int"),
            Column(key="stage", label="Reached"),
        ],
        rows=rows,
        totals={
            "orders": len(rows),
            "avg_quote_to_order": average("quote_to_order"),
            "avg_order_to_delivery": average("order_to_delivery"),
            "avg_delivery_to_invoice": average("delivery_to_invoice"),
            "avg_invoice_to_payment": average("invoice_to_payment"),
            "avg_total_days": average("total_days"),
            "fully_paid": sum(1 for r in rows if r["paid_date"]),
        },
        total_types={"orders": "int", "fully_paid": "int", "avg_quote_to_order": "qty", "avg_order_to_delivery": "qty",
                     "avg_delivery_to_invoice": "qty", "avg_invoice_to_payment": "qty", "avg_total_days": "qty"},
        notes=[
            "Covers submitted sales orders dated in the period. Dates are the quotation's date, the order's date, the first "
            "delivery note, the first sales invoice and the last payment received against the order's invoices.",
            "Fully paid = every invoice linked to the order has nothing outstanding; the payment date is the latest receipt "
            "allocated to them. An order that has not reached a step shows a blank for it.",
            "Averages count only the orders that have both dates of a step, so each average can rest on a different number "
            "of orders. Deliveries and invoices are linked through the order lines; documents made without that link "
            "are not followed.",
        ],
        drill=[DrillLink(label="Sales Order", doctype="Sales Order", id_key="order_id")],
    )


# --- B11 On-Time Delivery Performance --------------------------------------------------------


@register_report(
    id="on-time-delivery",
    title="On-Time Delivery Performance",
    description="Delivery notes against the date promised on the sales order: the share on time, how late the rest were, "
    "by customer or item.",
    category="Sales & customers",
    permission=("Delivery Note", "report"),
    params=(
        Param("from_date", "From", "date"),
        Param("to_date", "To", "date"),
        Param("group_by", "Break down by", "str", default="customer", choices=("customer", "item")),
    ),
)
async def on_time_delivery(
    db: AsyncSession, company_id: uuid.UUID, *, from_date: date | None = None, to_date: date | None = None,
    group_by: str = "customer",
) -> ReportResult:
    from_date, to_date = _period(from_date, to_date)
    if group_by not in ("customer", "item"):
        raise ValidationError("group_by must be one of: customer, item")
    promised = func.coalesce(SalesOrderItem.delivery_date, SalesOrder.delivery_date)
    lines = (
        await db.execute(
            select(DeliveryNote.customer_id, Customer.customer_name, func.coalesce(Item.item_name, "(unnamed item)"),
                   DeliveryNote.posting_date, promised)
            .select_from(DeliveryNoteItem)
            .join(DeliveryNote, DeliveryNote.id == DeliveryNoteItem.delivery_note_id)
            .join(SalesOrderItem, SalesOrderItem.id == DeliveryNoteItem.sales_order_item_id)
            .join(SalesOrder, SalesOrder.id == SalesOrderItem.order_id)
            .join(Customer, Customer.id == DeliveryNote.customer_id)
            .outerjoin(Item, Item.id == DeliveryNoteItem.item_id)
            .where(DeliveryNote.company_id == company_id, DeliveryNote.docstatus == 1, DeliveryNote.is_return.is_(False),
                   DeliveryNote.posting_date >= from_date, DeliveryNote.posting_date <= to_date)
        )
    ).all()
    groups: dict[str, dict] = defaultdict(lambda: {"lines": 0, "on_time": 0, "late": 0, "late_days": 0, "worst": 0, "no_promise": 0})
    for _cid, customer, item, delivered, due in lines:
        g = groups[customer if group_by == "customer" else item]
        if due is None:
            g["no_promise"] += 1
            continue
        g["lines"] += 1
        late = (delivered - due).days
        if late > 0:
            g["late"] += 1
            g["late_days"] += late
            g["worst"] = max(g["worst"], late)
        else:
            g["on_time"] += 1
    rows = [
        {
            "name": name, "lines": g["lines"], "on_time": g["on_time"], "late": g["late"],
            "on_time_pct": _round(common.pct(Decimal(g["on_time"]), Decimal(g["lines"]))),
            "avg_days_late": None if not g["late"] else money(Decimal(g["late_days"]) / g["late"]),
            "worst_days_late": g["worst"], "no_promise": g["no_promise"],
        }
        for name, g in groups.items()
    ]
    rows.sort(key=lambda r: (r["on_time_pct"] is None, r["on_time_pct"] or ZERO, r["name"]))
    all_lines = sum(g["lines"] for g in groups.values())
    all_on_time = sum(g["on_time"] for g in groups.values())
    return ReportResult(
        id="on-time-delivery",
        title="On-Time Delivery Performance",
        from_date=from_date,
        to_date=to_date,
        filters={"group_by": group_by},
        columns=[
            Column(key="name", label="Customer" if group_by == "customer" else "Item"),
            Column(key="lines", label="Delivery lines", type="int"),
            Column(key="on_time", label="On time", type="int"),
            Column(key="late", label="Late", type="int"),
            Column(key="on_time_pct", label="% on time", type="percent"),
            Column(key="avg_days_late", label="Average days late", type="qty"),
            Column(key="worst_days_late", label="Worst (days late)", type="int"),
            Column(key="no_promise", label="No promised date", type="int"),
        ],
        rows=rows,
        totals={
            "delivery_lines": all_lines,
            "on_time": all_on_time,
            "late": all_lines - all_on_time,
            "on_time_pct": _round(common.pct(Decimal(all_on_time), Decimal(all_lines))),
        },
        total_types={"delivery_lines": "int", "on_time": "int", "late": "int", "on_time_pct": "percent"},
        notes=[
            "Each line of a submitted delivery note dated in the period that comes from a sales order line is compared with "
            "that line's delivery date (the order's delivery date when the line has none). On time = delivered on or before it.",
            "Deliveries without a sales order, returns, and lines with no promised date are not tested; lines with no date are "
            "counted in 'No promised date'. Lines are counted, not quantities or values. Worst rows (lowest % on time) first.",
        ],
        chart=ChartHint(kind="bar", x="name", y=["on_time_pct"]),
    )
