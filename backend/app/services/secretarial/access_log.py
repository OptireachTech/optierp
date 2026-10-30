"""What a delegated firm actually looked at.

Plan §2.2.1 attaches two obligations to ``ledger_read`` being the default rung:
the client is told in plain words that the firm can read their books *before* they
accept, and **the reading itself is recorded**. The first was already done on the
engagement screen; this module is the second.

Deliberately coarse. "Trial balance opened", "general ledger queried" — not which
rows came back. Row-level read logging on a ledger produces a log nobody can
answer a question from, and a second permanent copy of the very data the tiering
model exists to avoid keeping twice (see ``services.audit``). What a client
actually wants to know is *whether* their CS went into the books last Tuesday, and
that is what a coarse entry answers.

Recorded by middleware rather than per-endpoint: the set of paths that count is a
property of the financial surface, not of any one router, and a per-router
dependency is a thing the next report added would forget.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.core import AuditLog

# Path fragments that count as reading the client's books, mapped to the plain
# words a client sees. Matched against the request path, so a new report under an
# existing prefix is covered automatically.
WATCHED_PREFIXES: tuple[tuple[str, str], ...] = (
    ("/reports/general-ledger", "General ledger"),
    ("/reports/trial-balance", "Trial balance"),
    ("/reports/profit-and-loss", "Profit & loss"),
    ("/reports/balance-sheet", "Balance sheet"),
    ("/reports/", "Financial report"),
    ("/journal-entries", "Journal entries"),
    ("/gl-entries", "Ledger entries"),
    ("/sales-invoices", "Sales invoices"),
    ("/purchase-invoices", "Purchase invoices"),
    ("/bank-transactions", "Bank transactions"),
    ("/payment-entries", "Payments"),
)

# One entry per (firm, surface) per window, rather than one per request. A report
# screen that polls, or a user paging through a ledger, would otherwise bury the
# log in near-identical rows and make "did they look at my books" harder to answer,
# not easier.
DEDUPE_WINDOW = timedelta(minutes=15)


def classify(path: str) -> str | None:
    """The plain-words label for a path, or ``None`` if it is not a financial read."""
    for prefix, label in WATCHED_PREFIXES:
        if prefix in path:
            return label
    return None


async def record(
    db: AsyncSession,
    *,
    label: str,
    user_id: uuid.UUID,
    company_id: uuid.UUID,
    acting_company_id: uuid.UUID,
) -> bool:
    """Append one coarse read entry unless an identical one is already recent.

    Returns whether a row was written, which is only of interest to tests.
    """
    since = datetime.now(UTC) - DEDUPE_WINDOW
    recent = await db.scalar(
        select(AuditLog.id)
        .where(
            AuditLog.doctype == label,
            AuditLog.action == "READ",
            AuditLog.user_id == user_id,
            AuditLog.company_id == company_id,
            AuditLog.acting_company_id == acting_company_id,
            AuditLog.creation >= since,
        )
        .limit(1)
    )
    if recent is not None:
        return False
    db.add(
        AuditLog(
            doctype=label,
            document_id=None,
            action="READ",
            user_id=user_id,
            company_id=company_id,
            acting_company_id=acting_company_id,
        )
    )
    await db.flush()
    return True


async def activity(
    db: AsyncSession,
    *,
    company_id: uuid.UUID,
    firm_company_id: uuid.UUID,
    limit: int = 100,
) -> list[AuditLog]:
    """Everything one firm has done in this tenant, newest first.

    Both halves: the coarse reads above and every ordinary write, which carry the
    same ``acting_company_id`` because ``log_audit`` picks it up from the request
    context. One query answers "what has my CS been doing" for both.
    """
    stmt = (
        select(AuditLog)
        .where(
            AuditLog.company_id == company_id,
            AuditLog.acting_company_id == firm_company_id,
        )
        .order_by(AuditLog.creation.desc())
        .limit(limit)
    )
    return list((await db.execute(stmt)).scalars().all())
