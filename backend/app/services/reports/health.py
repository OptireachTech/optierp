"""A4 Business Health Score and A5 Month-End Close Checklist.

Both are built from figures other reports already compute, so they add no new accounting. The score turns five of them into
0-100 marks with fixed, published formulas; the checklist lists the things that usually have to be cleared before the books
are closed for a month.
"""

import uuid
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.accounts import (
    FiscalYear, JournalEntry, PaymentEntry, PeriodClosingVoucher, PurchaseInvoice, SalesInvoice, SalesInvoiceItem,
)
from app.models.assets import Asset, AssetDepreciationSchedule
from app.models.base import DOCSTATUS_SUBMITTED
from app.models.stock import DeliveryNote, DeliveryNoteItem
from app.schemas.report_envelope import ChartHint, Column, ReportResult
from app.services.reports import common, financials
from app.services.reports.banking import bank_reconciliation_ageing
from app.services.reports.common import ZERO, money
from app.services.reports.data_quality import data_quality
from app.services.reports.inventory import slow_dead_stock
from app.services.reports.payments import unallocated_payments
from app.services.reports.registry import Param, register_report
from app.services.reports.tds import tds_payable_vs_deposited

HUNDRED = Decimal(100)
_DUST = Decimal("0.005")


def _clamp(value: Decimal) -> Decimal:
    return max(ZERO, min(HUNDRED, value))


def _status(score: Decimal | None) -> str:
    return "Not enough data" if score is None else "Good" if score >= 75 else "Watch" if score >= 50 else "Poor"


def _rating(score: Decimal) -> str:
    return "Healthy" if score >= 80 else "Fair" if score >= 60 else "Needs attention" if score >= 40 else "At risk"


# --- A4 Business Health Score ----------------------------------------------------------------

_WEIGHTS = {"Liquidity": 25, "Collections": 20, "Profit trend": 20, "Stock health": 15, "Compliance": 20}


