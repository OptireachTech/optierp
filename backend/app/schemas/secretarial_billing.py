"""Time and fees for a practice (workbench plan 3.3)."""

import uuid
from datetime import date
from decimal import Decimal

from pydantic import BaseModel, Field

_FY = r"^\d{4}-\d{2}$"
_SAC = r"^\d{4,8}$"


class TimeEntryIn(BaseModel):
    worked_on: date
    minutes: int = Field(gt=0, le=24 * 60)
    note: str | None = Field(default=None, max_length=2000)
    billable: bool = True


class FeeRateIn(BaseModel):
    task_type: str = Field(min_length=1, max_length=60)
    description: str = Field(min_length=1, max_length=300)
    amount: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    item_id: uuid.UUID | None = None


class FeeIn(BaseModel):
    entity_id: uuid.UUID
    task_id: uuid.UUID | None = None
    description: str | None = Field(default=None, max_length=300)
    amount: Decimal | None = Field(default=None, gt=0, max_digits=14, decimal_places=2)
    item_id: uuid.UUID | None = None
    sac_code: str | None = Field(default=None, pattern=_SAC)
    customer_id: uuid.UUID | None = None
    fy: str | None = Field(default=None, pattern=_FY)
    notes: str | None = Field(default=None, max_length=2000)


class FeeUpdateIn(BaseModel):
    description: str | None = Field(default=None, min_length=1, max_length=300)
    amount: Decimal | None = Field(default=None, gt=0, max_digits=14, decimal_places=2)
    item_id: uuid.UUID | None = None
    sac_code: str | None = Field(default=None, pattern=_SAC)
    customer_id: uuid.UUID | None = None
    fy: str | None = Field(default=None, pattern=_FY)
    notes: str | None = Field(default=None, max_length=2000)


class FeeInvoiceIn(BaseModel):
    fee_ids: list[uuid.UUID] = Field(min_length=1, max_length=100)
    posting_date: date
    due_date: date | None = None
    tax_template_id: uuid.UUID | None = None
