"""One click from an appointment to every paper it needs.

Appointing a director is not one document: the Board resolution, the letter, the
director's consent (DIR-2), the declaration of non-disqualification (DIR-8) and the
disclosure of interest (MBP-1) all follow, and DIR-12 is raised by the appointment itself.
This reads the appointment record (so the name, DIN, dates and designation cannot differ
between papers) and generates each paper from its published template.

A template that has not been published yet is reported as skipped, with the reason,
rather than failing the lot: the papers that can be made are made.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError, ValidationError
from app.core.security import CurrentUser
from app.models.secretarial import SecretarialAppointment, SecretarialPerson
from app.services.secretarial import documents as document_service
from app.services.secretarial.common import current_fy, enforce_entity_access, get_entity

_DOCTYPE = "Secretarial Appointment"


def _fmt(d: Any) -> str:
    return d.strftime("%d %B %Y") if d else ""


def _plan(role_type: str) -> list[tuple[str, str, str]]:
    """(pack code, fragment, title prefix) for each paper."""
    if role_type == "director":
        return [
            ("director-appointment", "resolution", "Board resolution - appointment of"),
            ("director-appointment", "notes_to_agenda", "Note to agenda - appointment of"),
            ("director-appointment", "letter", "Letter of appointment -"),
            ("dir-2-consent", "letter", "DIR-2 consent -"),
            ("dir-8", "letter", "DIR-8 declaration -"),
            ("mbp-1", "letter", "MBP-1 disclosure -"),
        ]
    if role_type in ("kmp", "secretary"):
        return [
            ("kmp-appointment", "resolution", "Board resolution - appointment of"),
            ("kmp-appointment", "notes_to_agenda", "Note to agenda - appointment of"),
        ]
    return []


async def generate(
    db: AsyncSession, user: CurrentUser, appointment_id: uuid.UUID
) -> dict[str, Any]:
    assert user.company_id is not None
    appt = await db.get(SecretarialAppointment, appointment_id)
    if appt is None or appt.company_id != user.company_id:
        raise NotFoundError("Appointment not found")
    await enforce_entity_access(db, appt.entity_id, user.company_id, "Appointment")
    person = await db.get(SecretarialPerson, appt.person_id)
    entity = await get_entity(db, appt.entity_id, user.company_id)

    plan = _plan(appt.role_type)
    if not plan:
        raise ValidationError(
            f"There is no document set for a '{appt.role_type}' appointment; only directors and "
            "key managerial personnel have one."
        )
    if appt.role_type == "director" and not person.din:
        raise ValidationError(
            f"{person.full_name} has no DIN recorded. Add it first: the consent and declarations "
            "are signed against it.",
            field="din",
        )

    fy = current_fy(appt.appointed_on, entity.fy_end_mmdd)
    designation = appt.designation or ("Director" if appt.role_type == "director" else appt.role_type.upper())
    form_data = {
        "appointee_name": person.full_name,
        "appointee_din": person.din or "",
        "appointment_date": _fmt(appt.appointed_on),
        "designation": designation,
        "kmp_designation": designation,
        "director_name": person.full_name,
        "director_din": person.din or "",
        "consent_date": _fmt(appt.appointed_on),
        "declaration_date": _fmt(appt.appointed_on),
        "disclosure_date": _fmt(appt.appointed_on),
        "fy_label": fy,
    }

    made: list[Any] = []
    skipped: list[dict[str, str]] = []
    for pack_code, fragment, prefix in plan:
        try:
            doc = await document_service.generate(
                db,
                user,
                entity_id=entity.id,
                pack_code=pack_code,
                fragment=fragment,
                form_data=form_data,
                title=f"{prefix} {person.full_name}",
                source_doctype=_DOCTYPE,
                source_id=appt.id,
                document_date=appt.appointed_on,
                commit=False,
            )
            made.append(doc)
        except (ValidationError, NotFoundError) as exc:
            skipped.append({"pack": pack_code, "reason": str(getattr(exc, "message", exc))})
    await db.commit()
    return {
        "appointment_id": appt.id,
        "person": person.full_name,
        "documents": made,
        "skipped": skipped,
        "next_steps": [
            "Place the appointment before the Board and record it in the minutes.",
            "File DIR-12 within 30 days; the filing is already on the compliance calendar.",
        ]
        if appt.role_type != "secretary"
        else [],
    }
