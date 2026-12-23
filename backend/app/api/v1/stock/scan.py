"""Scan lookup — one endpoint a mobile barcode/QR scanner calls with whatever it read.

Matches, in order: an item's barcode, an item code, a serial number, a batch number.
A scan that matches nothing is an expected answer (``found: false``), not an error.
"""

import uuid
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ValidationError
from app.core.permissions import require_permission
from app.core.security import CurrentUser, get_tenant_db
from app.models.stock import Batch, Bin, Item, SerialNo
from app.services.stock_common import resolve_item_rate

router = APIRouter(prefix="/stock/scan", tags=["stock: scan"])


class ScanWarehouseStock(BaseModel):
    warehouse_id: uuid.UUID
    actual_qty: Decimal


class ScanItem(BaseModel):
    id: uuid.UUID
    item_code: str
    item_name: str
    uom: str
    barcode: str | None = None
    selling_rate: Decimal
    buying_rate: Decimal
    total_stock: Decimal
    stock_by_warehouse: list[ScanWarehouseStock]
    has_serial_no: bool = False
    has_batch_no: bool = False
    disabled: bool = False


class ScanSerial(BaseModel):
    serial_no: str
    status: str
    warehouse_id: uuid.UUID | None = None
    warranty_expiry: str | None = None


class ScanBatch(BaseModel):
    batch_no: str
    expiry_date: str | None = None


class ScanResult(BaseModel):
    code: str
    found: bool
    matched_on: Literal["barcode", "item_code", "serial_no", "batch_no"] | None = None
    item: ScanItem | None = None
    serial: ScanSerial | None = None
    batch: ScanBatch | None = None
    # More than one item carries the same barcode: the app asks the person to choose.
    other_matches: list[ScanItem] = []
    message: str | None = None


async def _scan_item(db: AsyncSession, item: Item) -> ScanItem:
    bins = (
        await db.execute(
            select(Bin.warehouse_id, Bin.actual_qty).where(Bin.item_id == item.id, Bin.actual_qty != 0)
        )
    ).all()
    selling, _ = await resolve_item_rate(db, item, buying=False)
    buying, _ = await resolve_item_rate(db, item, buying=True)
    return ScanItem(
        id=item.id, item_code=item.item_code, item_name=item.item_name, uom=item.stock_uom,
        barcode=item.barcode, selling_rate=selling, buying_rate=buying,
        total_stock=sum((b.actual_qty for b in bins), Decimal(0)),
        stock_by_warehouse=[ScanWarehouseStock(warehouse_id=b.warehouse_id, actual_qty=b.actual_qty) for b in bins],
        has_serial_no=bool(getattr(item, "has_serial_no", False)),
        has_batch_no=bool(getattr(item, "has_batch_no", False)),
        disabled=item.disabled,
    )


@router.get(
    "",
    response_model=ScanResult,
    summary="Look up an item by what a scanner read",
    description="Exact, case-insensitive match on item barcode, then item code, then serial "
    "number, then batch number. Returns the item with its rates and stock; a serial or batch "
    "match also returns that serial/batch. `found: false` when nothing matches.",
)
async def scan(
    current_user: Annotated[CurrentUser, Depends(require_permission("Item", "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
    code: Annotated[str, Query(min_length=1, max_length=140)],
    include_disabled: bool = False,
) -> ScanResult:
    if current_user.company_id is None:
        raise ValidationError("An active company is required")
    code = code.strip()
    cid = current_user.company_id

    def items_where(*conds):
        stmt = select(Item).where(Item.company_id == cid, *conds).order_by(Item.item_code)
        if not include_disabled:
            stmt = stmt.where(Item.disabled.is_(False))
        return stmt

    for matched_on, cond in (
        ("barcode", func.lower(Item.barcode) == code.lower()),
        ("item_code", func.lower(Item.item_code) == code.lower()),
    ):
        found = list((await db.execute(items_where(cond))).scalars())
        if found:
            first, *rest = found
            return ScanResult(
                code=code, found=True, matched_on=matched_on, item=await _scan_item(db, first),
                other_matches=[await _scan_item(db, i) for i in rest],
            )

    sn = await db.scalar(
        select(SerialNo).where(SerialNo.company_id == cid, func.lower(SerialNo.serial_no) == code.lower())
    )
    if sn is not None and sn.item is not None:
        return ScanResult(
            code=code, found=True, matched_on="serial_no", item=await _scan_item(db, sn.item),
            serial=ScanSerial(
                serial_no=sn.serial_no, status=sn.status, warehouse_id=sn.warehouse_id,
                warranty_expiry=sn.warranty_expiry.isoformat() if sn.warranty_expiry else None,
            ),
        )

    batches = list(
        (
            await db.execute(
                select(Batch).where(
                    Batch.company_id == cid, func.lower(Batch.batch_no) == code.lower(),
                    Batch.disabled.is_(False),
                )
            )
        ).scalars()
    )
    if batches:
        first, *rest = batches
        return ScanResult(
            code=code, found=True, matched_on="batch_no", item=await _scan_item(db, first.item),
            batch=ScanBatch(
                batch_no=first.batch_no, expiry_date=first.expiry_date.isoformat() if first.expiry_date else None
            ),
            other_matches=[await _scan_item(db, b.item) for b in rest],
        )

    return ScanResult(code=code, found=False, message=f"Nothing matches '{code}'")
