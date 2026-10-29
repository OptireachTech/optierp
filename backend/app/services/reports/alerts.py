"""A3 Exceptions & Alerts: one list of things that need attention, each from a small, plain check.

Every alert is a count (and usually an amount) with a severity and the report to open for the
detail. Nothing here is a judgment call — the rules are listed in the notes, and a check that
finds nothing adds no row, so an empty list means all clear.
"""

import uuid
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ValidationError
from app.models.accounts import (
    BankTransaction, JournalEntry, PaymentEntry, PurchaseInvoice, SalesInvoice,
)
from app.models.buying import PurchaseOrder
from app.models.selling import SalesOrder
from app.models.stock import Bin, Item
from app.schemas.report_envelope import Column, ReportResult
from app.services.reports.cash import cash_bank_position
from app.services.reports.common import ZERO, money
from app.services.reports.inventory import batch_expiry
from app.services.reports.purchasing import open_purchase_orders
from app.services.reports.registry import Param, register_report
from app.services.reports.sales import credit_limit_utilisation, open_sales_orders

_SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2}
_OLD_OVERDUE_DAYS = 60


@dataclass(frozen=True)
class Alert:
    severity: str
    category: str
    message: str
    count: int
    amount: Decimal | None
    report_id: str
    report_title: str


def _plural(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else (many or one + 's')}"


async def _overdue_invoices(db, company_id, as_of, *, model, category, party_word, report_id, report_title):
    due = func.coalesce(model.due_date, model.posting_date)
    count, amount, oldest = (
        await db.execute(
            select(func.count(), func.coalesce(func.sum(model.outstanding_amount), 0), func.min(due)).where(
                model.company_id == company_id,
                model.docstatus == 1,
                model.outstanding_amount > 0,
                due < as_of,
            )
        )
    ).one()
    if not count:
        return []
    age = (as_of - oldest).days
    return [
        Alert(
            "high" if age > _OLD_OVERDUE_DAYS else "medium",
            category,
            f"{_plural(count, party_word + ' invoice')} overdue, the oldest by {age} days",
            count, Decimal(amount), report_id, report_title,
        )
    ]


async def _credit_limits(db, company_id, as_of):
    result = await credit_limit_utilisation(db, company_id)
    over = [r for r in result.rows if r["status"] == "Over limit"]
    near = [r for r in result.rows if r["status"] == "Near limit"]
    out = []
    if over:
        out.append(Alert(
            "high", "Credit", f"{_plural(len(over), 'customer')} over the credit limit",
            len(over), sum((r["exposure"] - r["credit_limit"] for r in over), ZERO),
            "credit-limit-utilisation", "Credit Limit Utilisation",
        ))
    if near:
        out.append(Alert(
            "low", "Credit", f"{_plural(len(near), 'customer')} close to the credit limit (80% or more used)",
            len(near), None, "credit-limit-utilisation", "Credit Limit Utilisation",
        ))
    return out


async def _overdrawn_accounts(db, company_id, as_of):
    result = await cash_bank_position(db, company_id, as_of=as_of)
    short = [r for r in result.rows if r["balance"] < ZERO]
    if not short:
        return []
    return [Alert(
        "high", "Cash", f"{_plural(len(short), 'cash or bank account')} overdrawn",
        len(short), -sum((r["balance"] for r in short), ZERO), "cash-bank-position", "Cash & Bank Position",
    )]


