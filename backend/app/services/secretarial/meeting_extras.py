"""Things a Company Secretary does around a meeting that are not the meeting itself:
the usual agenda items, the one-page summary for the file, the shorter-notice consent,
and one download with everything.

Kept apart from ``meeting.py`` so that file stays about the lifecycle. Nothing here
bypasses its rules: suggested items go through ``set_agenda`` and are refused once the
minutes are signed, and documents come from the same published templates.
"""

from __future__ import annotations

import io
import uuid
import zipfile
from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ValidationError
from app.core.security import CurrentUser
from app.models.secretarial import SecretarialDocument, SecretarialMeeting
from app.services.secretarial import documents as document_service
from app.services.secretarial import meeting as meeting_service
from app.services.secretarial import render_docx, render_html
from app.services.secretarial.common import get_entity, india_time

_DOCTYPE = "Secretarial Meeting"
_HELD = ("held", "minutes_draft", "minutes_signed", "closed")

_OUTCOME_LABELS = {
    "passed": "Passed",
    "not_passed": "Not passed",
    "noted": "Noted",
    "deferred": "Deferred",
    "withdrawn": "Withdrawn",
}


# --- The usual agenda items ------------------------------------------------------------


async def suggested_items(db: AsyncSession, meeting: SecretarialMeeting) -> list[dict[str, Any]]:
    """The items that normally belong on this kind of meeting.

    A suggestion, not an instruction: each carries ``source="predefined"`` and says what
    it rests on, so the reviewing CS can delete one that does not apply. Nothing here
    decides whether a resolution is needed; it only stops the routine ones being forgotten.
    """
    items: list[dict[str, Any]] = []
    if meeting.meeting_type == "board":
        earlier = (
            await db.execute(
                select(SecretarialMeeting.id).where(
                    SecretarialMeeting.entity_id == meeting.entity_id,
                    SecretarialMeeting.meeting_type == "board",
                    SecretarialMeeting.status.in_(_HELD),
                    SecretarialMeeting.id != meeting.id,
                    SecretarialMeeting.scheduled_at < meeting.scheduled_at,
                )
            )
        ).scalars().all()
        same_fy = (
            await db.execute(
                select(SecretarialMeeting.id).where(
                    SecretarialMeeting.entity_id == meeting.entity_id,
                    SecretarialMeeting.meeting_type == "board",
                    SecretarialMeeting.fy == meeting.fy,
                    SecretarialMeeting.id != meeting.id,
                    SecretarialMeeting.scheduled_at < meeting.scheduled_at,
                    SecretarialMeeting.status != "cancelled",
                )
            )
        ).scalars().all()
        if earlier:
            items.append(
                {
                    "title": "Confirmation of the minutes of the previous meeting",
                    "body": "To confirm the minutes of the previous Board meeting (Secretarial Standard 1).",
                }
            )
        if not same_fy:
            items.append(
                {
                    "title": "Disclosure of interest by directors (Form MBP-1)",
                    "body": "To take note of the disclosures of interest received from the directors "
                    "for the financial year, under section 184(1) of the Companies Act, 2013.",
                    "pack_code": "mbp-1",
                }
            )
            items.append(
                {
                    "title": "Declarations of non-disqualification (Form DIR-8)",
                    "body": "To take note of the declarations received from the directors that they are "
                    "not disqualified under section 164(2) of the Companies Act, 2013.",
                    "pack_code": "dir-8",
                }
            )
    elif meeting.meeting_type == "agm":
        items.append(
            {
                "title": "Adoption of the audited financial statements and the reports of the Board and Auditors",
                "body": "To receive, consider and adopt the audited financial statements for the financial "
                "year together with the reports of the Board of Directors and the Auditors (sections 129, 134).",
                "resolution_kind": "ordinary",
                "business": "ordinary",
            }
        )
        items.append(
            {
                "title": "Appointment of Statutory Auditors",
                "body": "To appoint or re-appoint the Statutory Auditors where their term or the "
                "casual vacancy requires it (section 139).",
                "resolution_kind": "ordinary",
                "business": "ordinary",
            }
        )
    return [{**i, "source": "predefined"} for i in items]


