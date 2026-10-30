"""The report catalogue: what analytics reports exist, what they take, who may run them.

A report registers itself with ``@register_report``. The HTTP layer and the screen read this
list, and so will the AI analyst — it picks a report and fills ``params``; it never writes
SQL. Permission is checked per report with the same ``has_permission`` the rest of the API
uses, so tenant isolation and role rules apply exactly as they do for the UI.
"""

import uuid
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from app.core.exceptions import ValidationError
from app.schemas.report_envelope import ParamInfo, ParamType, ReportInfo, ReportResult

ReportFn = Callable[..., Awaitable[ReportResult]]


@dataclass(frozen=True)
class Param:
    name: str
    label: str
    type: ParamType
    required: bool = False
    default: Any = None
    choices: tuple[str, ...] | None = None

    def info(self) -> ParamInfo:
        return ParamInfo(
            name=self.name,
            label=self.label,
            type=self.type,
            required=self.required,
            default=self.default,
            choices=list(self.choices) if self.choices else None,
        )


@dataclass(frozen=True)
class ReportDef:
    id: str
    title: str
    description: str
    category: str
    permission: tuple[str, str]  # (DocType, action) — action is normally "report"
    fn: ReportFn
    params: tuple[Param, ...] = field(default_factory=tuple)

    def info(self) -> ReportInfo:
        return ReportInfo(
            id=self.id,
            title=self.title,
            description=self.description,
            category=self.category,
            params=[p.info() for p in self.params],
        )


_REGISTRY: dict[str, ReportDef] = {}


def register_report(
    *,
    id: str,
    title: str,
    description: str,
    category: str,
    permission: tuple[str, str],
    params: tuple[Param, ...] = (),
) -> Callable[[ReportFn], ReportFn]:
    def decorator(fn: ReportFn) -> ReportFn:
        if id in _REGISTRY:
            raise RuntimeError(f"Report id {id!r} is registered twice")
        _REGISTRY[id] = ReportDef(
            id=id, title=title, description=description, category=category,
            permission=permission, fn=fn, params=params,
        )
        return fn

    return decorator


# The order the menu shows categories in: the owner's questions first, specialist books last.
# A category not listed here sorts after these, alphabetically.
CATEGORY_ORDER = (
    "Executive",
    "Sales & customers",
    "Purchasing & suppliers",
    "Cash & liquidity",
    "Profitability",
    "Inventory",
    "Statutory",
    "Accounts",
)


def _category_rank(category: str) -> tuple[int, str]:
    return (CATEGORY_ORDER.index(category) if category in CATEGORY_ORDER else len(CATEGORY_ORDER), category)


# Reports that lead their category, in this order (the screen opens on the first report of the first category).
PINNED_FIRST = ("daily-flash", "owner-kpi-scorecard", "business-health-score", "exceptions-alerts")


def _pin_rank(report_id: str) -> int:
    return PINNED_FIRST.index(report_id) if report_id in PINNED_FIRST else len(PINNED_FIRST)


def all_reports() -> list[ReportDef]:
    return sorted(_REGISTRY.values(), key=lambda r: (_category_rank(r.category), _pin_rank(r.id), r.title))


def get_report(report_id: str) -> ReportDef | None:
    return _REGISTRY.get(report_id)


_TRUE = {"true", "1", "yes", "on"}
_FALSE = {"false", "0", "no", "off"}


def _coerce(param: Param, raw: str) -> Any:
    try:
        if param.type == "date":
            return date.fromisoformat(raw)
        if param.type == "int":
            return int(raw)
        if param.type == "uuid":
            return uuid.UUID(raw)
        if param.type == "decimal":
            return Decimal(raw)
        if param.type == "bool":
            lowered = raw.strip().lower()
            if lowered in _TRUE:
                return True
            if lowered in _FALSE:
                return False
            raise ValueError(raw)
    except (ValueError, InvalidOperation):
        raise ValidationError(f"Parameter '{param.name}' must be a valid {param.type}") from None
    if param.choices and raw not in param.choices:
        raise ValidationError(
            f"Parameter '{param.name}' must be one of: {', '.join(param.choices)}"
        )
    return raw


def parse_params(report: ReportDef, raw: Mapping[str, str]) -> dict[str, Any]:
    """Turn query-string values into typed keyword arguments.

    Unknown names are rejected rather than ignored: a typo such as ``form_date`` would
    otherwise silently run the report over the wrong window."""
    known = {p.name for p in report.params}
    unknown = sorted(set(raw) - known)
    if unknown:
        raise ValidationError(
            f"Unknown parameter(s) for '{report.id}': {', '.join(unknown)}"
        )
    out: dict[str, Any] = {}
    for p in report.params:
        value = raw.get(p.name)
        if value is None or value == "":
            if p.required:
                raise ValidationError(f"Parameter '{p.name}' is required")
            out[p.name] = p.default
        else:
            out[p.name] = _coerce(p, value)
    return out