async def _stock_levels(db, company_id, as_of):
    negative = (
        await db.execute(
            select(func.count(), func.coalesce(func.sum(Bin.actual_qty), 0)).where(
                Bin.company_id == company_id, Bin.actual_qty < 0
            )
        )
    ).one()
    out = []
    if negative[0]:
        out.append(Alert(
            "high", "Stock", f"{_plural(negative[0], 'item-warehouse balance')} below zero",
            negative[0], None, "inventory-valuation", "Inventory Valuation",
        ))
    on_hand = func.coalesce(func.sum(Bin.actual_qty), 0)
    low = (
        await db.execute(
            select(Item.id)
            .outerjoin(Bin, Bin.item_id == Item.id)
            .where(
                Item.company_id == company_id,
                Item.disabled.is_(False),
                Item.is_stock_item.is_(True),
                Item.reorder_level > 0,
            )
            .group_by(Item.id, Item.reorder_level)
            .having(on_hand <= Item.reorder_level)
        )
    ).all()
    if low:
        out.append(Alert(
            "medium", "Stock", f"{_plural(len(low), 'item')} at or below the reorder level",
            len(low), None, "inventory-valuation", "Inventory Valuation",
        ))
    return out


async def _batches(db, company_id, as_of, expiry_days):
    result = await batch_expiry(db, company_id, as_of=as_of, days=expiry_days)
    expired, soon = result.totals["expired"], result.totals["batches"] - result.totals["expired"]
    out = []
    if expired:
        out.append(Alert("high", "Stock", f"{_plural(expired, 'batch', 'batches')} already expired",
                         expired, None, "batch-expiry", "Batch Expiry"))
    if soon:
        out.append(Alert("medium", "Stock", f"{_plural(soon, 'batch', 'batches')} expiring within {expiry_days} days",
                         soon, None, "batch-expiry", "Batch Expiry"))
    return out


async def _late_orders(db, company_id, as_of):
    out = []
    so = await open_sales_orders(db, company_id, as_of=as_of, only_late=True)
    if so.totals["late_orders"]:
        out.append(Alert(
            "medium", "Sales", f"{_plural(so.totals['late_orders'], 'sales order')} past the promised delivery date",
            so.totals["late_orders"], so.totals["late_value_to_deliver"], "open-sales-orders", "Open Sales Orders",
        ))
    po = await open_purchase_orders(db, company_id, as_of=as_of, only_overdue=True)
    if po.totals["overdue_orders"]:
        out.append(Alert(
            "medium", "Purchasing",
            f"{_plural(po.totals['overdue_orders'], 'purchase order')} not received by the expected date",
            po.totals["overdue_orders"], po.totals["overdue_value_to_receive"],
            "open-purchase-orders", "Open Purchase Orders",
        ))
    return out


async def _stale(db, company_id, as_of, stale_days):
    cutoff = as_of - timedelta(days=stale_days)
    out = []
    count, net = (
        await db.execute(
            select(func.count(), func.coalesce(func.sum(BankTransaction.deposit - BankTransaction.withdrawal), 0)).where(
                BankTransaction.company_id == company_id,
                BankTransaction.status == "Unreconciled",
                BankTransaction.date <= cutoff,
            )
        )
    ).one()
    if count:
        out.append(Alert(
            "medium", "Cash", f"{_plural(count, 'bank statement line')} unreconciled for over {stale_days} days",
            count, abs(Decimal(net)), "bank-reconciliation", "Bank Reconciliation",
        ))
    drafts = []
    for singular, plural, model in (
        ("sales invoice", "sales invoices", SalesInvoice),
        ("purchase invoice", "purchase invoices", PurchaseInvoice),
        ("sales order", "sales orders", SalesOrder),
        ("purchase order", "purchase orders", PurchaseOrder),
        ("payment entry", "payment entries", PaymentEntry),
        ("journal entry", "journal entries", JournalEntry),
    ):
        n = (
            await db.execute(
                select(func.count()).where(
                    model.company_id == company_id, model.docstatus == 0, model.posting_date <= cutoff
                )
            )
        ).scalar_one()
        if n:
            drafts.append(f"{n} {singular if n == 1 else plural}")
    if drafts:
        out.append(Alert(
            "low", "Housekeeping", f"Drafts left unsubmitted for over {stale_days} days: {', '.join(drafts)}",
            len(drafts), None, "data-quality", "Data Quality",
        ))
    return out