async def add_suggested_items(
    db: AsyncSession, meeting_id: uuid.UUID, user: CurrentUser
) -> list[dict[str, Any]]:
    """Append the usual items that are not already there. Returns what was added."""
    assert user.company_id is not None
    meeting = await meeting_service.get_meeting(db, meeting_id, user.company_id)
    existing = await meeting_service.get_agenda(db, meeting_id, user.company_id)
    have = {a.title.strip().lower() for a in existing}
    fresh = [i for i in await suggested_items(db, meeting) if i["title"].strip().lower() not in have]
    if not fresh:
        return []
    kept = [meeting_service.agenda_row(a) for a in existing if a.circular_id is None]
    # Statutory housekeeping goes first, business after it, as the Secretarial Standard orders it.
    await meeting_service.set_agenda(db, meeting_id, fresh + kept, user)
    return fresh


# --- Shorter-notice consent --------------------------------------------------------------


async def generate_shorter_notice_consent(
    db: AsyncSession, meeting_id: uuid.UUID, user: CurrentUser
) -> SecretarialDocument:
    assert user.company_id is not None
    meeting = await meeting_service.get_meeting(db, meeting_id, user.company_id)
    entity = await get_entity(db, meeting.entity_id, user.company_id)
    label = meeting_service._type_label(meeting.meeting_type)
    ordinal = meeting_service._ordinal(meeting.serial_no or 1)
    return await document_service.generate(
        db,
        user,
        entity_id=entity.id,
        pack_code="shorter-notice-consent",
        fragment="letter",
        form_data={
            "meeting_description": f"{ordinal} {label}",
            "meeting_date": india_time(meeting.scheduled_at).strftime("%d %B %Y"),
            "consent_date": (meeting.notice_sent_on or date.today()).strftime("%d %B %Y"),
        },
        title=f"Consent to shorter notice — {ordinal} {label}",
        source_doctype=_DOCTYPE,
        source_id=meeting.id,
        document_date=india_time(meeting.scheduled_at).date(),
    )


# --- One-page summary --------------------------------------------------------------------


async def summary_blocks(
    db: AsyncSession, meeting_id: uuid.UUID, company_id: uuid.UUID
) -> tuple[SecretarialMeeting, str, list[dict[str, Any]]]:
    meeting = await meeting_service.get_meeting(db, meeting_id, company_id)
    agenda = await meeting_service.get_agenda(db, meeting_id, company_id)
    attendance = await meeting_service.get_attendance(db, meeting_id, company_id)
    docs = (
        await db.execute(
            select(SecretarialDocument).where(
                SecretarialDocument.company_id == company_id,
                SecretarialDocument.source_doctype == _DOCTYPE,
                SecretarialDocument.source_id == meeting_id,
                SecretarialDocument.is_current.is_(True),
            )
        )
    ).scalars().all()

    ordinal = meeting_service._ordinal(meeting.serial_no or 1)
    label = meeting_service._type_label(meeting.meeting_type)

    def day(value: Any) -> str:
        return value.strftime("%d %B %Y") if value else "—"

    held = india_time(meeting.held_at).strftime("%d %B %Y, %I:%M %p") if meeting.held_at else "Not held yet"
    notice_line = f"{day(meeting.notice_sent_on)} ({meeting.notice_days_required} days required)"
    if meeting.shorter_notice:
        notice_line += " — shorter notice, with consent"
    blocks: list[dict[str, Any]] = [
        {
            "type": "key_values",
            "pairs": [
                ["Meeting", f"{ordinal} {label}"],
                ["Financial year", meeting.fy],
                ["Scheduled", india_time(meeting.scheduled_at).strftime("%d %B %Y, %I:%M %p")],
                ["Held", held],
                ["Venue", meeting.venue or "Registered office"],
                ["Mode", meeting.mode],
                ["Notice sent", notice_line],
                ["Quorum", "Met" if meeting.quorum_met else ("Not met" if meeting.quorum_met is False else "Not recorded")],
                ["Minutes drafted", day(meeting.minutes_draft_on)],
                ["Minutes signed", day(meeting.minutes_signed_on)],
                [
                    "Minute book entry",
                    f"No. {meeting.minutes_entry_no}, pages {meeting.minutes_page_from}-{meeting.minutes_page_to}"
                    if meeting.minutes_entry_no
                    else "Not yet entered",
                ],
            ],
        },
        {"type": "heading", "level": 2, "text": "Attendance"},
        {
            "type": "table",
            "columns": ["Name", "Status", "Chair"],
            "rows": [
                [name, row.status.replace("_", " ").title(), "Yes" if row.is_chairperson else ""]
                for row, name in attendance
            ],
        },
        {"type": "heading", "level": 2, "text": "Business and outcome"},
        {
            "type": "table",
            "columns": ["No.", "Item", "Resolution", "Outcome"],
            "rows": [
                [
                    str(a.seq),
                    a.title,
                    (a.resolution_kind or "—").title(),
                    _OUTCOME_LABELS.get(
                        a.outcome or ("passed" if a.is_passed else "not_passed" if a.is_passed is False else ""),
                        "Pending",
                    ),
                ]
                for a in agenda
            ],
        },
        {"type": "heading", "level": 2, "text": "Papers on file"},
        {
            "type": "table",
            "columns": ["Document", "Version", "Status"],
            "rows": [[d.title, f"v{d.version}", d.status] for d in sorted(docs, key=lambda d: d.title)],
        },
    ]
    return meeting, f"Meeting summary — {ordinal} {label}", blocks


