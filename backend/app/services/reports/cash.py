"""Cash & liquidity reports."""

import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.accounts import Account, GLEntry
from app.schemas.report_envelope import Column, DrillLink, ReportResult
from app.services.reports.common import ZERO, money
from app.services.reports.registry import Param, register_report


@register_report(
    id="cash-bank-position",
    title="Cash & Bank Position",
    description="Balance of every cash and bank account as on a date, with total liquidity.",
    category="Cash & liquidity",
    permission=("GL Entry", "report"),
    params=(Param("as_of", "As on", "date", default=None),),
)
async def cash_bank_position(
    db: AsyncSession, company_id: uuid.UUID, *, as_of: date | None = None
) -> ReportResult:
    as_of = as_of or date.today()
    # LEFT JOIN with the date filter in the ON clause keeps accounts with no postings yet.
    stmt = (
        select(
            Account.id,
            Account.account_name,
            Account.account_type,
            Account.account_currency,
            Account.disabled,
            func.coalesce(func.sum(GLEntry.debit - GLEntry.credit), 0),
        )
        .outerjoin(
            GLEntry,
            (GLEntry.account_id == Account.id) & (GLEntry.posting_date <= as_of),
        )
        .where(
            Account.company_id == company_id,
            Account.account_type.in_(["Cash", "Bank"]),
            Account.is_group.is_(False),
        )
        .group_by(Account.id)
        .order_by(Account.account_type, Account.account_name)
    )
    rows: list[dict] = []
    totals = {"Cash": ZERO, "Bank": ZERO}
    for account_id, name, kind, currency, disabled, balance in (await db.execute(stmt)).all():
        balance = Decimal(balance)
        if disabled and balance == ZERO:
            continue  # a retired account with nothing in it is noise
        totals[kind] += balance
        rows.append(
            {
                "account_id": str(account_id),
                "account_name": name,
                "account_type": kind,
                "currency": currency,
                "balance": money(balance),
            }
        )

    return ReportResult(
        id="cash-bank-position",
        title="Cash & Bank Position",
        as_of=as_of,
        columns=[
            Column(key="account_name", label="Account"),
            Column(key="account_type", label="Type"),
            Column(key="currency", label="Currency"),
            Column(key="balance", label="Balance", type="money"),
        ],
        rows=rows,
        totals={
            "cash": money(totals["Cash"]),
            "bank": money(totals["Bank"]),
            "total_liquidity": money(totals["Cash"] + totals["Bank"]),
        },
        notes=[
            "Balance = debits − credits on the account up to the date, in company currency.",
            "Overdrawn accounts show as negative and reduce total liquidity.",
        ],
        drill=[
            DrillLink(
                label="General Ledger", report_id="general-ledger", id_key="account_id",
            )
        ],
    )