@register_report(
    id="business-health-score",
    title="Business Health Score",
    description="One 0-100 mark for the business built from five measures — liquidity, collections, profit trend, stock "
    "health and compliance — each with a published formula, so you can see what drags it down.",
    category="Executive",
    permission=("GL Entry", "report"),
    params=(Param("as_of", "As on", "date"),),
)
async def business_health_score(db: AsyncSession, company_id: uuid.UUID, *, as_of: date | None = None) -> ReportResult:
    as_of = as_of or date.today()
    scores: dict[str, tuple[Decimal | None, str]] = {}

    # Liquidity: current ratio, 100 at 2.0 or more, 0 at 0.5 or less.
    pos = await financials.position(db, company_id, as_of)
    if pos.current_liabilities > ZERO:
        ratio = pos.current_assets / pos.current_liabilities
        scores["Liquidity"] = (_clamp((ratio - Decimal("0.5")) / Decimal("1.5") * HUNDRED), f"Current ratio {ratio:.2f}")
    elif pos.current_assets > ZERO:
        scores["Liquidity"] = (HUNDRED, "No current liabilities")
    else:
        scores["Liquidity"] = (None, "No current assets or liabilities")

    # Collections: 100 less the share of receivables already past due.
    receivable = (
        await db.execute(
            select(func.coalesce(func.sum(SalesInvoice.outstanding_amount), 0),
                   func.coalesce(func.sum(SalesInvoice.outstanding_amount).filter(
                       func.coalesce(SalesInvoice.due_date, SalesInvoice.posting_date) < as_of), 0))
            .where(SalesInvoice.company_id == company_id, SalesInvoice.docstatus == DOCSTATUS_SUBMITTED,
                   SalesInvoice.outstanding_amount > _DUST, SalesInvoice.posting_date <= as_of)
        )
    ).one()
    owed, overdue = Decimal(receivable[0]), Decimal(receivable[1])
    if owed > ZERO:
        share = overdue / owed * HUNDRED
        scores["Collections"] = (_clamp(HUNDRED - share), f"{share:.1f}% of receivables overdue")
    else:
        scores["Collections"] = (None, "No unpaid invoices")

    # Profit trend: gross margin of the last three months against the three before, with a penalty for a loss.
    first = as_of.replace(day=1)
    for _ in range(2):  # the first day of the month two months back
        first = (first - timedelta(days=1)).replace(day=1)
    recent = common.Period(first, as_of)
    earlier_end = first - timedelta(days=1)
    earlier_start = earlier_end.replace(day=1)
    for _ in range(2):
        earlier_start = (earlier_start - timedelta(days=1)).replace(day=1)
    earlier = common.Period(earlier_start, earlier_end)
    now_r, before_r = await financials.results(db, company_id, recent), await financials.results(db, company_id, earlier)
    if now_r.income > ZERO:
        margin_now = (now_r.income - now_r.cogs) / now_r.income * HUNDRED
        change = None if before_r.income <= ZERO else margin_now - (before_r.income - before_r.cogs) / before_r.income * HUNDRED
        base = Decimal(50) + (Decimal(5) * change if change is not None else ZERO)
        if now_r.net_profit < ZERO:
            base -= 20
        text = f"Gross margin {margin_now:.1f}%" + ("" if change is None else f", {change:+.1f} points on the three months before")
        scores["Profit trend"] = (_clamp(base), text + ("; making a loss" if now_r.net_profit < ZERO else ""))
    else:
        scores["Profit trend"] = (None, "No income in the last three months")

    # Stock health: 100 less the share of stock value not moved for 90 days.
    stuck = await slow_dead_stock(db, company_id, as_of=as_of, days=90)
    if pos.stock > ZERO:
        locked = Decimal(stuck.totals["value_locked"]) / pos.stock * HUNDRED
        scores["Stock health"] = (_clamp(HUNDRED - locked), f"{locked:.1f}% of stock idle for 90 days")
    else:
        scores["Stock health"] = (None, "No stock held")

    # Compliance: data-quality errors and warnings, and TDS deposits overdue.
    quality = await data_quality(db, company_id, from_date=common.month_of(as_of).from_date, to_date=as_of)
    tds = await tds_payable_vs_deposited(db, company_id, as_of=as_of)
    errors, warnings = int(quality.totals["errors"]), int(quality.totals["warnings"])
    late_tds = int(tds.totals["overdue_months"])
    scores["Compliance"] = (
        _clamp(HUNDRED - 15 * errors - 3 * warnings - (20 if late_tds else 0)),
        f"{errors} data errors, {warnings} warnings, {late_tds} month(s) of TDS overdue",
    )

    available = {k: v for k, v in scores.items() if v[0] is not None}
    weight_total = sum(_WEIGHTS[k] for k in available)
    overall = sum((v[0] * _WEIGHTS[k] for k, v in available.items()), ZERO) / weight_total if weight_total else None
    rows = [
        {
            "pillar": k, "measure": scores[k][1], "score": None if scores[k][0] is None else money(scores[k][0]),
            "weight": _WEIGHTS[k], "points": None if scores[k][0] is None else money(scores[k][0] * _WEIGHTS[k] / weight_total),
            "status": _status(scores[k][0]),
        }
        for k in _WEIGHTS
    ]
    return ReportResult(
        id="business-health-score",
        title="Business Health Score",
        as_of=as_of,
        columns=[
            Column(key="pillar", label="Measure"),
            Column(key="measure", label="What it shows"),
            Column(key="score", label="Score (0-100)", type="qty"),
            Column(key="weight", label="Weight", type="int"),
            Column(key="points", label="Points added to the total", type="qty"),
            Column(key="status", label="Status"),
        ],
        rows=rows,
        totals={"score": None if overall is None else money(overall), "rating": None if overall is None else _rating(overall),
                "measures_scored": len(available)},
        total_types={"score": "qty", "rating": "text", "measures_scored": "int"},
        notes=[
            "Liquidity (weight 25): current ratio, 100 at 2.0 or more and 0 at 0.5 or less, in between in a straight line. "
            "Collections (20): 100 minus the percentage of unpaid receivables already past their due date.",
            "Profit trend (20): 50 plus 5 points for each percentage point the gross margin of the last three months is above the three "
            "months before, less 20 if the last three months made a loss. Stock health (15): 100 minus the percentage of stock value not "
            "moved for 90 days.",
            "Compliance (20): 100 minus 15 for each data-quality error and 3 for each warning this month, minus 20 if TDS deposits are overdue. "
            "A measure with no data (no stock, no receivables) is left out and the other weights are scaled up.",
            "Healthy 80 and over, Fair 60 to 79, Needs attention 40 to 59, At risk under 40. The weights and cut-offs are a judgement, "
            "not a standard: use the score to find where to look, and the measures behind it to decide what to do.",
        ],
        chart=ChartHint(kind="bar", x="pillar", y=["score"]),
    )


