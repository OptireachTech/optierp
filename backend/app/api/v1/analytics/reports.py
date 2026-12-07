"""Analytics report catalogue + runner (docs/REPORTS_IMPLEMENTATION_PLAN.md, Phase 0.2).

``GET /analytics/reports`` lists what the caller may run; ``GET /analytics/reports/{id}`` runs
one. Parameters come from the query string and are validated against the report's declared
``params``. Permission is per report, so a role that cannot see the ledgers cannot see a
report built on them.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError, PermissionDeniedError, ValidationError
from app.core.permissions import has_permission
from app.core.security import CurrentUser, get_current_user, get_tenant_db
from app.models.core import Company
from app.schemas.report_envelope import NotTrackedInfo, ReportCatalogue, ReportResult
from app.services import reports as _reports  # noqa: F401  (import registers the reports)
from app.services.reports import column_help, export, registry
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


async def _run(
    report_id: str, raw_params: dict[str, str], current_user: CurrentUser, db: AsyncSession
) -> ReportResult:
    """Check permission, validate the parameters and run one report (shared by the screen and the downloads)."""
    report = registry.get_report(report_id)
    if report is None:
        raise NotFoundError(f"Unknown report '{report_id}'")
    doctype, action = report.permission
    if not await has_permission(db, current_user, doctype, action):
        raise PermissionDeniedError(f"Insufficient permissions: requires '{action}' on {doctype}")
    params = registry.parse_params(report, raw_params)
    return column_help.attach(await report.fn(db, _company(current_user), **params))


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
    return await _run(report_id, dict(request.query_params), current_user, db)


@router.get(
    "/reports/{report_id}/export",
    summary="Download an analytics report as Excel or PDF",
    description="Same parameters and permission as running the report, plus format=xlsx|pdf (default xlsx). "
    "The file carries the title, period, headline figures, table, notes and a guide to every column. "
    "PDF needs the WeasyPrint engine and answers 501 where it is not installed.",
    response_class=Response,
)
async def export_report(
    report_id: str,
    request: Request,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> Response:
    raw = dict(request.query_params)
    fmt = raw.pop("format", "xlsx")
    if fmt not in export.FORMATS:
        raise ValidationError(f"format must be one of: {', '.join(export.FORMATS)}")
    if report_id in NOT_TRACKED:
        raise ValidationError("Nothing to download: OptiERP does not track this topic")
    result = await _run(report_id, raw, current_user, db)
    company = await db.get(Company, _company(current_user))
    name = company.company_name if company else ""
    body = export.to_xlsx(result, name) if fmt == "xlsx" else export.to_pdf(result, name)
    return Response(
        content=body,
        media_type=export.FORMATS[fmt],
        headers={"Content-Disposition": f'attachment; filename="{export.file_name(result, fmt)}"'},
    )