async def render_summary(
    db: AsyncSession,
    meeting_id: uuid.UUID,
    company_id: uuid.UUID,
    *,
    fmt: str = "docx",
    letterhead: str = "company",
) -> tuple[bytes, str, str]:
    meeting, title, blocks = await summary_blocks(db, meeting_id, company_id)
    entity = await get_entity(db, meeting.entity_id, company_id)
    kwargs = {
        "entity": entity,
        "title": title,
        "blocks": blocks,
        "watermark": None,
        "letterhead": letterhead,
        "firm_name": await document_service.firm_name_for(db, company_id) if letterhead == "firm" else None,
    }
    stem = f"meeting-summary-{meeting.fy}-{meeting.meeting_type}-{meeting.serial_no or 0}"
    if fmt == "pdf":
        return render_html.render_pdf(**kwargs), f"{stem}.pdf", "application/pdf"
    return (
        render_docx.render_docx(**kwargs),
        f"{stem}.docx",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )


# --- Everything in one download ---------------------------------------------------------


async def papers_zip(
    db: AsyncSession, meeting_id: uuid.UUID, company_id: uuid.UUID, *, letterhead: str = "company"
) -> tuple[bytes, str]:
    """Every current paper for the meeting, as Word, plus the one-page summary."""
    meeting = await meeting_service.get_meeting(db, meeting_id, company_id)
    docs = (
        await db.execute(
            select(SecretarialDocument)
            .where(
                SecretarialDocument.company_id == company_id,
                SecretarialDocument.source_doctype == _DOCTYPE,
                SecretarialDocument.source_id == meeting_id,
                SecretarialDocument.is_current.is_(True),
            )
            .order_by(SecretarialDocument.title)
        )
    ).scalars().all()

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as bundle:
        summary, name, _ = await render_summary(db, meeting_id, company_id, letterhead=letterhead)
        bundle.writestr(f"00-{name}", summary)
        for i, doc in enumerate(docs, start=1):
            content, filename, _ = await document_service.render(
                db, doc.id, company_id, "docx", letterhead
            )
            body = content if isinstance(content, bytes) else content.encode("utf-8")
            bundle.writestr(f"{i:02d}-{filename}", body)
    if not docs:
        raise ValidationError("No papers have been generated for this meeting yet")
    stem = f"meeting-papers-{meeting.fy}-{meeting.meeting_type}-{meeting.serial_no or 0}"
    return buffer.getvalue(), f"{stem}.zip"
