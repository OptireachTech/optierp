"""Home cards for the day-to-day roles: accounts, sales, purchase, stock and production
(docs/ROLE_DASHBOARD_PLAN.md §4). Each returns ``(value, previous value, detail)``; ``detail`` may
carry ``_series``, ``_tone`` and ``_summary``, which the builder lifts into the card's own fields.

Where a report function already answers the question (open sales and purchase orders, the waiting
list of drafts, the P&L) it is called as it is, so the card and the report never disagree.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import and_, case, func, select

from app.models.accounts import BankAccount
from app.models.accounts.payments import BankTransaction, PaymentEntry
from app.models.buying import PurchaseOrder, Supplier
from app.models.manufacturing import JobCard, Operation, WorkOrder
from app.models.quality import QualityInspection
from app.models.selling import Customer, Quotation, SalesOrder
from app.models.stock import Bin, DeliveryNote, Item, MaterialRequest, PurchaseReceipt
from app.services import dashboard_series as monthly
from app.services import pending_approvals
from app.services.dashboard_common import (
    CardResult,
    Ctx,
    inr,
    join,
    months_back,
    plural,
    qty,
    series,
)
from app.services.financial_reports import statements
from app.services.reports import common
from app.services.reports.common import HUNDRED, ZERO, money
from app.services.reports.purchasing import open_purchase_orders
from app.services.reports.sales import open_sales_orders

TOP = 5


def period_word(c: Ctx) -> str:
    return {"today": "today", "month": "this month", "fy": "this year"}.get(c.period_name, "in the period")


def _months(c: Ctx) -> list[tuple[int, int]]:
    return months_back(c.today)


# --- accounts ---------------------------------------------------------------------------------


async def _received(c: Ctx, p: common.Period) -> tuple[Decimal, int]:
    row = (await c.db.execute(
        select(func.coalesce(func.sum(monthly.received_base()), 0), func.count()).where(
            *monthly.collections_filter(c.company_id),
            PaymentEntry.posting_date >= p.from_date, PaymentEntry.posting_date <= p.to_date,
        )
    )).one()
    return money(Decimal(row[0] or 0)), int(row[1])


async def collections(c: Ctx) -> CardResult:
    """Money received from customers in the period, with what went out to suppliers beside it."""
    value, count = await _received(c, c.cur)
    prev = (await _received(c, c.prev))[0] if c.compare else None
    paid_out = money(Decimal(await c.db.scalar(
        select(func.coalesce(func.sum(monthly.paid_base()), 0)).where(
            PaymentEntry.company_id == c.company_id, PaymentEntry.docstatus == 1,
            PaymentEntry.payment_type == "Pay", PaymentEntry.party_type == "Supplier",
            PaymentEntry.posting_date >= c.cur.from_date, PaymentEntry.posting_date <= c.cur.to_date,
        )
    ) or 0))
    not_adjusted = money(Decimal(await c.db.scalar(
        select(func.coalesce(func.sum(PaymentEntry.unallocated_amount), 0)).where(
            *monthly.collections_filter(c.company_id), PaymentEntry.unallocated_amount > 0,
        )
    ) or 0))
    points = await monthly.collections(c.db, c.company_id, c.today)
    return value, prev, {
        "receipts": count,
        "paid_to_suppliers": paid_out,
        "not_adjusted": not_adjusted,
        "basis": "submitted payment entries received from customers, in the company's currency",
        "_series": series("last_12_months", "money", _months(c), points),
        "_summary": join([plural(count, "receipt"), f"paid out {inr(paid_out)}",
                          f"{inr(not_adjusted)} not set against invoices" if not_adjusted else ""], "No receipts yet"),
    }


async def expenses(c: Ctx) -> CardResult:
    async def pnl(p: common.Period) -> dict:
        return await statements.profit_and_loss(c.db, c.company_id, from_date=p.from_date, to_date=p.to_date)

    now = await pnl(c.cur)
    prev = money((await pnl(c.prev))["total_expense"]) if c.compare else None
    heads = sorted((r for r in now["expenses"] if not r.is_group), key=lambda r: r.amount, reverse=True)[:TOP]
    months = await monthly.income_and_expense(c.db, c.company_id, c.today)
    top = [{"account_id": r.account_id, "account": r.account_name, "amount": money(r.amount)} for r in heads]
    return money(now["total_expense"]), prev, {
        "top_heads": top,
        "basis": "expense accounts in the ledger for the period (the P&L's expense side)",
        "_series": series("last_12_months", "money", _months(c), {k: v[1] for k, v in months.items()}),
        "_summary": f"Most on {top[0]['account']} ({inr(top[0]['amount'])})" if top else "No expenses booked",
    }


async def bank_unreconciled(c: Ctx) -> CardResult:
    """Bank statement lines not yet fully matched to entries in the books."""
    open_line = and_(BankTransaction.company_id == c.company_id, BankTransaction.status != "Reconciled")
    row = (await c.db.execute(
        select(
            func.count(),
            func.coalesce(func.sum(case((BankTransaction.deposit > 0, BankTransaction.unallocated_amount), else_=0)), 0),
            func.coalesce(func.sum(case((BankTransaction.withdrawal > 0, BankTransaction.unallocated_amount), else_=0)), 0),
            func.min(BankTransaction.date),
        ).where(open_line)
    )).one()
    count, money_in, money_out, oldest = int(row[0]), money(Decimal(row[1] or 0)), money(Decimal(row[2] or 0)), row[3]
    by_account = [
        {"bank_account": name, "lines": int(n)}
        for name, n in (await c.db.execute(
            select(BankAccount.account_name, func.count())
            .select_from(BankTransaction)
            .join(BankAccount, BankAccount.id == BankTransaction.bank_account_id)
            .where(open_line).group_by(BankAccount.account_name).order_by(func.count().desc()).limit(3)
        )).all()
    ]
    old = oldest is not None and (c.today - oldest).days > 30
    return Decimal(count), None, {
        "unmatched_in": money_in,
        "unmatched_out": money_out,
        "oldest_line_date": oldest,
        "by_account": by_account,
        "_tone": "warning" if count else "good",
        "_summary": join([f"{inr(money_in)} in, {inr(money_out)} out to match" if count else "",
                          f"oldest {oldest:%d %b}" if old else ""], "Every bank line is matched"),
    }


async def drafts(c: Ctx) -> CardResult:
    """Drafts this person may submit (the same waiting list the web shows)."""
    counts = await pending_approvals.count_pending(c.db, c.user)
    by_type = dict(sorted(counts["by_doctype"].items(), key=lambda kv: kv[1], reverse=True))
    total = int(counts["total"])
    return Decimal(total), None, {
        "by_doctype": by_type,
        "_tone": "warning" if total else "good",
        "_summary": join([plural(n, t.lower()) for t, n in list(by_type.items())[:3]]
                         + ([f"{plural(len(by_type) - 3, 'other type')}"] if len(by_type) > 3 else []),
                         "Nothing waiting to be submitted"),
    }


# --- sales ------------------------------------------------------------------------------------


async def quotations(c: Ctx) -> CardResult:
    """Open quotations: submitted, not yet ordered, still valid. Lapsed ones are counted apart."""
    open_q = (Quotation.company_id == c.company_id, Quotation.docstatus == 1, Quotation.status == "Open")
    soon = c.today + timedelta(days=7)
    row = (await c.db.execute(
        select(
            func.count().filter((Quotation.valid_till.is_(None)) | (Quotation.valid_till >= c.today)),
            func.coalesce(func.sum(Quotation.base_grand_total).filter(
                (Quotation.valid_till.is_(None)) | (Quotation.valid_till >= c.today)), 0),
            func.count().filter(Quotation.valid_till >= c.today, Quotation.valid_till <= soon),
            func.count().filter(Quotation.valid_till < c.today),
        ).where(*open_q)
    )).one()
    live, live_value, expiring, lapsed = int(row[0]), money(Decimal(row[1] or 0)), int(row[2]), int(row[3])
    raised = (await c.db.execute(
        select(func.count(), func.coalesce(func.sum(Quotation.base_grand_total), 0),
               func.count().filter(Quotation.status == "Ordered")).where(
            Quotation.company_id == c.company_id, Quotation.docstatus == 1,
            Quotation.posting_date >= c.cur.from_date, Quotation.posting_date <= c.cur.to_date,
        )
    )).one()
    return Decimal(live), None, {
        "open_value": live_value,
        "expiring_within_7_days": expiring,
        "lapsed": lapsed,
        "raised_in_period": {"count": int(raised[0]), "value": money(Decimal(raised[1] or 0)), "ordered": int(raised[2])},
        "_tone": "warning" if expiring else "neutral",
        "_summary": join([f"{inr(live_value)} open" if live else "",
                          f"{expiring} expiring this week" if expiring else "",
                          f"{lapsed} lapsed" if lapsed else ""], "No open quotations"),
    }


async def _booked(c: Ctx, model) -> dict[str, Any]:
    row = (await c.db.execute(
        select(func.count(), func.coalesce(func.sum(model.base_grand_total), 0)).where(
            model.company_id == c.company_id, model.docstatus == 1,
            model.posting_date >= c.cur.from_date, model.posting_date <= c.cur.to_date,
        )
    )).one()
    return {"count": int(row[0]), "value": money(Decimal(row[1] or 0))}


async def sales_orders(c: Ctx) -> CardResult:
    """Orders still to deliver (the Open Sales Orders report, less those fully delivered)."""
    rep = await open_sales_orders(c.db, c.company_id, as_of=c.today)
    waiting = [r for r in rep.rows if Decimal(r["per_delivered"]) < HUNDRED]
    late = [r for r in waiting if r["days_late"] > 0]
    to_deliver = money(sum((Decimal(r["pending_delivery_value"]) for r in waiting), ZERO))
    nxt = sorted(waiting, key=lambda r: (r["delivery_date"] is None, r["delivery_date"] or date.max))[:TOP]
    return Decimal(len(waiting)), None, {
        "to_deliver_value": to_deliver,
        "late_orders": len(late),
        "late_value": money(sum((Decimal(r["pending_delivery_value"]) for r in late), ZERO)),
        "to_bill_value": rep.totals.get("still_to_bill"),
        "booked_in_period": await _booked(c, SalesOrder),
        "next_due": [{k: r[k] for k in ("order_id", "order_no", "customer_name", "delivery_date", "days_late",
                                        "pending_delivery_value")} for r in nxt],
        "_tone": "critical" if late else "neutral",
        "_summary": join([f"{inr(to_deliver)} to deliver" if waiting else "",
                          f"{len(late)} past the promised date" if late else ""], "Nothing waiting to be delivered"),
    }


async def _parties(c: Ctx, model, word: str) -> CardResult:
    """Active parties today; growth against the count at the end of the previous period."""
    created = monthly.created_on(model)
    active = (model.company_id == c.company_id, model.disabled.is_(False))
    value = int(await c.db.scalar(select(func.count()).select_from(model).where(*active)) or 0)
    new = int(await c.db.scalar(select(func.count()).select_from(model).where(
        model.company_id == c.company_id, created >= c.cur.from_date, created <= c.cur.to_date)) or 0)
    prev = None
    if c.compare:
        prev = Decimal(await c.db.scalar(select(func.count()).select_from(model).where(*active, created <= c.prev.to_date)) or 0)
    points = await monthly.new_records(c.db, model, c.company_id, c.today)
    return Decimal(value), prev, {
        "new_in_period": new,
        "previous_basis": "active today and added on or before the previous period's end" if c.compare else None,
        "_series": series("last_12_months", "count", _months(c), points),
        "_summary": f"{plural(new, 'new ' + word)} {period_word(c)}",
    }


async def customers(c: Ctx) -> CardResult:
    return await _parties(c, Customer, "customer")


async def suppliers(c: Ctx) -> CardResult:
    return await _parties(c, Supplier, "supplier")


# --- purchase ---------------------------------------------------------------------------------


async def purchase_orders(c: Ctx) -> CardResult:
    """Orders still to receive (the Open Purchase Orders report, less those fully received)."""
    rep = await open_purchase_orders(c.db, c.company_id, as_of=c.today)
    waiting = [r for r in rep.rows if Decimal(r["per_received"]) < HUNDRED]
    late = [r for r in waiting if r["days_overdue"] > 0]
    to_receive = money(sum((Decimal(r["pending_receipt_value"]) for r in waiting), ZERO))
    nxt = sorted(waiting, key=lambda r: (r["expected_date"] is None, r["expected_date"] or date.max))[:TOP]
    return Decimal(len(waiting)), None, {
        "to_receive_value": to_receive,
        "overdue_orders": len(late),
        "overdue_value": money(sum((Decimal(r["pending_receipt_value"]) for r in late), ZERO)),
        "to_bill_value": rep.totals.get("still_to_bill"),
        "placed_in_period": await _booked(c, PurchaseOrder),
        "next_expected": [{k: r[k] for k in ("order_id", "order_no", "supplier_name", "expected_date", "days_overdue",
                                             "pending_receipt_value")} for r in nxt],
        "_tone": "warning" if late else "neutral",
        "_summary": join([f"{inr(to_receive)} to receive" if waiting else "",
                          f"{len(late)} past the expected date" if late else ""], "Nothing waiting to be received"),
    }


async def material_requests(c: Ctx) -> CardResult:
    """Submitted requests not yet fully ordered."""
    open_mr = (MaterialRequest.company_id == c.company_id, MaterialRequest.docstatus == 1,
               MaterialRequest.status.in_(("Pending", "Partially Ordered")))
    row = (await c.db.execute(
        select(func.count(), func.count().filter(MaterialRequest.schedule_date < c.today)).where(*open_mr)
    )).one()
    by_type = dict((await c.db.execute(
        select(MaterialRequest.material_request_type, func.count()).where(*open_mr).group_by(MaterialRequest.material_request_type)
    )).all())
    drafts_n = int(await c.db.scalar(select(func.count()).select_from(MaterialRequest).where(
        MaterialRequest.company_id == c.company_id, MaterialRequest.docstatus == 0)) or 0)
    total, overdue = int(row[0]), int(row[1])
    return Decimal(total), None, {
        "overdue": overdue,
        "by_type": by_type,
        "drafts": drafts_n,
        "_tone": "warning" if overdue else "neutral",
        "_summary": join([f"{overdue} past the required date" if overdue else "",
                          plural(drafts_n, "draft") if drafts_n else ""],
                         "Nothing waiting to be ordered" if not total else f"{plural(total, 'request')} to order"),
    }


# --- stock ------------------------------------------------------------------------------------


async def stock_value(c: Ctx) -> CardResult:
    """Stock value from the stock ledger, with how many stock items are actually in stock."""
    value = money(await monthly.stock_value_on(c.db, c.company_id, c.today))
    prev = money(await monthly.stock_value_on(c.db, c.company_id, c.prev.to_date)) if c.compare else None
    on_hand = select(Bin.item_id).where(Bin.company_id == c.company_id).group_by(Bin.item_id).having(func.sum(Bin.actual_qty) > 0)
    in_stock = int(await c.db.scalar(select(func.count()).select_from(on_hand.subquery())) or 0)
    stock_items = int(await c.db.scalar(select(func.count()).select_from(Item).where(
        Item.company_id == c.company_id, Item.is_stock_item.is_(True), Item.disabled.is_(False))) or 0)
    negative = int(await c.db.scalar(select(func.count()).select_from(Bin).where(
        Bin.company_id == c.company_id, Bin.actual_qty < 0)) or 0)
    points = await monthly.stock_value_month_end(c.db, c.company_id, c.today)
    return value, prev, {
        "items_in_stock": in_stock,
        "stock_items": stock_items,
        "out_of_stock": max(stock_items - in_stock, 0),
        "availability_pct": money(Decimal(in_stock) / stock_items * 100) if stock_items else None,
        "negative_stock_lines": negative,
        "basis": "stock ledger value as at today; series is the value at each month's end",
        "_series": series("last_12_months", "money", _months(c), points),
        "_tone": "warning" if negative else "neutral",
        "_summary": join([f"{in_stock} of {stock_items} items in stock" if stock_items else "",
                          f"{plural(negative, 'line')} below zero" if negative else ""], "No stock items yet"),
    }


async def _bin_items(c: Ctx, column) -> list:
    return list((await c.db.execute(
        select(Item.id, Item.item_code, Item.item_name, Item.stock_uom,
               func.sum(column).label("q"), func.sum(Bin.actual_qty).label("on_hand"))
        .join(Item, Item.id == Bin.item_id)
        .where(Bin.company_id == c.company_id)
        .group_by(Item.id, Item.item_code, Item.item_name, Item.stock_uom)
        .having(func.sum(column) > 0)
        .order_by(func.sum(column).desc())
    )).all())


async def goods_to_receive(c: Ctx) -> CardResult:
    """What suppliers are still to deliver, item by item (the stock bins' ordered quantity, the
    same figure the Stock Balance report shows). No supplier, order or value: a store keeper
    may not read purchase orders."""
    rows = await _bin_items(c, Bin.ordered_qty)
    drafts_n = None
    if c.can("Purchase Receipt"):
        drafts_n = int(await c.db.scalar(select(func.count()).select_from(PurchaseReceipt).where(
            PurchaseReceipt.company_id == c.company_id, PurchaseReceipt.docstatus == 0)) or 0)
    return Decimal(len(rows)), None, {
        "total_qty": sum((Decimal(r.q) for r in rows), ZERO),
        "items": [{"item_id": r.id, "item_code": r.item_code, "item_name": r.item_name, "uom": r.stock_uom,
                   "qty": Decimal(r.q)} for r in rows[:TOP]],
        "draft_receipts": drafts_n,
        "basis": "quantity on submitted purchase orders not yet received",
        "_summary": join([f"Most: {rows[0].item_name} ({qty(rows[0].q)} {rows[0].stock_uom})" if rows else "",
                          f"{plural(drafts_n, 'draft receipt')} to submit" if drafts_n else ""], "Nothing on order"),
    }


async def goods_to_dispatch(c: Ctx) -> CardResult:
    """What customers are waiting for, item by item (reserved quantity), and where stock is short."""
    rows = await _bin_items(c, Bin.reserved_qty)
    short = {r.id for r in rows if Decimal(r.on_hand or 0) < Decimal(r.q)}
    drafts_n = None
    if c.can("Delivery Note"):
        drafts_n = int(await c.db.scalar(select(func.count()).select_from(DeliveryNote).where(
            DeliveryNote.company_id == c.company_id, DeliveryNote.docstatus == 0)) or 0)
    return Decimal(len(rows)), None, {
        "total_qty": sum((Decimal(r.q) for r in rows), ZERO),
        "short_items": len(short),
        "items": [{"item_id": r.id, "item_code": r.item_code, "item_name": r.item_name, "uom": r.stock_uom,
                   "qty": Decimal(r.q), "on_hand": Decimal(r.on_hand or 0), "short": r.id in short} for r in rows[:TOP]],
        "draft_deliveries": drafts_n,
        "basis": "quantity on submitted sales orders not yet delivered",
        "_tone": "warning" if short else "neutral",
        "_summary": join([f"{plural(len(short), 'item')} short of stock" if short else "",
                          f"{plural(drafts_n, 'draft delivery', 'draft deliveries')} to submit" if drafts_n else ""],
                         "Nothing waiting to go out" if not rows else "Enough stock for every order"),
    }


# --- production -------------------------------------------------------------------------------


async def job_cards(c: Ctx) -> CardResult:
    live = (JobCard.company_id == c.company_id, JobCard.status.in_(("Open", "Work In Progress")))
    row = (await c.db.execute(
        select(func.count(), func.count().filter(JobCard.status == "Work In Progress")).where(*live)
    )).one()
    oldest = (await c.db.execute(
        select(JobCard.id, JobCard.name, JobCard.status, JobCard.for_quantity, JobCard.total_completed_qty,
               Operation.operation_name, WorkOrder.name.label("work_order"))
        .join(Operation, Operation.id == JobCard.operation_id)
        .join(WorkOrder, WorkOrder.id == JobCard.work_order_id)
        .where(*live).order_by(JobCard.creation).limit(TOP)
    )).all()
    total, running = int(row[0]), int(row[1])
    return Decimal(total), None, {
        "in_progress": running,
        "not_started": total - running,
        "oldest": [{"job_card_id": r.id, "job_card": r.name, "status": r.status, "operation": r.operation_name,
                    "work_order": r.work_order, "for_qty": Decimal(r.for_quantity), "completed_qty": Decimal(r.total_completed_qty)}
                   for r in oldest],
        "_summary": join([f"{running} in progress" if running else "", f"{total - running} not started" if total - running else ""],
                         "No open job cards"),
    }


async def quality_pending(c: Ctx) -> CardResult:
    pending = (QualityInspection.company_id == c.company_id, QualityInspection.docstatus == 0)
    total = int(await c.db.scalar(select(func.count()).select_from(QualityInspection).where(*pending)) or 0)
    in_period = dict((await c.db.execute(
        select(QualityInspection.status, func.count()).where(
            QualityInspection.company_id == c.company_id, QualityInspection.docstatus == 1,
            QualityInspection.inspection_date >= c.cur.from_date, QualityInspection.inspection_date <= c.cur.to_date,
        ).group_by(QualityInspection.status)
    )).all())
    oldest = (await c.db.execute(
        select(QualityInspection.id, QualityInspection.name, QualityInspection.reference_type,
               QualityInspection.reference_name, QualityInspection.inspection_date, Item.item_name)
        .join(Item, Item.id == QualityInspection.item_id)
        .where(*pending).order_by(QualityInspection.inspection_date).limit(TOP)
    )).all()
    rejected = int(in_period.get("Rejected", 0))
    return Decimal(total), None, {
        "accepted_in_period": int(in_period.get("Accepted", 0)),
        "rejected_in_period": rejected,
        "pending": [{"inspection_id": r.id, "inspection": r.name, "item_name": r.item_name, "reference_type": r.reference_type,
                     "reference": r.reference_name, "inspection_date": r.inspection_date} for r in oldest],
        "_tone": "warning" if total else "good",
        "_summary": join([f"{rejected} rejected {period_word(c)}" if rejected else ""],
                         "Nothing waiting for inspection" if not total else f"{plural(total, 'inspection')} to finish"),
    }


async def _completed(c: Ctx, p: common.Period) -> tuple[int, Decimal]:
    row = (await c.db.execute(
        select(func.count(), func.coalesce(func.sum(WorkOrder.produced_qty), 0)).where(
            WorkOrder.company_id == c.company_id, WorkOrder.docstatus == 1, WorkOrder.status == "Completed",
            WorkOrder.actual_end_date >= p.from_date, WorkOrder.actual_end_date <= p.to_date,
        )
    )).one()
    return int(row[0]), Decimal(row[1] or 0)


async def production_output(c: Ctx) -> CardResult:
    """Work orders finished in the period."""
    n, made = await _completed(c, c.cur)
    prev = Decimal((await _completed(c, c.prev))[0]) if c.compare else None
    points = await monthly.work_orders_completed(c.db, c.company_id, c.today)
    return Decimal(n), prev, {
        "produced_qty": made,
        "_series": series("last_12_months", "count", _months(c), points),
        "_summary": f"{qty(made)} units made {period_word(c)}" if n else f"None finished {period_word(c)}",
    }
