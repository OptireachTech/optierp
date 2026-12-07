"""H1 Asset Movement Schedule: the Schedule III gross block / depreciation / net block roll-forward.

For each asset category: gross block at the start, additions, disposals, gross block at the end;
accumulated depreciation at the start, the charge for the period, depreciation removed with
disposals, and the end balance; then the net block at both ends. Per-asset accumulated depreciation
comes from each asset's own schedule, the same basis the Fixed Asset Register uses.
"""

import uuid
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.exceptions import ValidationError
from app.models.assets import Asset
from app.models.base import DOCSTATUS_SUBMITTED
from app.schemas.report_envelope import Column, ReportResult
from app.services.reports import common
from app.services.reports.common import ZERO, money
from app.services.reports.registry import Param, register_report

_DISPOSED = ("Sold", "Scrapped")
_FIELDS = (
    "gross_opening", "additions", "disposals", "gross_closing",
    "dep_opening", "dep_brought_in", "dep_charge", "dep_on_disposals", "dep_closing",
    "net_opening", "net_closing",
)


def _acquired(a: Asset) -> date:
    return a.purchase_date or a.available_for_use_date


def _accumulated(a: Asset, on: date) -> Decimal:
    """Accumulated depreciation on ``a`` after everything posted up to and including ``on``."""
    posted = sum((r.depreciation_amount for r in a.schedule if r.posted and r.schedule_date <= on), ZERO)
    return a.opening_accumulated_depreciation + a.accumulated_depreciation_adjustment + posted


@register_report(
    id="asset-movement-schedule",
    title="Asset Movement Schedule",
    description="Gross block, depreciation and net block by asset category: opening, additions, disposals, "
    "depreciation charge and closing — the fixed-asset note for the balance sheet.",
    category="Accounts",
    permission=("Asset", "report"),
    params=(Param("from_date", "From", "date"), Param("to_date", "To", "date")),
)
async def asset_movement_schedule(
    db: AsyncSession,
    company_id: uuid.UUID,
    *,
    from_date: date | None = None,
    to_date: date | None = None,
) -> ReportResult:
    to_date = to_date or date.today()
    from_date = from_date or common.indian_fy(to_date).from_date
    if from_date > to_date:
        raise ValidationError("from_date must be on or before to_date")
    day_before = from_date - timedelta(days=1)

    assets = (
        (
            await db.execute(
                select(Asset)
                .options(selectinload(Asset.schedule))
                .where(Asset.company_id == company_id, Asset.docstatus == DOCSTATUS_SUBMITTED)
            )
        )
        .scalars()
        .all()
    )

    by_category: dict[str, dict[str, Decimal]] = defaultdict(lambda: {f: ZERO for f in _FIELDS})
    counted = 0
    for a in assets:
        bought = _acquired(a)
        disposed = a.disposal_date if a.status in _DISPOSED else None
        if bought > to_date or (disposed is not None and disposed < from_date):
            continue  # not yet bought by the end, or already gone before the start
        counted += 1
        c = by_category[a.category_name]
        gross = a.gross_purchase_amount
        if bought < from_date:
            c["gross_opening"] += gross
            c["dep_opening"] += _accumulated(a, day_before)
        else:
            c["additions"] += gross
            c["dep_brought_in"] += a.opening_accumulated_depreciation + a.accumulated_depreciation_adjustment
        c["dep_charge"] += sum(
            (r.depreciation_amount for r in a.schedule if r.posted and from_date <= r.schedule_date <= to_date),
            ZERO,
        )
        if disposed is not None and disposed <= to_date:
            c["disposals"] += gross
            c["dep_on_disposals"] += _accumulated(a, disposed)

    rows = []
    for category in sorted(by_category):
        c = by_category[category]
        c["gross_closing"] = c["gross_opening"] + c["additions"] - c["disposals"]
        c["dep_closing"] = c["dep_opening"] + c["dep_brought_in"] + c["dep_charge"] - c["dep_on_disposals"]
        c["net_opening"] = c["gross_opening"] - c["dep_opening"]
        c["net_closing"] = c["gross_closing"] - c["dep_closing"]
        rows.append({"category": category, **{f: money(c[f]) for f in _FIELDS}})
    total = {f: sum((by_category[k][f] for k in by_category), ZERO) for f in _FIELDS}

    return ReportResult(
        id="asset-movement-schedule",
        title="Asset Movement Schedule",
        from_date=from_date,
        to_date=to_date,
        columns=[
            Column(key="category", label="Asset category"),
            Column(key="gross_opening", label="Gross block: opening", type="money"),
            Column(key="additions", label="Additions", type="money"),
            Column(key="disposals", label="Disposals", type="money"),
            Column(key="gross_closing", label="Gross block: closing", type="money"),
            Column(key="dep_opening", label="Depreciation: opening", type="money"),
            Column(key="dep_brought_in", label="Brought in with additions", type="money"),
            Column(key="dep_charge", label="Charge for the period", type="money"),
            Column(key="dep_on_disposals", label="On disposals", type="money"),
            Column(key="dep_closing", label="Depreciation: closing", type="money"),
            Column(key="net_opening", label="Net block: opening", type="money"),
            Column(key="net_closing", label="Net block: closing", type="money"),
        ],
        rows=rows,
        totals={"assets": counted, **{f: money(total[f]) for f in _FIELDS}},
        total_types={"assets": "int"},
        notes=[
            "Gross block = purchase cost. An asset is an addition when its purchase date (the available-for-use date "
            "if none) falls in the period, and in the opening block if earlier. Assets sold or scrapped before the "
            "period, or bought after it, are left out.",
            "Disposals = the cost of assets sold or scrapped in the period. Depreciation on disposals = the "
            "accumulated depreciation on those assets at their disposal date.",
            "Accumulated depreciation = opening balance entered on the asset + any adjustment + depreciation entries "
            "posted up to the date, from each asset's own schedule. Opening and adjustment amounts on assets added "
            "in the period appear as 'Brought in with additions' so the columns add up.",
            "Closing = opening + additions − disposals (cost) and opening + brought in + charge − on disposals "
            "(depreciation). Net block = gross block − accumulated depreciation.",
            "The sale proceeds and profit or loss on disposal are not part of this schedule.",
        ],
    )
