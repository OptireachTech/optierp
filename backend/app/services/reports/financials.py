"""Books-level figures several analytics reports share: the balance-sheet position on a date and
the profit-and-loss result over a period.

Everything is read from the general ledger, so a ratio built from these numbers ties to the
Balance Sheet and Profit & Loss screens. Year-end closing vouchers are left out of the profit
and loss side — they move the whole year's result to equity and would zero the year just closed.
"""

import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.accounts import Account, GLEntry, PurchaseInvoice, SalesInvoice
from app.services.reports.common import ZERO, Period

CLOSING_VOUCHER = "Period Closing Voucher"

_CURRENT_ASSET_TYPES = {"Cash", "Bank", "Receivable", "Stock"}
_CURRENT_LIABILITY_TYPES = {"Payable", "Tax", "Stock Received But Not Billed", "Stock Delivered But Not Billed"}


async def account_map(db: AsyncSession, company_id: uuid.UUID) -> dict[uuid.UUID, Account]:
    rows = (await db.execute(select(Account).where(Account.company_id == company_id))).scalars().all()
    return {a.id: a for a in rows}


async def gl_balances(
    db: AsyncSession,
    company_id: uuid.UUID,
    *,
    from_date: date | None = None,
    to_date: date | None = None,
    exclude_closing: bool = False,
) -> dict[uuid.UUID, Decimal]:
    """Debit − credit per account in the window."""
    stmt = select(GLEntry.account_id, func.coalesce(func.sum(GLEntry.debit - GLEntry.credit), 0)).where(
        GLEntry.company_id == company_id
    )
    if from_date is not None:
        stmt = stmt.where(GLEntry.posting_date >= from_date)
    if to_date is not None:
        stmt = stmt.where(GLEntry.posting_date <= to_date)
    if exclude_closing:
        stmt = stmt.where(GLEntry.voucher_type != CLOSING_VOUCHER)
    rows = (await db.execute(stmt.group_by(GLEntry.account_id))).all()
    return {account_id: Decimal(total) for account_id, total in rows}


def _under(account: Account, accounts: dict[uuid.UUID, Account], group_name: str) -> bool:
    """Is ``account`` inside the group called ``group_name`` (any depth)?"""
    seen, cur = set(), account
    while cur is not None and cur.id not in seen:
        seen.add(cur.id)
        if cur is not account and cur.account_name.strip().lower() == group_name:
            return True
        cur = accounts.get(cur.parent_account_id) if cur.parent_account_id else None
    return False


def balance_class(account: Account, accounts: dict[uuid.UUID, Account]) -> str:
    """Asset / Liability / Equity / Income / Expense — like ``root_type``, except that capital accounts a
    chart files under Liabilities (the India chart does: Shareholders Funds, Reserves and Surplus) are Equity."""
    if account.root_type == "Liability" and _under(account, accounts, "capital account"):
        return "Equity"
    return account.root_type


@dataclass(frozen=True)
class Position:
    as_of: date
    cash: Decimal
    bank: Decimal
    receivables: Decimal
    stock: Decimal
    payables: Decimal
    current_assets: Decimal
    current_liabilities: Decimal
    total_assets: Decimal
    total_liabilities: Decimal

    @property
    def net_worth(self) -> Decimal:
        return self.total_assets - self.total_liabilities


async def position(db: AsyncSession, company_id: uuid.UUID, as_of: date) -> Position:
    accounts = await account_map(db, company_id)
    balances = await gl_balances(db, company_id, to_date=as_of)

    totals = {k: ZERO for k in (
        "cash", "bank", "receivables", "stock", "payables",
        "current_assets", "current_liabilities", "total_assets", "total_liabilities",
    )}
    for account_id, net in balances.items():
        a = accounts.get(account_id)
        if a is None or a.is_group:
            continue
        kind = balance_class(a, accounts)
        if kind == "Asset":
            totals["total_assets"] += net
            if a.account_type in _CURRENT_ASSET_TYPES or _under(a, accounts, "current assets"):
                totals["current_assets"] += net
            if a.account_type == "Cash":
                totals["cash"] += net
            elif a.account_type == "Bank":
                totals["bank"] += net
            elif a.account_type == "Receivable":
                totals["receivables"] += net
            elif a.account_type == "Stock":
                totals["stock"] += net
        elif kind == "Liability":
            owed = -net
            totals["total_liabilities"] += owed
            if a.account_type in _CURRENT_LIABILITY_TYPES or _under(a, accounts, "current liabilities"):
                totals["current_liabilities"] += owed
            if a.account_type == "Payable":
                totals["payables"] += owed
    return Position(as_of=as_of, **totals)


@dataclass(frozen=True)
class Results:
    period: Period
    income: Decimal
    cogs: Decimal
    expenses: Decimal  # all expense accounts, cost of goods sold included
    billed_sales: Decimal  # sales invoices incl. tax, net of credit notes
    billed_purchases: Decimal  # purchase invoices incl. tax, net of debit notes

    @property
    def net_profit(self) -> Decimal:
        return self.income - self.expenses

    @property
    def gross_profit(self) -> Decimal:
        return self.income - self.cogs


async def results(db: AsyncSession, company_id: uuid.UUID, period: Period) -> Results:
    accounts = await account_map(db, company_id)
    balances = await gl_balances(
        db, company_id, from_date=period.from_date, to_date=period.to_date, exclude_closing=True
    )
    income = cogs = expenses = ZERO
    for account_id, net in balances.items():
        a = accounts.get(account_id)
        if a is None or a.is_group:
            continue
        if a.root_type == "Income":
            income += -net
        elif a.root_type == "Expense":
            expenses += net
            if a.account_type == "Cost of Goods Sold":
                cogs += net

    async def billed(model) -> Decimal:
        value = (
            await db.execute(
                select(func.coalesce(func.sum(model.base_grand_total), 0)).where(
                    model.company_id == company_id,
                    model.docstatus == 1,
                    model.is_opening.is_(False),
                    model.posting_date >= period.from_date,
                    model.posting_date <= period.to_date,
                )
            )
        ).scalar_one()
        return Decimal(value)

    return Results(
        period=period, income=income, cogs=cogs, expenses=expenses,
        billed_sales=await billed(SalesInvoice), billed_purchases=await billed(PurchaseInvoice),
    )
