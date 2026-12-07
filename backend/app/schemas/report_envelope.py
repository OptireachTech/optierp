"""The one shape every analytics report answers in.

A single renderer, exporter and AI tool-wrapper can then handle all of them
(docs/REPORTS_IMPLEMENTATION_PLAN.md, Phase 0.1). Existing reports keep their own schemas.
"""

from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, Field

ColumnType = Literal["text", "money", "percent", "qty", "int", "date"]
ParamType = Literal["date", "int", "str", "uuid", "bool", "decimal"]


class Column(BaseModel):
    key: str
    label: str
    type: ColumnType = "text"
    # When set, each row names its own format in this field (e.g. "money" or "int"), for
    # tables that mix amounts and counts in one column. ``type`` is the fallback.
    type_key: str | None = None
    # Plain-language explanation shown behind the column's info icon. Filled in from
    # services/reports/column_help.py when the report is run.
    help: str | None = None


class DrillLink(BaseModel):
    """Where a figure can be opened. ``id_key`` names the row column holding the
    document id; ``params`` are fixed extras (e.g. a report filter)."""

    label: str
    doctype: str | None = None
    report_id: str | None = None
    id_key: str | None = None
    params: dict[str, str] = Field(default_factory=dict)


class ChartHint(BaseModel):
    """Optional hint for the screen; the data itself stays in ``rows``."""

    kind: Literal["bar", "line", "pie"]
    x: str
    y: list[str]


class ReportResult(BaseModel):
    id: str
    title: str
    # "not_tracked": the question is about data OptiERP does not record (see gaps.py);
    # the reason is in ``notes`` and ``rows`` is empty.
    status: Literal["ok", "not_tracked"] = "ok"
    as_of: date | None = None
    from_date: date | None = None
    to_date: date | None = None
    filters: dict[str, Any] = Field(default_factory=dict)
    columns: list[Column] = Field(default_factory=list)
    rows: list[dict[str, Any]] = Field(default_factory=list)
    # Named headline figures. Format: ``total_types`` if given, else the column with the same
    # key, else a plain number for JSON numbers (counts) and money for decimal strings.
    totals: dict[str, Any] = Field(default_factory=dict)
    # Optional explicit format per total (e.g. {"top_1_share": "percent"}); wins over the column rule.
    total_types: dict[str, ColumnType] = Field(default_factory=dict)
    # Formula text and any simplification the numbers rely on — shown to the user and
    # quotable by the assistant.
    notes: list[str] = Field(default_factory=list)
    drill: list[DrillLink] = Field(default_factory=list)
    chart: ChartHint | None = None


class ParamInfo(BaseModel):
    name: str
    label: str
    type: ParamType
    required: bool = False
    default: Any = None
    choices: list[str] | None = None


class ReportInfo(BaseModel):
    """One catalogue entry — what the report menu and the future AI tool list read."""

    id: str
    title: str
    description: str
    category: str
    params: list[ParamInfo]


class NotTrackedInfo(BaseModel):
    id: str
    title: str
    reason: str


class ReportCatalogue(BaseModel):
    reports: list[ReportInfo]
    not_tracked: list[NotTrackedInfo]
