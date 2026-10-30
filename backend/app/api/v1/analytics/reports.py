"""Analytics report catalogue + runner (docs/REPORTS_IMPLEMENTATION_PLAN.md, Phase 0.2).

``GET /analytics/reports`` lists what the caller may run; ``GET /analytics/reports/{id}`` runs
one. Parameters come from the query string and are validated against the report's declared
``params``. Permission is per report, so a role that cannot see the ledgers cannot see a
report built on them.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError, PermissionDeniedError, ValidationError
from app.core.permissions import has_permission
from app.core.security import CurrentUser, get_current_user, get_tenant_db
from app.schemas.report_envelope import NotTrackedInfo, ReportCatalogue, ReportResult
from app.services import reports as _reports  # noqa: F401  (import registers the reports)
from app.services.reports import column_help, registry
from app.services.reports.gaps import NOT_TRACKED, not_tracked_result

router = APIRouter(prefix="/analytics", tags=["analytics: reports"])


def _company(current_user: CurrentUser) -> uuid.UUID:
    if current_user.company_id is None:
        raise ValidationError("An active company is required")
    return current_user.company_id


@router.get(
    "/reports",
    response_model=ReportCatalogue,
    summary="Report catalogue",
    description="Every analytics report the caller may run, with its parameters, plus the "
    "topics OptiERP does not track.",
)
async def list_reports(
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> ReportCatalogue:
    visible = [
        r.info()
        for r in registry.all_reports()
        if await has_permission(db, current_user, *r.permission)
    ]
    return ReportCatalogue(
        reports=visible,
        not_tracked=[
            NotTrackedInfo(id=t.id, title=t.title, reason=t.reason) for t in NOT_TRACKED.values()
        ],
    )


@router.get(
    "/reports/{report_id}",
    response_model=ReportResult,
    summary="Run an analytics report",
    description="Parameters are query-string values; see the catalogue for each report's names "
    "and types. Unknown parameters are rejected.",
)
async def run_report(
    report_id: str,
    request: Request,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> ReportResult:
    if report_id in NOT_TRACKED:
        return not_tracked_result(NOT_TRACKED[report_id])
    report = registry.get_report(report_id)
    if report is None:
        raise NotFoundError(f"Unknown report '{report_id}'")
    doctype, action = report.permission
    if not await has_permission(db, current_user, doctype, action):
        raise PermissionDeniedError(f"Insufficient permissions: requires '{action}' on {doctype}")
    params = registry.parse_params(report, dict(request.query_params))
    return column_help.attach(await report.fn(db, _company(current_user), **params))