@register_report(
    id="exceptions-alerts",
    title="Exceptions & Alerts",
    description="Everything that needs attention today in one list: overdue money, credit breaches, overdrawn "
    "accounts, negative or low stock, expiring batches, late orders and stale drafts.",
    category="Executive",
    # It reads cash, payables, stock and orders as well as receivables, so it needs the broad finance
    # permission rather than the narrow Sales Invoice one.
    permission=("GL Entry", "report"),
    params=(
        Param("as_of", "As on", "date"),
        Param("stale_days", "Stale after (days)", "int", default=30),
        Param("expiry_days", "Batch expiry window (days)", "int", default=30),
    ),
)
async def exceptions_alerts(
    db: AsyncSession,
    company_id: uuid.UUID,
    *,
    as_of: date | None = None,
    stale_days: int = 30,
    expiry_days: int = 30,
) -> ReportResult:
    as_of = as_of or date.today()
    if stale_days < 1 or expiry_days < 1:
        raise ValidationError("stale_days and expiry_days must be at least 1")

    alerts: list[Alert] = [
        *await _overdue_invoices(
            db, company_id, as_of, model=SalesInvoice, category="Receivables", party_word="customer",
            report_id="accounts-receivable", report_title="Accounts Receivable",
        ),
        *await _overdue_invoices(
            db, company_id, as_of, model=PurchaseInvoice, category="Payables", party_word="supplier",
            report_id="payables-due-schedule", report_title="Payables Due Schedule",
        ),
        *await _credit_limits(db, company_id, as_of),
        *await _overdrawn_accounts(db, company_id, as_of),
        *await _stock_levels(db, company_id, as_of),
        *await _batches(db, company_id, as_of, expiry_days),
        *await _late_orders(db, company_id, as_of),
        *await _stale(db, company_id, as_of, stale_days),
    ]
    alerts.sort(key=lambda a: (_SEVERITY_ORDER[a.severity], -(a.amount or ZERO), a.category))

    rows = [
        {
            "severity": a.severity,
            "category": a.category,
            "alert": a.message,
            "count": a.count,
            "amount": None if a.amount is None else money(a.amount),
            "report": a.report_title,
            "report_id": a.report_id,
        }
        for a in alerts
    ]
    by_severity = {s: sum(1 for a in alerts if a.severity == s) for s in _SEVERITY_ORDER}
    return ReportResult(
        id="exceptions-alerts",
        title="Exceptions & Alerts",
        as_of=as_of,
        filters={"stale_days": stale_days, "expiry_days": expiry_days},
        columns=[
            Column(key="severity", label="Severity"),
            Column(key="category", label="Area"),
            Column(key="alert", label="What needs attention"),
            Column(key="count", label="Count", type="int"),
            Column(key="amount", label="Amount", type="money"),
            Column(key="report", label="Open report"),
        ],
        rows=rows,
        totals={"alerts": len(alerts), **{f"{s}_severity": n for s, n in by_severity.items()}},
        total_types={"alerts": "int", **{f"{s}_severity": "int" for s in by_severity}},
        notes=[
            "A check that finds nothing adds no row, so an empty list means nothing needs attention.",
            f"Overdue = past the due date with a balance still unpaid; HIGH when the oldest is more than "
            f"{_OLD_OVERDUE_DAYS} days late, MEDIUM otherwise. Amounts are the unpaid balances.",
            "HIGH: customers over their credit limit, overdrawn cash or bank accounts, negative stock, expired "
            "batches. MEDIUM: low stock (at or below the item's reorder level), batches expiring soon, late sales "
            "orders, overdue purchase orders, long-unreconciled bank lines. LOW: customers at 80% or more of their "
            "limit, drafts left unsubmitted.",
            f"Stale = more than {stale_days} days since the document date or bank line date.",
            "Balances and stock are as they stand now; the 'as on' date moves the overdue and expiry tests only.",
        ],
    )
