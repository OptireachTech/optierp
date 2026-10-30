"""Tax-audit preparation reports: cash payments above the Section 40A(3) limit.

Built from the ledger, so they cover whatever was posted to a cash account, however it was entered.
"""

import uuid
from collections import defaultdict
from datetime import date
from decimal import Decimal

from sqlalchemy import String, case, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ValidationError
from app.models.accounts import Account, GLEntry
from app.models.buying import Supplier
from app.models.selling import Customer
from app.schemas.report_envelope import Column, ReportResult
from app.services.reports import common
from app.services.reports.common import ZERO, money
from app.services.reports.registry import Param, register_report

CASH_LIMIT = Decimal("10000")
_NO_PARTY = "No party recorded"


async def _names(db: AsyncSession, company_id: uuid.UUID, wanted: dict[str, set[uuid.UUID]]) -> dict[tuple[str, uuid.UUID], str]:
    out: dict[tuple[str, uuid.UUID], str] = {}
    for kind, model, column in (("Supplier", Supplier, Supplier.supplier_name), ("Customer", Customer, Customer.customer_name)):
        ids = wanted.get(kind)
        if ids:
            for pid, name in (
                await db.execute(select(model.id, column).where(model.company_id == company_id, model.id.in_(ids)))
            ).all():
                out[(kind, pid)] = name
    return out


@register_report(
    id="cash-payments-40a3",
    title="Cash Payments Above ₹10,000 (Sec 40A(3))",
    description="Cash paid out to one person in one day above ₹10,000 — expenses an auditor may disallow — "
    "with the vouchers behind each case.",
    category="Statutory",
    permission=("GL Entry", "report"),
    params=(
        Param("from_date", "From", "date"),
        Param("to_date", "To", "date"),
        Param("limit", "Daily limit per person (₹)", "decimal", default=10000),
    ),
)
async def cash_payments_40a3(
    db: AsyncSession,
    company_id: uuid.UUID,
    *,
    from_date: date | None = None,
    to_date: date | None = None,
    limit: Decimal | int = CASH_LIMIT,
) -> ReportResult:
    to_date = to_date or date.today()
    from_date = from_date or common.indian_fy(to_date).from_date
    if from_date > to_date:
        raise ValidationError("from_date must be on or before to_date")
    limit = Decimal(limit if limit is not None else CASH_LIMIT)
    if limit <= ZERO:
        raise ValidationError("limit must be greater than zero")

    is_cash = Account.account_type == "Cash"
    is_other = func.coalesce(Account.account_type, "").not_in(["Cash", "Bank"])  # most accounts have no type (NULL)
    cash_net = func.coalesce(func.sum(case((is_cash, GLEntry.credit - GLEntry.debit), else_=0)), 0)
    other_net = func.coalesce(func.sum(case((is_other, GLEntry.debit - GLEntry.credit), else_=0)), 0)
    party = func.max(
        case((GLEntry.party_id.is_not(None), cast(GLEntry.party_type, String) + ":" + cast(GLEntry.party_id, String)))
    )
    touches_cash = (
        select(GLEntry.voucher_id)
        .join(Account, Account.id == GLEntry.account_id)
        .where(
            GLEntry.company_id == company_id,
            GLEntry.posting_date >= from_date,
            GLEntry.posting_date <= to_date,
            is_cash,
        )
    )
    vouchers = (
        await db.execute(
            select(GLEntry.posting_date, GLEntry.voucher_type, GLEntry.voucher_id, GLEntry.voucher_no, party, cash_net, other_net)
            .join(Account, Account.id == GLEntry.account_id)
            .where(GLEntry.company_id == company_id, GLEntry.voucher_id.in_(touches_cash))
            .group_by(GLEntry.posting_date, GLEntry.voucher_type, GLEntry.voucher_id, GLEntry.voucher_no)
            .having(cash_net > 0)
        )
    ).all()

    # What actually went to somebody: the cash that left, capped by what the other side of the voucher received.
    # A deposit into the bank, or a cancelled voucher and its reversal, therefore comes to nothing.
    groups: dict[tuple[date, str], dict] = defaultdict(lambda: {"paid": ZERO, "vouchers": []})
    wanted: dict[str, set[uuid.UUID]] = defaultdict(set)
    for day, _vtype, voucher_id, voucher_no, party_key, cash, other in vouchers:
        paid = min(Decimal(cash), Decimal(other))
        if paid <= ZERO:
            continue
        key = party_key or f"voucher:{voucher_id}"
        if party_key:
            kind, _, pid = party_key.partition(":")
            wanted[kind].add(uuid.UUID(pid))
        g = groups[(day, key)]
        g["paid"] += paid
        g["vouchers"].append(voucher_no)
    names = await _names(db, company_id, wanted)

    rows = []
    for (day, key), g in groups.items():
        if g["paid"] <= limit:
            continue
        if key.startswith("voucher:"):
            payee = _NO_PARTY
        else:
            kind, _, pid = key.partition(":")
            payee = names.get((kind, uuid.UUID(pid)), f"{kind} (unnamed)")
        rows.append(
            {
                "posting_date": day,
                "payee": payee,
                "vouchers": ", ".join(sorted(g["vouchers"])),
                "voucher_count": len(g["vouchers"]),
                "cash_paid": money(g["paid"]),
                "limit": money(limit),
                "excess": money(g["paid"] - limit),
                "disallowable": money(g["paid"]),
            }
        )
    rows.sort(key=lambda r: (-r["cash_paid"], r["posting_date"], r["payee"]))
    total_paid = sum((r["cash_paid"] for r in rows), ZERO)
    return ReportResult(
        id="cash-payments-40a3",
        title="Cash Payments Above ₹10,000 (Sec 40A(3))",
        from_date=from_date,
        to_date=to_date,
        filters={"limit": str(money(limit))},
        columns=[
            Column(key="posting_date", label="Date", type="date"),
            Column(key="payee", label="Paid to"),
            Column(key="vouchers", label="Vouchers"),
            Column(key="voucher_count", label="No. of vouchers", type="int"),
            Column(key="cash_paid", label="Cash paid that day", type="money"),
            Column(key="limit", label="Limit", type="money"),
            Column(key="excess", label="Above the limit", type="money"),
            Column(key="disallowable", label="May be disallowed", type="money"),
        ],
        rows=rows,
        totals={
            "cases": len(rows),
            "cash_paid": money(total_paid),
            "may_be_disallowed": money(total_paid),
        },
        total_types={"cases": "int"},
        notes=[
            f"A case is cash paid to one person in one day above {money(limit)}. Section 40A(3) disallows the whole expense "
            "(not only the excess) when it is paid in cash above the limit.",
            "Cash paid = what left cash accounts to the other side of the voucher. Deposits into a bank, transfers "
            "between cash and bank, and cancelled vouchers are not payments to a person.",
            "A person is the party on the voucher's ledger entries. Vouchers with no party (for example a journal entry "
            "debiting an expense) cannot be added together and are tested one by one, shown as 'No party recorded'.",
            "Not applied: the higher ₹35,000 limit for transport hire, payments to banks, government or other exempt "
            "payees (Rule 6DD), and cash receipts of ₹2 lakh or more (Section 269ST). A CA should review the list.",
        ],
    )
