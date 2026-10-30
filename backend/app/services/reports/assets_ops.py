"""Asset reports: H3 Assets by Location / Custodian and H4 Maintenance Cost per Asset."""

import uuid
from collections import defaultdict
from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.exceptions import ValidationError
from app.models.assets import Asset, AssetCategory, AssetMaintenance, Location
from app.models.base import DOCSTATUS_SUBMITTED
from app.schemas.report_envelope import ChartHint, Column, DrillLink, ReportResult
from app.services.reports import common
from app.services.reports.assets import _DISPOSED, _accumulated, _acquired
from app.services.reports.common import ZERO, money
from app.services.reports.registry import Param, register_report


def _round(value: Decimal | None) -> Decimal | None:
    return None if value is None else money(value)


# --- H3 Assets by Location / Custodian -------------------------------------------------------


@register_report(
    id="assets-by-location",
    title="Assets by Location / Custodian",
    description="The book value of fixed assets by the location they sit in, the person holding them or their category — "
    "a starting list for physical verification.",
    category="Accounts",
    permission=("Asset", "report"),
    params=(
        Param("as_of", "As on", "date"),
        Param("group_by", "Group by", "str", default="location", choices=("location", "custodian", "category")),
    ),
)
async def assets_by_location(
    db: AsyncSession, company_id: uuid.UUID, *, as_of: date | None = None, group_by: str = "location"
) -> ReportResult:
    as_of = as_of or date.today()
    if group_by not in ("location", "custodian", "category"):
        raise ValidationError("group_by must be one of: location, custodian, category")
    assets = (
        await db.execute(
            select(Asset).options(selectinload(Asset.schedule)).where(Asset.company_id == company_id, Asset.docstatus == DOCSTATUS_SUBMITTED)
        )
    ).scalars().all()
    places = {loc.id: loc.location_name for loc in (await db.execute(select(Location).where(Location.company_id == company_id))).scalars()}
    groups: dict[str, dict] = defaultdict(lambda: {"assets": 0, "gross": ZERO, "accumulated": ZERO, "names": []})
    for a in assets:
        disposed = a.disposal_date if a.status in _DISPOSED else None
        if _acquired(a) > as_of or (disposed is not None and disposed <= as_of):
            continue  # not bought yet, or already gone
        key = {
            "location": places.get(a.location_id, "(No location)") if a.location_id else "(No location)",
            "custodian": a.custodian or "(No custodian)",
            "category": a.category_name or "(No category)",
        }[group_by]
        g = groups[key]
        g["assets"] += 1
        g["gross"] += a.gross_purchase_amount
        g["accumulated"] += _accumulated(a, as_of)
        g["names"].append(a.asset_name)
    total_net = sum((g["gross"] - g["accumulated"] for g in groups.values()), ZERO)
    rows = [
        {
            "name": name, "assets": g["assets"], "gross_cost": money(g["gross"]), "accumulated_depreciation": money(g["accumulated"]),
            "net_book_value": money(g["gross"] - g["accumulated"]),
            "share_pct": _round(common.pct(g["gross"] - g["accumulated"], total_net)),
            "assets_listed": ", ".join(sorted(g["names"])[:6]) + (" …" if len(g["names"]) > 6 else ""),
        }
        for name, g in groups.items()
    ]
    rows.sort(key=lambda r: (-r["net_book_value"], r["name"]))
    label = {"location": "Location", "custodian": "Custodian", "category": "Category"}[group_by]
    return ReportResult(
        id="assets-by-location",
        title="Assets by Location / Custodian",
        as_of=as_of,
        filters={"group_by": group_by},
        columns=[
            Column(key="name", label=label),
            Column(key="assets", label="Assets", type="int"),
            Column(key="gross_cost", label="Cost", type="money"),
            Column(key="accumulated_depreciation", label="Accumulated depreciation", type="money"),
            Column(key="net_book_value", label="Net book value", type="money"),
            Column(key="share_pct", label="Share of net book value", type="percent"),
            Column(key="assets_listed", label="Assets (first six)"),
        ],
        rows=rows,
        totals={"assets": sum(g["assets"] for g in groups.values()), "groups": len(rows),
                "gross_cost": money(sum((g["gross"] for g in groups.values()), ZERO)), "net_book_value": money(total_net),
                "without_location": sum(g["assets"] for k, g in groups.items() if k == "(No location)")},
        total_types={"assets": "int", "groups": "int", "without_location": "int"},
        notes=[
            "Submitted assets held on the date: bought on or before it and not sold or scrapped by it. Net book value = cost less "
            "accumulated depreciation posted up to the date (the same basis as the Fixed Asset Register).",
            "Location comes from the asset's location field and custodian from its free-text custodian field; assets with none "
            "are grouped separately, which is worth fixing before a physical verification. Moves recorded as asset movements "
            "update the location.",
        ],
        chart=ChartHint(kind="bar", x="name", y=["net_book_value"]),
    )


# --- H4 Maintenance Cost per Asset -----------------------------------------------------------


