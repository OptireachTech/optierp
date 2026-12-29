"""Twelve-month series for the Home chart cards: one GROUP BY each.

Each function returns ``{(year, month): value}``; ``dashboard_common.series`` turns that into the
response shape and fills empty months with zero. The definitions match the cards' own figures:
sales and purchases use the same filters as the cards, profit and expenses are the ledger's income
and expense accounts (what ``statements.profit_and_loss`` sums), stock value is the stock ledger.
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import Date, case, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.accounts import Account, GLEntry, PurchaseInvoice, SalesInvoice
from app.models.accounts.payments import PaymentEntry
from app.models.manufacturing import WorkOrder
from app.models.stock import StockLedgerEntry
from app.services.dashboard_common import months_ahead, months_back
from app.services.reports.sales import _sales_filters

Monthly = dict[tuple[int, int], Decimal]
LOCAL_TZ = "Asia/Kolkata"  # a record created at 00:30 IST on 1 April belongs to April


def window_start(today: date) -> date:
    y, m = months_back(today)[0]
    return date(y, m, 1)


def _by_month(rows) -> Monthly:
    return {(int(r.y), int(r.m)): Decimal(r.v or 0) for r in rows}


async def _sum_by_month(db: AsyncSession, date_col, amount, where: tuple, today: date) -> Monthly:
    """Sum ``amount`` (or count rows, when ``amount`` is None) per month over the last twelve."""
    y, m = func.extract("year", date_col), func.extract("month", date_col)
    total = func.count() if amount is None else func.coalesce(func.sum(amount), 0)
    rows = (await db.execute(
        select(y.label("y"), m.label("m"), total.label("v"))
        .where(*where, date_col >= window_start(today), date_col <= today)
        .group_by(y, m)
    )).all()
    return _by_month(rows)


async def sales(db: AsyncSession, company_id: uuid.UUID, today: date) -> Monthly:
    return await _sum_by_month(db, SalesInvoice.posting_date, SalesInvoice.base_net_total, _sales_filters(company_id), today)


async def purchases(db: AsyncSession, company_id: uuid.UUID, today: date) -> Monthly:
    f = (PurchaseInvoice.company_id == company_id, PurchaseInvoice.docstatus == 1, PurchaseInvoice.is_opening.is_(False))
    return await _sum_by_month(db, PurchaseInvoice.posting_date, PurchaseInvoice.base_net_total, f, today)


async def income_and_expense(db: AsyncSession, company_id: uuid.UUID, today: date) -> dict[tuple[int, int], tuple[Decimal, Decimal]]:
    """{month: (income, expense)} from the ledger's Income and Expense accounts."""
    y, m = func.extract("year", GLEntry.posting_date), func.extract("month", GLEntry.posting_date)
    income = func.coalesce(func.sum(case((Account.root_type == "Income", GLEntry.credit - GLEntry.debit), else_=0)), 0)
    expense = func.coalesce(func.sum(case((Account.root_type == "Expense", GLEntry.debit - GLEntry.credit), else_=0)), 0)
    rows = (await db.execute(
        select(y.label("y"), m.label("m"), income.label("i"), expense.label("e"))
        .join(Account, Account.id == GLEntry.account_id)
        .where(
            GLEntry.company_id == company_id,
            Account.root_type.in_(("Income", "Expense")),
            GLEntry.posting_date >= window_start(today),
            GLEntry.posting_date <= today,
        )
        .group_by(y, m)
    )).all()
    return {(int(r.y), int(r.m)): (Decimal(r.i or 0), Decimal(r.e or 0)) for r in rows}


def received_base():
    """What a receipt brought in, in the company's currency (as the payment-mode report counts it)."""
    return PaymentEntry.received_amount * PaymentEntry.target_exchange_rate


def paid_base():
    return PaymentEntry.paid_amount * PaymentEntry.source_exchange_rate


def collections_filter(company_id: uuid.UUID) -> tuple:
    return (
        PaymentEntry.company_id == company_id,
        PaymentEntry.docstatus == 1,
        PaymentEntry.payment_type == "Receive",
        PaymentEntry.party_type == "Customer",
    )


async def collections(db: AsyncSession, company_id: uuid.UUID, today: date) -> Monthly:
    return await _sum_by_month(db, PaymentEntry.posting_date, received_base(), collections_filter(company_id), today)


def created_on(model):
    """The local (India) date a master record was created."""
    return cast(func.timezone(LOCAL_TZ, model.creation), Date)


async def new_records(db: AsyncSession, model, company_id: uuid.UUID, today: date) -> Monthly:
    """How many ``model`` rows (customers, suppliers) were added each month."""
    return await _sum_by_month(db, created_on(model), None, (model.company_id == company_id,), today)


async def stock_value_month_end(db: AsyncSession, company_id: uuid.UUID, today: date) -> Monthly:
    """Stock value at the end of each month (today for this month), from the stock ledger."""
    start = window_start(today)
    opening = Decimal(await db.scalar(
        select(func.coalesce(func.sum(StockLedgerEntry.stock_value_difference), 0)).where(
            StockLedgerEntry.company_id == company_id, StockLedgerEntry.posting_date < start
        )
    ) or 0)
    moves = await _sum_by_month(
        db, StockLedgerEntry.posting_date, StockLedgerEntry.stock_value_difference,
        (StockLedgerEntry.company_id == company_id,), today,
    )
    out: Monthly = {}
    running = opening
    for ym in months_back(today):
        running += moves.get(ym, Decimal(0))
        out[ym] = running
    return out


async def stock_value_on(db: AsyncSession, company_id: uuid.UUID, on: date) -> Decimal:
    return Decimal(await db.scalar(
        select(func.coalesce(func.sum(StockLedgerEntry.stock_value_difference), 0)).where(
            StockLedgerEntry.company_id == company_id, StockLedgerEntry.posting_date <= on
        )
    ) or 0)


async def work_orders_completed(db: AsyncSession, company_id: uuid.UUID, today: date) -> Monthly:
    f = (WorkOrder.company_id == company_id, WorkOrder.docstatus == 1, WorkOrder.status == "Completed")
    return await _sum_by_month(db, WorkOrder.actual_end_date, None, f, today)


async def due_ahead(db: AsyncSession, stmt_where: tuple, due_col, today: date) -> Monthly:
    """Open obligations falling due in each of the next twelve months (this month included)."""
    months = months_ahead(today)
    first = date(months[0][0], months[0][1], 1)
    last_y, last_m = months[-1]
    end = (date(last_y + (last_m == 12), last_m % 12 + 1, 1)) - timedelta(days=1)
    y, m = func.extract("year", due_col), func.extract("month", due_col)
    rows = (await db.execute(
        select(y.label("y"), m.label("m"), func.count().label("v"))
        .where(*stmt_where, due_col >= first, due_col <= end)
        .group_by(y, m)
    )).all()
    return _by_month(rows)
