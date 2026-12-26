"""Meetings: scheduling, agenda, attendance, packs, circulation, SS panel."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import require_permission
from app.core.security import CurrentUser, get_tenant_db
from app.schemas.common import ListResponse
from app.schemas.secretarial_governance import (
    AgendaItemIn,
    AgendaItemOut,
    AttendanceIn,
    AttendanceOut,
    CirculateIn,
    CirculationCommentOut,
    CirculationOut,
    CirculationRecipientOut,
    DocumentListItem,
    GeneratePackIn,
    LibraryInsertIn,
    MeetingCreate,
    MeetingListItem,
    MeetingTransitionIn,
    MeetingUpdate,
)
from app.services.secretarial import circulation as circulation_service
from app.services.secretarial import meeting as service
from app.services.secretarial import meeting_extras as extras

router = APIRouter(prefix="/secretarial/meetings", tags=["secretarial: meetings"])

DOCTYPE = "Secretarial Meeting"


@router.post("", response_model=MeetingListItem, status_code=201, summary="Schedule a meeting")
async def create_meeting(
    payload: MeetingCreate,
    current_user: Annotated[CurrentUser, Depends(require_permission(DOCTYPE, "create"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> MeetingListItem:
    meeting = await service.create_meeting(
        db,
        current_user,
        entity_id=payload.entity_id,
        meeting_type=payload.meeting_type,
        scheduled_at=payload.scheduled_at,
        venue=payload.venue,
        committee_id=payload.committee_id,
        title=payload.title,
        mode=payload.mode,
        chairperson_id=payload.chairperson_id,
        fy=payload.fy,
    )
    return MeetingListItem.model_validate(meeting)


@router.get("", response_model=ListResponse[MeetingListItem], summary="List meetings")
async def list_meetings(
    current_user: Annotated[CurrentUser, Depends(require_permission(DOCTYPE, "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
    entity_id: uuid.UUID | None = None,
    fy: str | None = None,
    meeting_type: str | None = None,
    status: str | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 50,
) -> ListResponse[MeetingListItem]:
    assert current_user.company_id is not None
    items, total = await service.list_meetings(
        db,
        current_user.company_id,
        entity_id=entity_id,
        fy=fy,
        meeting_type=meeting_type,
        status=status,
        page=page,
        page_size=page_size,
    )
    # A practice tenant lists meetings across several client entities, so the row has to
    # say which one it belongs to. Resolved here in one query rather than joined in the
    # service, which is shared with the single-entity callers that already know.
    names = await service.entity_names(db, {m.entity_id for m in items})
    out = []
    for m in items:
        row = MeetingListItem.model_validate(m)
        row.entity_name = names.get(m.entity_id)
        out.append(row)

    return ListResponse(items=out, total=total, page=page, page_size=page_size)


@router.get("/{meeting_id}", response_model=MeetingListItem, summary="Fetch one meeting")
async def get_meeting(
    meeting_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(require_permission(DOCTYPE, "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> MeetingListItem:
    assert current_user.company_id is not None
    return MeetingListItem.model_validate(
        await service.get_meeting(db, meeting_id, current_user.company_id)
    )


@router.patch("/{meeting_id}", response_model=MeetingListItem, summary="Update a meeting")
async def update_meeting(
    meeting_id: uuid.UUID,
    payload: MeetingUpdate,
    current_user: Annotated[CurrentUser, Depends(require_permission(DOCTYPE, "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> MeetingListItem:
    return MeetingListItem.model_validate(
        await service.update_meeting(
            db, meeting_id, payload.model_dump(exclude_unset=True), current_user
        )
    )


@router.get(
    "/{meeting_id}/compliance",
    summary="The SS-1 / SS-2 panel",
    description="Notice period, the 15/30-day minutes deadlines, minutes-book numbering, "
    "and the 120-day gap check under s.173(1).",
)
async def compliance_panel(
    meeting_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(require_permission(DOCTYPE, "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> dict:
    assert current_user.company_id is not None
    return await service.compliance_panel(db, meeting_id, current_user.company_id)


@router.post(
    "/{meeting_id}/transition",
    response_model=MeetingListItem,
    summary="Advance the meeting",
    description="draft → scheduled → circulated → held → minutes_draft → minutes_signed "
    "→ closed. The minutes-book number is allocated at minutes_signed and nowhere else, "
    "so an abandoned draft never leaves a gap in the book.",
)
async def transition(
    meeting_id: uuid.UUID,
    payload: MeetingTransitionIn,
    current_user: Annotated[CurrentUser, Depends(require_permission(DOCTYPE, "submit"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> MeetingListItem:
    return MeetingListItem.model_validate(
        await service.transition(
            db,
            meeting_id,
            payload.target,
            current_user,
            on_date=payload.on_date,
            pages=payload.pages,
        )
    )


# --- Agenda -----------------------------------------------------------------------


@router.get("/{meeting_id}/agenda", response_model=list[AgendaItemOut], summary="Read the agenda")
async def get_agenda(
    meeting_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(require_permission(DOCTYPE, "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> list[AgendaItemOut]:
    assert current_user.company_id is not None
    rows = await service.get_agenda(db, meeting_id, current_user.company_id)
    return [AgendaItemOut.model_validate(r) for r in rows]


@router.put(
    "/{meeting_id}/agenda",
    response_model=list[AgendaItemOut],
    summary="Replace the agenda",
    description="Ratification items added by the circular workflow are preserved — they "
    "are not typed by hand and must not be lost in a rewrite.",
)
async def set_agenda(
    meeting_id: uuid.UUID,
    items: list[AgendaItemIn],
    current_user: Annotated[CurrentUser, Depends(require_permission(DOCTYPE, "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> list[AgendaItemOut]:
    rows = await service.set_agenda(
        db, meeting_id, [i.model_dump() for i in items], current_user
    )
    return [AgendaItemOut.model_validate(r) for r in rows]


@router.post(
    "/{meeting_id}/agenda/library",
    response_model=list[AgendaItemOut],
    summary="Add a resolution from the library",
    description=(
        "Appends a published library entry with its blanks filled from `values`: the title, the "
        "resolution, its kind, the note on agenda (board) or the s.102 explanatory statement "
        "(general meeting). Refused for a draft entry, for a missing required blank, and where the "
        "entry does not fit the meeting or the class of company. Returns the whole agenda."
    ),
)
async def add_from_library(
    meeting_id: uuid.UUID,
    payload: LibraryInsertIn,
    current_user: Annotated[CurrentUser, Depends(require_permission(DOCTYPE, "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> list[AgendaItemOut]:
    from app.services.secretarial import resolution_library

    rows = await resolution_library.insert(db, meeting_id, payload.pack_code, payload.values, current_user)
    return [AgendaItemOut.model_validate(r) for r in rows]


# --- Attendance -------------------------------------------------------------------


@router.get(
    "/{meeting_id}/attendance", response_model=list[AttendanceOut], summary="Read attendance"
)
async def get_attendance(
    meeting_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(require_permission(DOCTYPE, "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> list[AttendanceOut]:
    assert current_user.company_id is not None
    rows = await service.get_attendance(db, meeting_id, current_user.company_id)
    out = []
    for row, name in rows:
        item = AttendanceOut.model_validate(row)
        item.person_name = name
        out.append(item)
    return out


@router.put(
    "/{meeting_id}/attendance",
    response_model=list[AttendanceOut],
    summary="Record attendance",
    description="Recomputes whether the quorum was met (s.174: one third of total "
    "strength or two directors, whichever is higher).",
)
async def set_attendance(
    meeting_id: uuid.UUID,
    rows: list[AttendanceIn],
    current_user: Annotated[CurrentUser, Depends(require_permission(DOCTYPE, "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> list[AttendanceOut]:
    saved = await service.set_attendance(
        db, meeting_id, [r.model_dump(mode="json") for r in rows], current_user
    )
    return [AttendanceOut.model_validate(r) for r in saved]


# --- Papers and circulation -------------------------------------------------------


@router.post(
    "/{meeting_id}/generate-pack",
    response_model=list[DocumentListItem],
    summary="Generate notice, minutes and attendance",
    description="All three render from the same agenda, which is what keeps their "
    "numbering and wording identical. A general meeting's template (version 3) also offers "
    "`proxy_form` (MGT-11), `attendance_slip`, `route_map`, `evoting_notes`, `vc_notes`, "
    "`scrutinizer_report` and `voting_results`; `values` fills what the meeting record does not hold.",
)
async def generate_pack(
    meeting_id: uuid.UUID,
    payload: GeneratePackIn,
    current_user: Annotated[CurrentUser, Depends(require_permission(DOCTYPE, "create"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> list[DocumentListItem]:
    docs = await service.generate_pack(db, meeting_id, current_user, payload.fragments, payload.values)
    return [DocumentListItem.model_validate(d) for d in docs]


@router.post(
    "/{meeting_id}/circulate",
    response_model=CirculationOut,
    summary="Send the papers to each participant",
    description="Every recipient gets a personal tokenised link and their own timeline: "
    "pending → viewed → acknowledged, with timestamps. Directors do not log in.",
)
async def circulate(
    meeting_id: uuid.UUID,
    payload: CirculateIn,
    current_user: Annotated[CurrentUser, Depends(require_permission(DOCTYPE, "submit"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> CirculationOut:
    circ = await circulation_service.circulate_meeting_papers(
        db,
        meeting_id,
        current_user,
        document_ids=payload.document_ids,
        person_ids=payload.person_ids,
        subject=payload.subject,
        message=payload.message,
        send_email=payload.send_email,
        invites_comments=payload.invites_comments,
    )
    return CirculationOut.model_validate(circ)


@router.get(
    "/circulations/{circulation_id}/recipients",
    response_model=list[CirculationRecipientOut],
    summary="Who has opened and acknowledged",
)
async def recipients(
    circulation_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(require_permission(DOCTYPE, "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> list[CirculationRecipientOut]:
    assert current_user.company_id is not None
    rows = await circulation_service.recipients(db, circulation_id, current_user.company_id)
    out = []
    for row, name in rows:
        item = CirculationRecipientOut.model_validate(row)
        item.person_name = name
        out.append(item)
    return out


@router.get(
    "/circulations/{circulation_id}/comments",
    response_model=list[CirculationCommentOut],
    summary="What the directors said about a draft",
)
async def circulation_comments(
    circulation_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(require_permission(DOCTYPE, "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> list[CirculationCommentOut]:
    assert current_user.company_id is not None
    rows = await circulation_service.comments(db, circulation_id, current_user.company_id)
    return [
        CirculationCommentOut(
            id=c.id,
            person_id=c.person_id,
            person_name=name,
            comment=c.comment,
            created_at=c.creation,
        )
        for c, name in rows
    ]


@router.get(
    "/circulations/{circulation_id}/audit-export",
    summary="Download the circulation evidence as CSV",
    description="Deliberately flat and boring — it gets attached to a compliance file and "
    "read by someone who has never seen this application.",
)
async def audit_export(
    circulation_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(require_permission(DOCTYPE, "print"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> Response:
    assert current_user.company_id is not None
    csv_text, filename = await circulation_service.audit_export(
        db, circulation_id, current_user.company_id
    )
    return Response(
        content=csv_text,
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# --- Around the meeting: usual items, shorter-notice consent, summary, one download --------


@router.post(
    "/{meeting_id}/suggest-agenda",
    response_model=list[AgendaItemOut],
    summary="Add the usual items for this kind of meeting",
    description=(
        "Appends the routine items that are not already on the agenda - confirmation of the "
        "previous minutes, the first board meeting of the year's MBP-1 and DIR-8 items, the "
        "AGM's financial statements and auditor items. Returns only what was added. "
        "Suggestions, marked `predefined`; delete any that do not apply."
    ),
)
async def suggest_agenda(
    meeting_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(require_permission(DOCTYPE, "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> list[AgendaItemOut]:
    assert current_user.company_id is not None
    added = await extras.add_suggested_items(db, meeting_id, current_user)
    items = await service.get_agenda(db, meeting_id, current_user.company_id)
    titles = {a["title"] for a in added}
    return [AgendaItemOut.model_validate(i) for i in items if i.title in titles]


@router.post(
    "/{meeting_id}/shorter-notice-consent",
    response_model=DocumentListItem,
    status_code=201,
    summary="Draft the consent to shorter notice",
)
async def shorter_notice_consent(
    meeting_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(require_permission(DOCTYPE, "create"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> DocumentListItem:
    doc = await extras.generate_shorter_notice_consent(db, meeting_id, current_user)
    return DocumentListItem.model_validate(doc)


@router.get(
    "/{meeting_id}/summary",
    summary="One-page summary of the meeting for the file",
)
async def meeting_summary(
    meeting_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(require_permission(DOCTYPE, "print"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
    fmt: Annotated[str, Query(pattern="^(pdf|docx)$")] = "docx",
    letterhead: Annotated[str, Query(pattern="^(company|firm|none)$")] = "company",
) -> Response:
    assert current_user.company_id is not None
    body, filename, media = await extras.render_summary(
        db, meeting_id, current_user.company_id, fmt=fmt, letterhead=letterhead
    )
    return Response(
        content=body,
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="{filename}"', "X-Content-Type-Options": "nosniff"},
    )


@router.get(
    "/{meeting_id}/papers.zip",
    summary="Every paper for the meeting, as Word, in one zip",
)
async def meeting_papers_zip(
    meeting_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(require_permission(DOCTYPE, "print"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
    letterhead: Annotated[str, Query(pattern="^(company|firm|none)$")] = "company",
) -> Response:
    assert current_user.company_id is not None
    body, filename = await extras.papers_zip(db, meeting_id, current_user.company_id, letterhead=letterhead)
    return Response(
        content=body,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"', "X-Content-Type-Options": "nosniff"},
    )
