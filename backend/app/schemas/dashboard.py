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


class DashboardSeriesPoint(BaseModel):
    month: str  # "2026-04"
    label: str  # "Apr 26"
    value: Decimal


class DashboardSeries(BaseModel):
    """Twelve monthly points, oldest first, for a chart on the card."""

    # last_12_months: this month (to date) is the last point.
    # next_12_months: this month is the first point (the compliance calendar looks ahead).
    basis: Literal["last_12_months", "next_12_months"]
    format: Literal["money", "count", "percent"]
    points: list[DashboardSeriesPoint]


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
    # Added 2026-12-29 (docs/ROLE_DASHBOARD_PLAN.md), all optional for older clients:
    section: str = "money"  # one of DashboardOut.sections[].key
    tone: Literal["good", "neutral", "warning", "critical"] = "neutral"  # red / amber / green, decided here
    summary: str | None = None  # one line to show under the number, ready to display
    report: str | None = None  # analytics report id listing the rows behind the card
    series: DashboardSeries | None = None


class DashboardPersona(BaseModel):
    """Which job's Home this is. The app should not work it out from role names."""

    key: str  # owner | practice | accounts | compliance | sales | purchase | manufacturing | stock | viewer | custom
    label: str
    profile: str | None = None  # the Team preset key (store_keeper, accountant, …), "custom", or null
    profile_label: str | None = None
    all: list[str] = Field(default_factory=list)  # every persona this person's roles give, primary first
    roles: list[str] = Field(default_factory=list)  # the roles held in the active company


class DashboardSection(BaseModel):
    key: str
    label: str


class DashboardOut(BaseModel):
    period_name: Literal["today", "month", "fy"]
    period: DashboardPeriod
    compare: bool
    as_of: datetime  # when the oldest card in this response was computed (cache time)
    cards: list[DashboardCard]
    persona: DashboardPersona | None = None
    view: Literal["persona", "all"] = "persona"
    sections: list[DashboardSection] = Field(default_factory=list)  # display order of the cards' sections
