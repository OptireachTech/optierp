"""H2 Book vs Tax Depreciation: the depreciation charged in the books against the Income-tax block depreciation,
and the gap between the closing book value and the closing tax value (the base for deferred tax).

Book and tax are matched through the tax block set on each asset category.
"""

import re
import uuid
from collections import defaultdict
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.exceptions import ValidationError
from app.models.assets import Asset, AssetCategory
from app.models.base import DOCSTATUS_SUBMITTED
from app.models.tax_corporate import TaxDepreciationRegister
from app.schemas.report_envelope import Column, ReportResult
from app.services.reports import common
from app.services.reports.assets import _DISPOSED, _accumulated, _acquired
from app.services.reports.common import ZERO, money
from app.services.reports.registry import Param, register_report

_NO_BLOCK = "(No tax block set)"
_AY = re.compile(r"^(\d{4})-(\d{2})$")


def ay_window(ay_code: str) -> tuple[date, date]:
    """The financial year an assessment year assesses: AY 2027-28 -> 1 Apr 2026 to 31 Mar 2027."""
    m = _AY.match(ay_code or "")
    if not m or int(m.group(2)) != (int(m.group(1)) + 1) % 100:
        raise ValidationError("ay_code must look like 2027-28")
    start_year = int(m.group(1)) - 1
    return date(start_year, 4, 1), date(start_year + 1, 3, 31)


def _current_ay() -> str:
    end_year = common.indian_fy(date.today()).to_date.year
    return f"{end_year + 1}-{(end_year + 2) % 100:02d}"


@register_report(
    id="book-vs-tax-depreciation",
    title="Book vs Tax Depreciation",
    description="Depreciation charged in the books against the Income-tax block depreciation for the year, and the "
    "gap between the closing book value and the closing tax value — the base for deferred tax.",
    category="Accounts",
    permission=("Asset", "report"),
    params=(Param("ay_code", "Assessment year (e.g. 2027-28; default: latest with a tax register)", "str"),),
)
async def book_vs_tax_depreciation(
    db: AsyncSession, company_id: uuid.UUID, *, ay_code: str | None = None
) -> ReportResult:
    if not ay_code:
        ay_code = (
            await db.execute(
                select(TaxDepreciationRegister.ay_code)
                .where(TaxDepreciationRegister.company_id == company_id)
                .order_by(TaxDepreciationRegister.ay_code.desc())
                .limit(1)
            )
        ).scalar() or _current_ay()
    from_date, to_date = ay_window(ay_code)

    registers = (
        await db.execute(
            select(TaxDepreciationRegister).where(
                TaxDepreciationRegister.company_id == company_id, TaxDepreciationRegister.ay_code == ay_code
            )
        )
    ).scalars().all()
    categories = {
        c.id: (c.category_name, c.tax_block_code)
        for c in (await db.execute(select(AssetCategory).where(AssetCategory.company_id == company_id))).scalars()
    }
    assets = (
        await db.execute(
            select(Asset)
            .options(selectinload(Asset.schedule))
            .where(Asset.company_id == company_id, Asset.docstatus == DOCSTATUS_SUBMITTED)
        )
    ).scalars().all()

    blocks: dict[str, dict] = defaultdict(
        lambda: {"categories": set(), "book_dep": ZERO, "tax_dep": ZERO, "book_wdv": ZERO, "tax_wdv": ZERO, "in_tax": False}
    )
    for r in registers:
        b = blocks[r.block_code]
        b["tax_dep"] += Decimal(r.depreciation_amount) + Decimal(r.additional_depreciation_amount)
        b["tax_wdv"] += Decimal(r.closing_wdv)
        b["in_tax"] = True
    for a in assets:
        name, block = categories.get(a.asset_category_id, (a.category_name, None))
        b = blocks[block or _NO_BLOCK]
        b["categories"].add(name)
        bought = _acquired(a)
        disposed = a.disposal_date if a.status in _DISPOSED else None
        if bought > to_date:
            continue
        b["book_dep"] += sum(
            (r.depreciation_amount for r in a.schedule if r.posted and from_date <= r.schedule_date <= to_date), ZERO
        )
        if disposed is None or disposed > to_date:
            b["book_wdv"] += a.gross_purchase_amount - _accumulated(a, to_date)

    rows = []
    for code in sorted(blocks, key=lambda c: (c == _NO_BLOCK, c)):
        b = blocks[code]
        if code == _NO_BLOCK:
            note = "Set a tax block on the asset category"
        elif not b["in_tax"]:
            note = "No tax register for this assessment year"
        else:
            note = None
        rows.append(
            {
                "tax_block": code,
                "categories": ", ".join(sorted(b["categories"])) or None,
                "book_depreciation": money(b["book_dep"]),
                "tax_depreciation": money(b["tax_dep"]),
                "depreciation_difference": money(b["book_dep"] - b["tax_dep"]),
                "book_value": money(b["book_wdv"]),
                "tax_value": money(b["tax_wdv"]),
                "value_difference": money(b["tax_wdv"] - b["book_wdv"]),
                "note": note,
            }
        )
    total = {k: sum((blocks[c][k] for c in blocks), ZERO) for k in ("book_dep", "tax_dep", "book_wdv", "tax_wdv")}
    return ReportResult(
        id="book-vs-tax-depreciation",
        title="Book vs Tax Depreciation",
        from_date=from_date,
        to_date=to_date,
        filters={"ay_code": ay_code},
        columns=[
            Column(key="tax_block", label="Tax block"),
            Column(key="categories", label="Asset categories"),
            Column(key="book_depreciation", label="Book depreciation", type="money"),
            Column(key="tax_depreciation", label="Tax depreciation", type="money"),
            Column(key="depreciation_difference", label="Difference (book - tax)", type="money"),
            Column(key="book_value", label="Closing book value", type="money"),
            Column(key="tax_value", label="Closing tax value (WDV)", type="money"),
            Column(key="value_difference", label="Difference (tax - book)", type="money"),
            Column(key="note", label="Note"),
        ],
        rows=rows,
        totals={
            "book_depreciation": money(total["book_dep"]),
            "tax_depreciation": money(total["tax_dep"]),
            "depreciation_difference": money(total["book_dep"] - total["tax_dep"]),
            "book_value": money(total["book_wdv"]),
            "tax_value": money(total["tax_wdv"]),
            "value_difference": money(total["tax_wdv"] - total["book_wdv"]),
        },
        notes=[
            f"Assessment year {ay_code} covers {from_date:%d-%m-%Y} to {to_date:%d-%m-%Y}. Book and tax are matched through "
            "the tax block set on each asset category.",
            "Book depreciation = depreciation entries posted in the year on the category's assets. Closing book value = cost "
            "less accumulated depreciation on assets still held at the end of the year.",
            "Tax depreciation = block depreciation plus additional depreciation from the Income-tax depreciation register; "
            "closing tax value = the block's closing written-down value.",
            "A positive 'tax - book' value difference means the tax value is higher, a deductible difference that can give "
            "rise to a deferred tax asset; a negative one points to a deferred tax liability. No tax rate is applied here, "
            "and a block's tax value covers the whole block, so it can include assets that are not on the asset register.",
        ],
    )