@register_report(
    id="asset-maintenance-cost",
    title="Maintenance Cost per Asset",
    description="What has been spent maintaining each asset in the period against its cost, split into repairs and "
    "planned upkeep, to spot assets that cost more to keep than they are worth.",
    category="Accounts",
    permission=("Asset", "report"),
    params=(
        Param("from_date", "From", "date"),
        Param("to_date", "To", "date"),
        Param("top_n", "Show top", "int", default=50),
    ),
)
async def asset_maintenance_cost(
    db: AsyncSession, company_id: uuid.UUID, *, from_date: date | None = None, to_date: date | None = None, top_n: int = 50,
) -> ReportResult:
    to_date = to_date or date.today()
    from_date = from_date or common.indian_fy(to_date).from_date
    if from_date > to_date:
        raise ValidationError("from_date must be on or before to_date")
    if top_n < 1:
        raise ValidationError("top_n must be at least 1")
    found = (
        await db.execute(
            select(AssetMaintenance.asset_id, AssetMaintenance.maintenance_type, func.coalesce(func.sum(AssetMaintenance.cost), 0),
                   func.count(), func.max(AssetMaintenance.maintenance_date))
            .where(AssetMaintenance.company_id == company_id, AssetMaintenance.status != "Cancelled",
                   AssetMaintenance.maintenance_date >= from_date, AssetMaintenance.maintenance_date <= to_date)
            .group_by(AssetMaintenance.asset_id, AssetMaintenance.maintenance_type)
        )
    ).all()
    by_asset: dict[uuid.UUID, dict] = defaultdict(lambda: {"repair": ZERO, "planned": ZERO, "events": 0, "repairs": 0, "last": None})
    for asset_id, kind, cost, n, last in found:
        g = by_asset[asset_id]
        cost = Decimal(cost)
        if kind == "Repair":
            g["repair"] += cost
            g["repairs"] += n
        else:
            g["planned"] += cost
        g["events"] += n
        g["last"] = max(filter(None, (g["last"], last)))
    assets = {
        a.id: a
        for a in (
            await db.execute(select(Asset).where(Asset.company_id == company_id, Asset.id.in_(list(by_asset))))
        ).scalars()
    } if by_asset else {}
    categories = {c.id: c.category_name for c in (await db.execute(select(AssetCategory).where(AssetCategory.company_id == company_id))).scalars()}
    rows = []
    for asset_id, g in by_asset.items():
        a = assets.get(asset_id)
        if a is None:
            continue
        total = g["repair"] + g["planned"]
        rows.append(
            {
                "asset_id": str(asset_id), "asset_no": a.name, "asset_name": a.asset_name,
                "category": categories.get(a.asset_category_id), "gross_cost": money(a.gross_purchase_amount),
                "events": g["events"], "repairs": g["repairs"], "repair_cost": money(g["repair"]),
                "planned_cost": money(g["planned"]), "total_cost": money(total),
                "cost_pct_of_asset": _round(common.pct(total, a.gross_purchase_amount)), "last_maintenance": g["last"],
            }
        )
    rows.sort(key=lambda r: (-r["total_cost"], r["asset_no"]))
    total_cost = sum((r["total_cost"] for r in rows), ZERO)
    return ReportResult(
        id="asset-maintenance-cost",
        title="Maintenance Cost per Asset",
        from_date=from_date,
        to_date=to_date,
        filters={"top_n": top_n},
        columns=[
            Column(key="asset_no", label="Asset"),
            Column(key="asset_name", label="Name"),
            Column(key="category", label="Category"),
            Column(key="gross_cost", label="Cost of asset", type="money"),
            Column(key="events", label="Maintenance jobs", type="int"),
            Column(key="repairs", label="Repairs", type="int"),
            Column(key="repair_cost", label="Repair cost", type="money"),
            Column(key="planned_cost", label="Planned upkeep cost", type="money"),
            Column(key="total_cost", label="Total maintenance cost", type="money"),
            Column(key="cost_pct_of_asset", label="% of asset cost", type="percent"),
            Column(key="last_maintenance", label="Last maintained", type="date"),
        ],
        rows=rows[:top_n],
        totals={"assets_maintained": len(rows), "total_cost": money(total_cost),
                "repair_cost": money(sum((r["repair_cost"] for r in rows), ZERO)),
                "planned_cost": money(sum((r["planned_cost"] for r in rows), ZERO))},
        total_types={"assets_maintained": "int"},
        notes=[
            "Maintenance records dated in the period that are not cancelled; repairs are those of type Repair, planned upkeep is "
            "everything else (preventive, calibration, inspection, other). Cost is as entered on each record.",
            "% of asset cost = total maintenance cost in the period ÷ the asset's purchase cost; a high figure year after year "
            "suggests replacing the asset. Machine downtime is not recorded, so it cannot be compared.",
            *([f"Showing the top {top_n} of {len(rows)} assets by maintenance cost."] if len(rows) > top_n else []),
        ],
        drill=[DrillLink(label="Asset", doctype="Asset", id_key="asset_id")],
        chart=ChartHint(kind="bar", x="asset_name", y=["repair_cost", "planned_cost"]),
    )
