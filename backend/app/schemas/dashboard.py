"""Home-screen dashboard cards (GET /dashboard)."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class DashboardPeriod(BaseModel):
    """The window the flow cards (sales, purchases, profit) sum over, and the window they are
    compared with. Balance cards (cash, receivables, …) are as at today whatever the period."""

    model_config = ConfigDict(populate_by_name=True)

    from_date: date = Field(alias="from")
    to_date: date = Field(alias="to")
    previous_from: date
    previous_to: date


class DashboardCard(BaseModel):
    key: str
    label: str
    value: Decimal | None
    previous_value: Decimal | None = None
    change_pct: Decimal | None = None
    format: Literal["money", "count", "percent"]
    unit: str
    # Card-specific extras: ageing buckets, overdue, next due dates, … (see docs/DASHBOARD_API.md).
    detail: dict[str, Any] = Field(default_factory=dict)


class DashboardOut(BaseModel):
    period_name: Literal["today", "month", "fy"]
    period: DashboardPeriod
    compare: bool
    as_of: datetime  # when the oldest card in this response was computed (cache time)
    cards: list[DashboardCard]
