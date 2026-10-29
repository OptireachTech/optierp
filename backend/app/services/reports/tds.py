"""I6 TDS Payable vs Deposited: tax deducted from suppliers against what has been paid to the government.

Read from the ledger accounts that TDS categories post to: credits are deductions, debits are deposits
(however they were recorded — payment entry, journal or tax challan). Deposits are applied to the oldest
deductions first, so what remains unpaid is shown against the month it was deducted, with its due date.
"""

import uuid
from collections import defaultdict
from datetime import date
from decimal import Decimal

from sqlalchemy import extract, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.accounts import Account, GLEntry, TaxWithholdingCategory
from app.schemas.report_envelope import Column, ReportResult
from app.services.reports import common
from app.services.reports.common import ZERO, money
from app.services.reports.registry import Param, register_report

_SOON_DAYS = 7
_DUST = Decimal("0.005")


def challan_due(month_start: date) -> date:
    """TDS deducted in a month is due by the 7th of the next; March's by 30 April."""
    if month_start.month == 3:
        return date(month_start.year, 4, 30)
    nxt = month_start.month + 1
    return date(month_start.year + (nxt > 12), (nxt - 1) % 12 + 1, 7)


@register_report(
    id="tds-payable-vs-deposited",
    title="TDS Payable vs Deposited",
    description="TDS deducted from suppliers and not yet paid to the government, by month of deduction with "
    "the challan due date and what is overdue.",
    category="Statutory",
    permission=("GL Entry", "report"),
    params=(Param("as_of", "As on", "date"),),
)
async def tds_payable_vs_deposited(
    db: AsyncSession, company_id: uuid.UUID, *, as_of: date | None = None
) -> ReportResult:
    as_of = as_of or date.today()
    year = common.indian_fy(as_of)

    categories = (
        await db.execute(
            select(TaxWithholdingCategory.account_id, TaxWithholdingCategory.category_name).where(
                TaxWithholdingCategory.company_id == company_id,
                TaxWithholdingCategory.kind == "TDS",
                TaxWithholdingCategory.disabled.is_(False),
            )
        )
    ).all()
    sections: dict[uuid.UUID, list[str]] = defaultdict(list)
    for account_id, name in categories:
        sections[account_id].append(name)
    names = dict(
        (await db.execute(select(Account.id, Account.account_name).where(Account.id.in_(list(sections))))).all()
    ) if sections else {}

    monthly: dict[uuid.UUID, dict[date, Decimal]] = defaultdict(dict)  # account → month → deducted
    deposited: dict[uuid.UUID, Decimal] = defaultdict(Decimal)
    fy_deducted = fy_deposited = ZERO
    if sections:
        y, m = extract("year", GLEntry.posting_date), extract("month", GLEntry.posting_date)
        for account_id, yy, mm, credit, debit in (
            await db.execute(
                select(GLEntry.account_id, y, m, func.sum(GLEntry.credit), func.sum(GLEntry.debit))
                .where(
                    GLEntry.company_id == company_id,
                    GLEntry.account_id.in_(list(sections)),
                    GLEntry.posting_date <= as_of,
                )
                .group_by(GLEntry.account_id, y, m)
            )
        ).all():
            month = date(int(yy), int(mm), 1)
            monthly[account_id][month] = Decimal(credit)
            deposited[account_id] += Decimal(debit)
            if year.from_date <= month <= year.to_date:
                fy_deducted += Decimal(credit)
                fy_deposited += Decimal(debit)

    rows, excess = [], ZERO
    for account_id in sections:
        remaining = deposited[account_id]
        for month in sorted(monthly[account_id]):
            deducted = monthly[account_id][month]
            applied = min(deducted, remaining)
            remaining -= applied
            unpaid = deducted - applied
            if unpaid <= _DUST:
                continue
            due = challan_due(month)
            late = (as_of - due).days
            rows.append(
                {
                    "account": names.get(account_id),
                    "sections": ", ".join(sorted(sections[account_id])),
                    "month": month,
                    "deducted": money(deducted),
                    "deposited": money(applied),
                    "unpaid": money(unpaid),
                    "due_date": due,
                    "days_overdue": max(late, 0),
                    "status": "Overdue" if late > 0 else f"Due within {_SOON_DAYS} days" if late >= -_SOON_DAYS else "Not yet due",
                }
            )
        excess += remaining
    rows.sort(key=lambda r: (r["month"], r["account"] or ""))

    payable = sum((r["unpaid"] for r in rows), ZERO)
    overdue = [r for r in rows if r["status"] == "Overdue"]
    return ReportResult(
        id="tds-payable-vs-deposited",
        title="TDS Payable vs Deposited",
        as_of=as_of,
        columns=[
            Column(key="account", label="TDS account"),
            Column(key="sections", label="Sections"),
            Column(key="month", label="Deducted in", type="date"),
            Column(key="deducted", label="Deducted", type="money"),
            Column(key="deposited", label="Deposited", type="money"),
            Column(key="unpaid", label="Still to deposit", type="money"),
            Column(key="due_date", label="Due by", type="date"),
            Column(key="days_overdue", label="Days overdue", type="int"),
            Column(key="status", label="Status"),
        ],
        rows=rows,
        totals={
            "tds_payable": money(payable),
            "overdue_amount": money(sum((r["unpaid"] for r in overdue), ZERO)),
            "overdue_months": len(overdue),
            "deducted_this_year": money(fy_deducted),
            "deposited_this_year": money(fy_deposited),
            "deposited_in_excess": money(excess),
        },
        total_types={"overdue_months": "int"},
        notes=[
            "Deducted = credits to the ledger account each TDS category posts to; deposited = debits to it, "
            "whichever way the payment was recorded. Deposits are applied to the oldest deductions first.",
            "Due by = the 7th of the month after deduction; for March, 30 April. Days overdue counts from that date "
            f"to the 'as on' date. Due soon = within {_SOON_DAYS} days.",
            f"This year's figures are for the financial year {year.from_date:%d-%m-%Y} to {year.to_date:%d-%m-%Y}.",
            "A TDS reversal (such as on a debit note) is also a debit, so it counts as a deposit here. Where several "
            "categories share one ledger account they are listed together. Challan numbers (BSR, serial) and "
            "interest at 1.5% a month on late deposits are not calculated.",
            "Only TDS (not TCS) categories are included. A deposit in excess of what was deducted is shown in the totals.",
        ],
    )
