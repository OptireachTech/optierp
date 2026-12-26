"""The compliance calendar, and the review workflow that gates what feeds it."""

import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import require_permission
from app.core.security import CurrentUser, get_tenant_db
from app.schemas.common import ListResponse
from app.schemas.secretarial import (
    ComplianceItemListItem,
    ComplianceItemUpdate,
    ComplianceRuleResponse,
    ComplianceRuleReviewIn,
    GenerateCalendarIn,
    GenerateCalendarResult,
)
from app.services.secretarial import compliance as service
from app.services.secretarial import content as content_service
from app.services.secretarial import events as events_service
from app.services.secretarial import filing_pack
from app.services.secretarial import review_sheet as review_sheet_service
from app.services.secretarial.common import get_entity

router = APIRouter(prefix="/secretarial/compliance", tags=["secretarial: compliance"])

ITEM_DOCTYPE = "Secretarial Compliance Item"
RULE_DOCTYPE = "Secretarial Compliance Rule"


@router.get(
    "/rules",
    response_model=list[ComplianceRuleResponse],
    summary="The compliance rule catalogue",
    description=(
        "Includes unpublished drafts by default so the legal-content workstream can see "
        "its own backlog. Only `published` rules ever generate calendar rows."
    ),
)
async def list_rules(
    current_user: Annotated[CurrentUser, Depends(require_permission(RULE_DOCTYPE, "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
    review_status: str | None = None,
    include_unpublished: bool = True,
) -> list[ComplianceRuleResponse]:
    assert current_user.company_id is not None
    rules = await content_service.list_rules(
        db,
        current_user.company_id,
        review_status=review_status,
        include_unpublished=include_unpublished,
    )
    return [ComplianceRuleResponse.model_validate(r) for r in rules]


@router.get(
    "/rules/review-status",
    summary="How much statutory content is signed off",
    description="Counts by review state. Surfaced so 'the engine works' is never read as "
    "'the module is ready'.",
)
async def review_status(
    current_user: Annotated[CurrentUser, Depends(require_permission(RULE_DOCTYPE, "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> dict[str, int]:
    assert current_user.company_id is not None
    return await content_service.review_status_counts(db, current_user.company_id)


@router.post(
    "/rules/{rule_id}/review",
    response_model=ComplianceRuleResponse,
    summary="Advance a rule through the review workflow",
    description=(
        "draft → reviewed → approved → published. Publishing requires the reviewer's name "
        "and the date they reviewed it: statutory wording is never published anonymously, "
        "and the database enforces the same rule."
    ),
)
async def review_rule(
    rule_id: uuid.UUID,
    payload: ComplianceRuleReviewIn,
    current_user: Annotated[CurrentUser, Depends(require_permission(RULE_DOCTYPE, "submit"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> ComplianceRuleResponse:
    return ComplianceRuleResponse.model_validate(
        await content_service.review_rule(db, rule_id, payload, current_user)
    )


@router.post(
    "/generate",
    response_model=GenerateCalendarResult,
    summary="Generate the calendar for a financial year",
    description=(
        "Safe to re-run. Inserts rows that do not exist and corrects due dates on rows "
        "nobody has started; never overwrites a status, assignee or SRN."
    ),
)
async def generate(
    payload: GenerateCalendarIn,
    current_user: Annotated[CurrentUser, Depends(require_permission(ITEM_DOCTYPE, "create"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> GenerateCalendarResult:
    return await service.generate_calendar(db, payload, current_user)


@router.get(
    "/items",
    response_model=ListResponse[ComplianceItemListItem],
    summary="Calendar rows",
)
async def list_items(
    current_user: Annotated[CurrentUser, Depends(require_permission(ITEM_DOCTYPE, "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
    entity_id: uuid.UUID | None = None,
    fy: str | None = None,
    status: str | None = None,
    open_only: bool = False,
    due_before: date | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 100,
) -> ListResponse[ComplianceItemListItem]:
    assert current_user.company_id is not None
    rows, total = await service.list_items(
        db,
        current_user.company_id,
        entity_id=entity_id,
        fy=fy,
        status=status,
        open_only=open_only,
        due_before=due_before,
        page=page,
        page_size=page_size,
    )
    today = date.today()
    items = []
    for item, entity_name in rows:
        out = ComplianceItemListItem.model_validate(item)
        out.entity_name = entity_name
        out.days_to_due = (item.due_on - today).days
        items.append(out)
    return ListResponse(items=items, total=total, page=page, page_size=page_size)


@router.get("/summary", summary="Calendar counts by status")
async def summary(
    current_user: Annotated[CurrentUser, Depends(require_permission(ITEM_DOCTYPE, "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
    entity_id: uuid.UUID | None = None,
) -> dict[str, int]:
    assert current_user.company_id is not None
    return await service.summary(db, current_user.company_id, entity_id=entity_id)


@router.get(
    "/reminders",
    summary="Reminder lead times, recipient, what is coming and what was sent",
    description=(
        "Read-only view of the nightly reminder job for one company: the lead times in force "
        "(set under Secretarial settings), the address that is told, the open obligations "
        "with the date of their next reminder, and the recent send history."
    ),
)
async def reminders(
    entity_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(require_permission(ITEM_DOCTYPE, "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> dict:
    assert current_user.company_id is not None
    return await service.reminder_overview(db, current_user.company_id, entity_id)


@router.patch(
    "/items/{item_id}",
    response_model=ComplianceItemListItem,
    summary="Update a calendar row",
    description="Waiving an obligation requires a reason, both here and in a DB check "
    "constraint — a waiver with no explanation is worse than an overdue row.",
)
async def update_item(
    item_id: uuid.UUID,
    payload: ComplianceItemUpdate,
    current_user: Annotated[CurrentUser, Depends(require_permission(ITEM_DOCTYPE, "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> ComplianceItemListItem:
    item = await service.update_item(db, item_id, payload, current_user)
    out = ComplianceItemListItem.model_validate(item)
    out.days_to_due = (item.due_on - date.today()).days
    return out


@router.post(
    "/refresh-statuses",
    summary="Roll upcoming → due → overdue",
    description="Runs nightly; exposed here so the transition is testable without waiting "
    "for the clock.",
)
async def refresh_statuses(
    current_user: Annotated[CurrentUser, Depends(require_permission(ITEM_DOCTYPE, "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> dict[str, int]:
    assert current_user.company_id is not None
    changed = await service.refresh_statuses(db, current_user.company_id)
    return {"updated": changed}


class EventItemIn(BaseModel):
    entity_id: uuid.UUID
    rule_code: str = Field(max_length=40)
    event_on: date
    detail: str | None = Field(default=None, max_length=140)


@router.get(
    "/event-rules",
    summary="The obligations that fall due because something happened",
    description="DIR-12, INC-22, MGT-14, CHG-1/4, SH-7, BEN-2, ADT-1, INC-28 and the first board "
    "meeting: each with the statutory window and the section that sets it.",
)
async def event_rules(
    current_user: Annotated[CurrentUser, Depends(require_permission(ITEM_DOCTYPE, "read"))],
) -> list[dict[str, object]]:
    return [
        {"code": code, "event": spec.label, "days": spec.days, "months": spec.months, "section": spec.section}
        for code, spec in events_service.EVENT_RULES.items()
    ]


@router.post(
    "/event-items",
    response_model=ComplianceItemListItem,
    status_code=201,
    summary="Put an event-driven filing on the calendar",
    description=(
        "For an event the system cannot see for itself - a special resolution that must be filed "
        "(MGT-14), an order of the Tribunal (INC-28). Appointments, office changes, charges, "
        "beneficial-owner declarations and auditor appointments raise theirs automatically. "
        "Refused with the reason if the rule is unpublished or does not apply to this company."
    ),
)
async def create_event_item(
    payload: EventItemIn,
    current_user: Annotated[CurrentUser, Depends(require_permission(ITEM_DOCTYPE, "create"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> ComplianceItemListItem:
    assert current_user.company_id is not None
    entity = await get_entity(db, payload.entity_id, current_user.company_id)
    item = await events_service.raise_event_item(
        db, current_user, entity, payload.rule_code, event_on=payload.event_on,
        source_id=None, detail=payload.detail, strict=True,
    )
    assert item is not None
    await db.commit()
    out = ComplianceItemListItem.model_validate(item)
    out.days_to_due = (item.due_on - date.today()).days
    return out


@router.get(
    "/items/{item_id}/filing-pack",
    summary="Everything to hand when filing this on the MCA portal",
    description=(
        "The company's details, the people who sign, the authority behind the filing, the "
        "attachments the form asks for, and what is still missing - in the order the portal "
        "asks. Nothing is submitted; the filer signs and pays on the portal."
    ),
)
async def item_filing_pack(
    item_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(require_permission(ITEM_DOCTYPE, "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> dict[str, object]:
    assert current_user.company_id is not None
    return await filing_pack.build_for_item(db, item_id, current_user.company_id)


# --- Annual filing review sheet ------------------------------------------------------


@router.get(
    "/review-sheet",
    summary="The annual filing review sheet",
    description=(
        "One financial year of one entity's facts - company, directors, auditors, members, "
        "capital movements, charges, meetings held, deadlines and the year's events - in one "
        "place, with a list of what looks wrong. Read from the registers, never stored, so it "
        "cannot disagree with them."
    ),
)
async def review_sheet(
    entity_id: uuid.UUID,
    fy: Annotated[str, Query(pattern=r"^\d{4}-\d{2}$")],
    current_user: Annotated[CurrentUser, Depends(require_permission(ITEM_DOCTYPE, "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> dict[str, object]:
    assert current_user.company_id is not None
    return await review_sheet_service.build(db, entity_id, current_user.company_id, fy)


@router.get(
    "/review-sheet/download",
    summary="Download the review sheet as Word or PDF",
)
async def review_sheet_download(
    entity_id: uuid.UUID,
    fy: Annotated[str, Query(pattern=r"^\d{4}-\d{2}$")],
    current_user: Annotated[CurrentUser, Depends(require_permission(ITEM_DOCTYPE, "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
    fmt: Annotated[str, Query(pattern="^(pdf|docx)$")] = "docx",
    letterhead: Annotated[str, Query(pattern="^(company|firm|none)$")] = "company",
) -> Response:
    from app.services.secretarial import documents as documents_service
    from app.services.secretarial import render_docx, render_html

    assert current_user.company_id is not None
    entity = await get_entity(db, entity_id, current_user.company_id)
    sheet = await review_sheet_service.build(db, entity_id, current_user.company_id, fy)
    blocks = review_sheet_service.to_blocks(sheet)
    title = f"Annual filing review sheet {fy}"
    firm_name = await documents_service.firm_name_for(db, current_user.company_id)
    kwargs = dict(
        entity=entity, title=title, blocks=blocks, watermark=None,
        letterhead=letterhead, firm_name=firm_name,
    )
    stem = "".join(c if c.isalnum() else "-" for c in f"review-sheet-{entity.entity_name}-{fy}")[:70].strip("-")
    if fmt == "docx":
        body = render_docx.render_docx(**kwargs)
        media = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    else:
        body = render_html.render_pdf(**kwargs)
        media = "application/pdf"
    return Response(
        content=body,
        media_type=media,
        headers={
            "Content-Disposition": f'attachment; filename="{stem}.{fmt}"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get(
    "/export",
    summary="Download the calendar as an Excel sheet",
    description="The rows you filter to on screen, as a sheet to hand to a partner, a CFO or an auditor.",
)
async def export_items(
    current_user: Annotated[CurrentUser, Depends(require_permission(ITEM_DOCTYPE, "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
    entity_id: uuid.UUID | None = None,
    fy: str | None = None,
    status: str | None = None,
    open_only: bool = False,
) -> Response:
    from app.services.secretarial import xlsx_export

    assert current_user.company_id is not None
    rows, _ = await service.list_items(
        db, current_user.company_id, entity_id=entity_id, fy=fy, status=status,
        open_only=open_only, due_before=None, page=1, page_size=10_000,
    )
    headers = ["Company", "FY", "Obligation", "Form", "Section", "Due on", "Status", "Filed on", "SRN", "Notes"]
    body = xlsx_export.to_xlsx(
        "Compliance calendar",
        headers,
        [
            [name, i.fy, i.title, i.form_code, i.act_section, i.due_on, i.status, i.filed_on, i.srn, i.notes]
            for i, name in rows
        ],
    )
    stem = f"compliance-calendar-{fy or date.today().isoformat()}"
    return Response(
        content=body,
        media_type=xlsx_export.XLSX_MEDIA,
        headers={"Content-Disposition": f'attachment; filename="{stem}.xlsx"', "X-Content-Type-Options": "nosniff"},
    )
