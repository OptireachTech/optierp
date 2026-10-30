"""F10 Serial Number Tracking: every serial-numbered unit, where it is and its warranty."""

import uuid
from collections import defaultdict
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ValidationError
from app.models.stock import Item, SerialNo, Warehouse
from app.schemas.report_envelope import Column, ReportResult
from app.services.reports.registry import Param, register_report

_ROW_LIMIT = 1000


@register_report(
    id="serial-number-tracking",
    title="Serial Number Tracking",
    description="Every serial-numbered unit: the item, where it is held, its status and warranty, with the warranties that "
    "have expired or are about to.",
    category="Inventory",
    permission=("Stock Ledger Entry", "report"),
    params=(
        Param("as_of", "As on (for warranty)", "date"),
        Param("status", "Status", "str"),
        Param("warranty_days", "Warn when warranty ends within (days)", "int", default=60),
    ),
)
async def serial_number_tracking(
    db: AsyncSession, company_id: uuid.UUID, *, as_of: date | None = None, status: str | None = None, warranty_days: int = 60,
) -> ReportResult:
    as_of = as_of or date.today()
    if not 1 <= warranty_days <= 3650:
        raise ValidationError("warranty_days must be between 1 and 3650")
    stmt = (
        select(SerialNo, Item.item_code, Item.item_name, Warehouse.warehouse_name)
        .join(Item, Item.id == SerialNo.item_id)
        .outerjoin(Warehouse, Warehouse.id == SerialNo.warehouse_id)
        .where(SerialNo.company_id == company_id)
        .order_by(Item.item_code, SerialNo.serial_no)
    )
    if status:
        stmt = stmt.where(SerialNo.status == status)
    found = (await db.execute(stmt)).all()
    soon = as_of + timedelta(days=warranty_days)
    rows, by_status, expired, expiring = [], defaultdict(int), 0, 0
    for sn, code, name, warehouse in found:
        by_status[sn.status] += 1
        if sn.warranty_expiry is None:
            cover = "No warranty recorded"
        elif sn.warranty_expiry < as_of:
            cover, expired = "Warranty expired", expired + 1
        elif sn.warranty_expiry <= soon:
            cover, expiring = f"Expires within {warranty_days} days", expiring + 1
        else:
            cover = "In warranty"
        rows.append(
            {
                "serial_no": sn.serial_no, "item_code": code, "item_name": name, "warehouse": warehouse, "status": sn.status,
                "warranty_expiry": sn.warranty_expiry, "warranty": cover,
                "days_to_expiry": None if sn.warranty_expiry is None else (sn.warranty_expiry - as_of).days,
                "purchased_on": sn.purchase_voucher_type, "delivered": sn.delivery_voucher_id is not None,
            }
        )
    shown = rows[:_ROW_LIMIT]
    return ReportResult(
        id="serial-number-tracking",
        title="Serial Number Tracking",
        as_of=as_of,
        filters={"status": status, "warranty_days": warranty_days},
        columns=[
            Column(key="serial_no", label="Serial no."),
            Column(key="item_code", label="Code"),
            Column(key="item_name", label="Item"),
            Column(key="warehouse", label="Warehouse"),
            Column(key="status", label="Status"),
            Column(key="warranty_expiry", label="Warranty ends", type="date"),
            Column(key="days_to_expiry", label="Days to expiry", type="int"),
            Column(key="warranty", label="Warranty"),
            Column(key="purchased_on", label="Received by"),
            Column(key="delivered", label="Delivered"),
        ],
        rows=shown,
        totals={
            "serials": len(rows), "warranty_expired": expired, "warranty_expiring": expiring,
            **{f"status_{k.lower().replace(' ', '_')}": v for k, v in sorted(by_status.items())},
        },
        total_types={"serials": "int", "warranty_expired": "int", "warranty_expiring": "int",
                     **{f"status_{k.lower().replace(' ', '_')}": "int" for k in by_status}},
        notes=[
            "Every serial number recorded for items that are serial-tracked, with its current status and warehouse, and the "
            "warranty expiry date where one was entered. Filter by status to see only units in stock, delivered and so on.",
            "Only the current position is kept: each unit's earlier warehouses (its location history) are not recorded, and the "
            "customer a delivered unit went to is not shown here.",
            *([f"Showing the first {_ROW_LIMIT} of {len(rows)} serials; filter by status to narrow the list."] if len(rows) > _ROW_LIMIT else []),
        ],
    )