# --- A5 Month-End Close Checklist ------------------------------------------------------------


@register_report(
    id="month-end-checklist",
    title="Month-End Close Checklist",
    description="The things that usually have to be cleared before a month is closed: draft documents, uncleared bank items, "
    "unbilled deliveries, unposted depreciation, advances, an unclosed year and overdue TDS.",
    category="Executive",
    permission=("GL Entry", "report"),
    params=(Param("as_of", "Close up to", "date"),),
)
async def month_end_checklist(db: AsyncSession, company_id: uuid.UUID, *, as_of: date | None = None) -> ReportResult:
    as_of = as_of or date.today()
    month_start = common.month_of(as_of).from_date
    rows: list[dict] = []

    def add(area: str, check: str, count: int, amount: Decimal | None, fix: str) -> None:
        rows.append({"area": area, "check": check, "count": count, "amount": None if amount is None else money(amount),
                     "status": "Clear" if count == 0 else "Needs attention", "where_to_fix": fix})

    for label, model, amount_col in (
        ("Draft sales invoices", SalesInvoice, SalesInvoice.base_grand_total),
        ("Draft purchase invoices", PurchaseInvoice, PurchaseInvoice.base_grand_total),
        ("Draft payment entries", PaymentEntry, PaymentEntry.paid_amount),
        ("Draft journal entries", JournalEntry, None),
    ):
        n, total = (
            await db.execute(
                select(func.count(), func.coalesce(func.sum(amount_col), 0) if amount_col is not None else func.count())
                .where(model.company_id == company_id, model.docstatus == 0, model.posting_date <= as_of)
            )
        ).one()
        add("Documents", label, int(n), None if amount_col is None else Decimal(total), "Submit or delete the drafts; they are not in the ledger")

    aging = await bank_reconciliation_ageing(db, company_id, as_of=as_of)
    old = [r for r in aging.rows if r["age_days"] > 30]
    add("Banking", "Bank entries not cleared for more than 30 days", len(old), sum((r["amount"] for r in old), ZERO), "Bank Reconciliation")

    missing = (
        await db.execute(
            select(func.count()).select_from(SalesInvoiceItem).join(SalesInvoice, SalesInvoice.id == SalesInvoiceItem.invoice_id)
            .where(SalesInvoice.company_id == company_id, SalesInvoice.docstatus == DOCSTATUS_SUBMITTED, SalesInvoice.posting_date >= month_start,
                   SalesInvoice.posting_date <= as_of, func.coalesce(SalesInvoiceItem.hsn_sac_code, "") == "")
        )
    ).scalar_one()
    add("GST", "Sales invoice lines this month with no HSN / SAC code", int(missing), None, "Item master, then the invoice")

    n, total = (
        await db.execute(
            select(func.count(func.distinct(DeliveryNote.id)), func.coalesce(func.sum(DeliveryNoteItem.amount), 0))
            .join(DeliveryNoteItem, DeliveryNoteItem.delivery_note_id == DeliveryNote.id)
            .where(DeliveryNote.company_id == company_id, DeliveryNote.docstatus == DOCSTATUS_SUBMITTED, DeliveryNote.is_return.is_(False),
                   DeliveryNote.status == "To Bill", DeliveryNote.posting_date <= as_of)
        )
    ).one()
    add("Sales", "Deliveries not yet invoiced", int(n), Decimal(total), "Create sales invoices from the delivery notes")

    due = (
        await db.execute(
            select(func.count(), func.coalesce(func.sum(AssetDepreciationSchedule.depreciation_amount), 0))
            .join(Asset, Asset.id == AssetDepreciationSchedule.asset_id)
            .where(Asset.company_id == company_id, Asset.docstatus == DOCSTATUS_SUBMITTED, AssetDepreciationSchedule.posted.is_(False),
                   AssetDepreciationSchedule.schedule_date <= as_of)
        )
    ).one()
    add("Assets", "Depreciation due but not yet posted", int(due[0]), Decimal(due[1]), "Run depreciation on the assets")

    advances = await unallocated_payments(db, company_id, as_of=as_of)
    add("Payments", "Payments not yet matched to invoices", int(advances.totals["payments"]),
        Decimal(advances.totals["received_not_matched"]) + Decimal(advances.totals["paid_not_matched"]), "Payment Reconciliation")

    closed = set((await db.execute(select(PeriodClosingVoucher.fiscal_year_id).where(
        PeriodClosingVoucher.company_id == company_id, PeriodClosingVoucher.docstatus == DOCSTATUS_SUBMITTED))).scalars())
    unclosed = [fy for fy in (await db.execute(select(FiscalYear).where(FiscalYear.company_id == company_id, FiscalYear.year_end_date < as_of))).scalars()
                if fy.id not in closed]
    add("Year end", "Earlier financial years not closed", len(unclosed), None, "Period Closing Voucher")

    tds = await tds_payable_vs_deposited(db, company_id, as_of=as_of)
    add("Tax", "Months of TDS overdue for deposit", int(tds.totals["overdue_months"]), Decimal(tds.totals["overdue_amount"]), "Deposit the TDS, then record the challan")

    quality = await data_quality(db, company_id, from_date=month_start, to_date=as_of)
    add("Data", "Data-quality errors", int(quality.totals["errors"]), None, "Data Quality report")

    pending = sum(1 for r in rows if r["status"] != "Clear")
    return ReportResult(
        id="month-end-checklist",
        title="Month-End Close Checklist",
        as_of=as_of,
        columns=[
            Column(key="area", label="Area"),
            Column(key="check", label="Check"),
            Column(key="count", label="How many", type="int"),
            Column(key="amount", label="Amount", type="money"),
            Column(key="status", label="Status"),
            Column(key="where_to_fix", label="Where to fix it"),
        ],
        rows=rows,
        totals={"checks": len(rows), "needing_attention": pending, "clear": len(rows) - pending,
                "ready_to_close": "Yes" if pending == 0 else "No"},
        total_types={"checks": "int", "needing_attention": "int", "clear": "int", "ready_to_close": "text"},
        notes=[
            "Each line counts what stands as at the date: drafts dated up to it, bank entries uncleared for over 30 days, "
            "deliveries still waiting for an invoice, depreciation scheduled up to it but not posted, payments not matched, "
            "financial years that have ended without a closing voucher, TDS months overdue and data-quality errors this month.",
            "A clear checklist does not mean the books are right: it covers what OptiERP can see. Stock counts, accrued "
            "expenses, prepayments, provisions, bank statements and supplier statements still have to be checked by a person.",
            "Counts are as the books stand now, so a past date shows today's balances of unposted items.",
        ],
    )
