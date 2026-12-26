"""Meetings: scheduling, agenda, attendance, packs, and the minutes lifecycle.

The state machine is `draft → scheduled → circulated → held → minutes_draft →
minutes_signed → closed`, and it is enforced here rather than trusted from the client.
Two transitions do real work:

* **scheduled** freezes the SS notice and minutes deadlines onto the row.
* **minutes_signed** consumes the minutes-book number — the only place it is consumed,
  and only once, so an abandoned draft never leaves a gap in the book.

Notice, minutes and attendance all render from the same ordered agenda list. That is
what guarantees item 4 in the notice is item 4 in the minutes, without anyone re-keying
it.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError, ValidationError
from app.core.security import CurrentUser
from app.models.secretarial import (
    SecretarialAgendaItem,
    SecretarialAppointment,
    SecretarialAttendance,
    SecretarialCommitteeMember,
    SecretarialDocument,
    SecretarialEntity,
    SecretarialMeeting,
    SecretarialPerson,
)
from app.services.audit import log_audit, serialize_document
from app.services.pagination import paginate
from app.services.secretarial import blocks as block_lib
from app.services.secretarial import documents as document_service
from app.services.secretarial import ss_dates
from app.services.secretarial.common import (
    current_fy,
    enforce_entity_access,
    get_entity,
    india_time,
    scope_entities,
)

_DOCTYPE = "Secretarial Meeting"

# What may follow what. Anything not listed is refused with the reason.
_TRANSITIONS: dict[str, set[str]] = {
    "draft": {"scheduled", "cancelled"},
    "scheduled": {"circulated", "held", "cancelled"},
    "circulated": {"held", "cancelled"},
    "held": {"minutes_draft"},
    "minutes_draft": {"minutes_signed"},
    "minutes_signed": {"closed"},
    "closed": set(),
    "cancelled": set(),
}

# Which pack renders each meeting type's papers.
_PACK_BY_TYPE = {
    "board": "board-meeting",
    "committee": "board-meeting",
    "agm": "agm",
    "egm": "egm",
    "partners": "llp-partners-resolution",
}


async def get_meeting(
    db: AsyncSession, meeting_id: uuid.UUID, company_id: uuid.UUID
) -> SecretarialMeeting:
    meeting = await db.get(SecretarialMeeting, meeting_id)
    if meeting is None or meeting.company_id != company_id:
        raise NotFoundError("Meeting not found")
    await enforce_entity_access(db, meeting.entity_id, company_id, "Meeting")
    return meeting


def _require_transition(meeting: SecretarialMeeting, target: str) -> None:
    allowed = _TRANSITIONS.get(meeting.status, set())
    if target not in allowed:
        nice = ", ".join(sorted(allowed)) or "nothing — this meeting is closed"
        raise ValidationError(
            f"A meeting that is '{meeting.status}' cannot move to '{target}'. Next: {nice}.",
            field="status",
        )


async def create_meeting(
    db: AsyncSession,
    user: CurrentUser,
    *,
    entity_id: uuid.UUID,
    meeting_type: str,
    scheduled_at: datetime,
    venue: str | None = None,
    committee_id: uuid.UUID | None = None,
    title: str | None = None,
    mode: str = "physical",
    chairperson_id: uuid.UUID | None = None,
    fy: str | None = None,
    commit: bool = True,
) -> SecretarialMeeting:
    """Create a meeting and freeze its statutory dates."""
    assert user.company_id is not None
    entity = await get_entity(db, entity_id, user.company_id)

    if meeting_type == "partners" and entity.kind != "llp":
        raise ValidationError("A partners' meeting belongs to an LLP", field="meeting_type")
    if meeting_type in ("board", "agm", "egm") and entity.kind == "llp":
        raise ValidationError(
            "An LLP holds partners' meetings, not board or general meetings", field="meeting_type"
        )
    if meeting_type == "committee" and committee_id is None:
        raise ValidationError("Which committee is meeting?", field="committee_id")

    scheduled_on = india_time(scheduled_at).date()
    fy = fy or current_fy(scheduled_on, entity.fy_end_mmdd)

    # Next serial in this entity's book of meetings of this type.
    #
    # MAX+1 under a lock, not COUNT+1: a cancelled meeting keeps its serial (the notice
    # for it went out under that number), so counting live rows re-issues a number that
    # is already taken and trips `unique(entity_id, meeting_type, serial_no)`. The lock
    # on the parent entity serialises concurrent creates for the same book, mirroring
    # how the minutes-book counter is allocated in `ss_dates`.
    await db.execute(
        select(SecretarialEntity.id).where(SecretarialEntity.id == entity_id).with_for_update()
    )
    serial = (
        (
            await db.execute(
                select(func.max(SecretarialMeeting.serial_no)).where(
                    SecretarialMeeting.entity_id == entity_id,
                    SecretarialMeeting.meeting_type == meeting_type,
                )
            )
        ).scalar_one_or_none()
        or 0
    ) + 1

    draft_due, signed_due = ss_dates.minutes_deadlines(scheduled_on)
    meeting = SecretarialMeeting(
        company_id=user.company_id,
        entity_id=entity_id,
        meeting_type=meeting_type,
        committee_id=committee_id,
        serial_no=serial,
        title=title,
        fy=fy,
        scheduled_at=scheduled_at,
        venue=venue,
        mode=mode,
        chairperson_id=chairperson_id,
        status="draft",
        notice_days_required=ss_dates.NOTICE_DAYS.get(meeting_type, 7),
        notice_due_on=ss_dates.notice_due_on(scheduled_on, meeting_type),
        minutes_draft_due_on=draft_due,
        minutes_signed_due_on=signed_due,
        owner=user.id,
        modified_by=user.id,
    )
    db.add(meeting)
    await db.flush()

    # Participants come from the master, scoped to the committee where relevant — this
    # is what structurally prevents committee papers reaching the wrong directors.
    for person_id in await eligible_participants(db, meeting):
        db.add(
            SecretarialAttendance(
                company_id=user.company_id,
                meeting_id=meeting.id,
                person_id=person_id,
                status="present",
                is_chairperson=(person_id == chairperson_id),
                owner=user.id,
                modified_by=user.id,
            )
        )

    await log_audit(
        db,
        doctype=_DOCTYPE,
        document_id=meeting.id,
        action="INSERT",
        user_id=user.id,
        company_id=user.company_id,
        data_after=serialize_document(meeting),
    )
    # Callers that create a meeting as one step of a larger operation (ratifying a
    # circular, say) pass commit=False so the meeting is not left behind on its own if
    # a later step fails.
    if commit:
        await db.commit()
    return meeting


async def eligible_participants(db: AsyncSession, meeting: SecretarialMeeting) -> list[uuid.UUID]:
    """Who belongs at this meeting, from the master data.

    A committee meeting is limited to its constitution; a board meeting is every serving
    director. Deriving it rather than letting the user pick is what makes wrong-recipient
    packs structurally impossible rather than merely unlikely.
    """
    if meeting.meeting_type == "committee" and meeting.committee_id:
        rows = await db.execute(
            select(SecretarialCommitteeMember.person_id).where(
                SecretarialCommitteeMember.committee_id == meeting.committee_id,
                SecretarialCommitteeMember.valid_to.is_(None),
            )
        )
        return list(rows.scalars().all())

    roles = ("designated_partner", "partner") if meeting.meeting_type == "partners" else ("director",)
    rows = await db.execute(
        select(SecretarialAppointment.person_id).where(
            SecretarialAppointment.entity_id == meeting.entity_id,
            SecretarialAppointment.ceased_on.is_(None),
            SecretarialAppointment.role_type.in_(roles),
        )
    )
    return list(rows.scalars().all())


# --- Agenda -----------------------------------------------------------------------


GENERAL_MEETINGS = ("agm", "egm")


async def _pack_for(db: AsyncSession, company_id: uuid.UUID, meeting_type: str) -> str:
    """The template for this kind of meeting. An EGM has its own; until a CS publishes it, the
    AGM template is used, as it was before the EGM one existed."""
    code = _PACK_BY_TYPE.get(meeting_type, "board-meeting")
    if code == "egm":
        try:
            await document_service.get_usable_pack(db, company_id, "egm")
        except (NotFoundError, ValidationError):
            return "agm"
    return code


def agenda_row(a: SecretarialAgendaItem) -> dict[str, Any]:
    """An existing item as ``set_agenda`` takes it, so a rewrite that keeps it loses nothing."""
    return {
        "title": a.title,
        "body": a.body,
        "resolution_text": a.resolution_text,
        "resolution_kind": a.resolution_kind,
        "business": a.business,
        "explanatory_statement": a.explanatory_statement,
        "source": a.source,
        "pack_code": a.pack_code,
        "is_passed": a.is_passed,
        "outcome": a.outcome,
        "interests": list(a.interests or []),
        "dissents": list(a.dissents or []),
        "votes": dict(a.votes) if a.votes else None,
    }


def _business(meeting: SecretarialMeeting, item: dict[str, Any]) -> str | None:
    """Ordinary or special business, for a general meeting only. Everything at a meeting other
    than an AGM is special business (s.102(2)(b)), whatever the item says."""
    if meeting.meeting_type not in GENERAL_MEETINGS:
        return None
    if meeting.meeting_type == "egm":
        return "special"
    return item.get("business")


# Where an item's result is a resolution's, ``is_passed`` says the same thing.
_RESOLUTION_OUTCOMES = {"passed": True, "not_passed": False}
# Meetings whose minutes name interested and dissenting directors (s.184(2), s.118(4)(b)).
_BOARD_LIKE = ("board", "committee")


def _outcome(item: dict[str, Any]) -> tuple[str | None, bool | None]:
    """(outcome, is_passed), kept in step. A bare ``is_passed`` from an older client still works."""
    outcome, is_passed = item.get("outcome"), item.get("is_passed")
    if outcome is None and is_passed is not None:
        outcome = "passed" if is_passed else "not_passed"
    if outcome is not None:
        is_passed = _RESOLUTION_OUTCOMES.get(outcome)
    return outcome, is_passed


def _people_lists(
    meeting: SecretarialMeeting, item: dict[str, Any], outcome: str | None, allowed: set[str]
) -> tuple[list[dict[str, Any]] | None, list[dict[str, Any]] | None]:
    """Check and normalise who was interested in an item and who dissented from it."""
    title = item.get("title") or "an item"
    interests = [dict(i) for i in item.get("interests") or []]
    dissents = [dict(d) for d in item.get("dissents") or []]
    if not interests and not dissents:
        return None, None
    if meeting.meeting_type not in _BOARD_LIKE:
        raise ValidationError(
            "Interested and dissenting directors are recorded for board and committee meetings; at a "
            "general meeting the result is the votes cast",
            field="interests",
        )
    seen: set[str] = set()
    for row in interests:
        pid = str(row["person_id"])
        if pid not in allowed:
            raise ValidationError(f"{title}: an interested person is not a director at this meeting", field="interests")
        if pid in seen:
            raise ValidationError(f"{title}: a director is listed as interested twice", field="interests")
        seen.add(pid)
        row["person_id"] = pid
        row["withdrew"] = bool(row.get("withdrew", True))
        row["nature"] = str(row.get("nature") or "").strip() or None
    withdrew = {r["person_id"] for r in interests if r["withdrew"]}
    voters: set[str] = set()
    for row in dissents:
        pid = str(row["person_id"])
        kind = row.get("kind") or "dissent"
        if pid not in allowed:
            raise ValidationError(f"{title}: a dissenting person is not a director at this meeting", field="dissents")
        if pid in withdrew:
            raise ValidationError(
                f"{title}: a director who withdrew as interested took no part in the vote, so cannot dissent or abstain",
                field="dissents",
            )
        if pid in voters:
            raise ValidationError(f"{title}: a director is listed twice as dissenting or abstaining", field="dissents")
        if kind == "dissent" and outcome != "passed":
            raise ValidationError(
                f"{title}: a dissent is recorded against a resolution that was passed (s.118(4)(b)); record the result first",
                field="dissents",
            )
        if kind == "abstain" and outcome not in _RESOLUTION_OUTCOMES:
            raise ValidationError(f"{title}: record whether the resolution was passed before an abstention", field="dissents")
        voters.add(pid)
        row["person_id"] = pid
        row["kind"] = kind
    return interests or None, dissents or None


def votes_carry(kind: str | None, votes: dict[str, Any]) -> bool:
    """Do the votes pass the resolution? An ordinary resolution needs more votes for than against
    (s.114(1)); a special resolution at least three times as many (s.114(2)(c)). Invalid votes count
    for neither side."""
    for_, against = int(votes.get("votes_for") or 0), int(votes.get("votes_against") or 0)
    if kind == "special":
        return for_ > 0 and for_ >= 3 * against
    return for_ > against


def _votes(meeting: SecretarialMeeting, item: dict[str, Any], outcome: str | None) -> tuple[dict | None, str | None]:
    """Check the votes recorded for a general meeting's resolution; returns (votes, outcome). With no
    outcome given it is read from the votes; an outcome the votes contradict is refused."""
    votes = item.get("votes")
    if not votes:
        return None, outcome
    votes = dict(votes)
    title = item.get("title") or "an item"
    if meeting.meeting_type not in GENERAL_MEETINGS:
        raise ValidationError(
            "Votes are recorded for a general meeting's resolutions; board minutes name the directors "
            "who dissented instead",
            field="votes",
        )
    if not item.get("resolution_text") and not item.get("resolution_kind"):
        raise ValidationError(f"{title}: votes are recorded against a resolution", field="votes")
    carried = votes_carry(item.get("resolution_kind"), votes)
    if outcome is None:
        return votes, "passed" if carried else "not_passed"
    if outcome in _RESOLUTION_OUTCOMES and (outcome == "passed") != carried:
        need = "at least three times the votes against (s.114(2)(c))" if item.get("resolution_kind") == "special" else "more votes for than against (s.114(1))"
        raise ValidationError(
            f"{title}: {votes.get('votes_for', 0):,} for and {votes.get('votes_against', 0):,} against does not "
            f"match '{outcome.replace('_', ' ')}'; the resolution needs {need}",
            field="votes",
        )
    if outcome not in _RESOLUTION_OUTCOMES:
        raise ValidationError(f"{title}: an item that was {outcome} has no votes", field="votes")
    return votes, outcome


async def _meeting_people(db: AsyncSession, meeting: SecretarialMeeting) -> set[str]:
    """Everyone who may be named on this meeting's items: the directors (or committee members) now,
    and anyone on its attendance sheet, who may since have left office."""
    ids = {str(p) for p in await eligible_participants(db, meeting)}
    ids |= {
        str(p)
        for p in (
            await db.execute(
                select(SecretarialAttendance.person_id).where(SecretarialAttendance.meeting_id == meeting.id)
            )
        ).scalars()
    }
    return ids


async def set_agenda(
    db: AsyncSession, meeting_id: uuid.UUID, items: list[dict[str, Any]], user: CurrentUser
) -> list[SecretarialAgendaItem]:
    """Replace the agenda. Refused once minutes are signed — the book is closed."""
    assert user.company_id is not None
    meeting = await get_meeting(db, meeting_id, user.company_id)
    if meeting.status in ("minutes_signed", "closed"):
        raise ValidationError("The minutes are signed; this agenda can no longer be changed")

    existing = (
        (
            await db.execute(
                select(SecretarialAgendaItem).where(SecretarialAgendaItem.meeting_id == meeting_id)
            )
        )
        .scalars()
        .all()
    )
    # Ratification items are inserted by the circular workflow, not typed by hand, so
    # they survive an agenda rewrite.
    keep = {row.id for row in existing if row.circular_id is not None}
    for row in existing:
        if row.id not in keep:
            await db.delete(row)
    await db.flush()

    allowed = (
        await _meeting_people(db, meeting)
        if any(i.get("interests") or i.get("dissents") for i in items)
        else set()
    )
    checked = []
    for item in items:
        outcome, is_passed = _outcome(item)
        votes, outcome = _votes(meeting, item, outcome)
        is_passed = _RESOLUTION_OUTCOMES.get(outcome) if outcome else is_passed
        interests, dissents = _people_lists(meeting, item, outcome, allowed)
        checked.append((item, outcome, is_passed, interests, dissents, votes))

    created: list[SecretarialAgendaItem] = []
    seq = 1
    for row in sorted((r for r in existing if r.id in keep), key=lambda r: r.seq):
        row.seq = seq
        seq += 1
        created.append(row)

    for item, outcome, is_passed, interests, dissents, votes in checked:
        agenda = SecretarialAgendaItem(
            company_id=user.company_id,
            meeting_id=meeting_id,
            seq=seq,
            title=item["title"],
            body=item.get("body"),
            resolution_text=item.get("resolution_text"),
            resolution_kind=item.get("resolution_kind"),
            business=_business(meeting, item),
            explanatory_statement=item.get("explanatory_statement") if meeting.meeting_type in GENERAL_MEETINGS else None,
            is_passed=is_passed,
            outcome=outcome,
            interests=interests,
            dissents=dissents,
            votes=votes,
            # "ratification" is a claim about provenance — that this item exists because
            # a circular resolution needs noting — and it is backed by `circular_id`,
            # which only the circular workflow sets. A hand-typed item may not award
            # itself that badge, so anything arriving here is demoted to manual.
            source="manual" if item.get("source") == "ratification" else item.get("source", "manual"),
            pack_code=item.get("pack_code"),
            owner=user.id,
            modified_by=user.id,
        )
        db.add(agenda)
        created.append(agenda)
        seq += 1

    await db.flush()
    await db.commit()
    return created


async def get_agenda(
    db: AsyncSession, meeting_id: uuid.UUID, company_id: uuid.UUID
) -> list[SecretarialAgendaItem]:
    await get_meeting(db, meeting_id, company_id)
    return list(
        (
            await db.execute(
                select(SecretarialAgendaItem)
                .where(SecretarialAgendaItem.meeting_id == meeting_id)
                .order_by(SecretarialAgendaItem.seq)
            )
        )
        .scalars()
        .all()
    )


# --- Attendance -------------------------------------------------------------------


async def set_attendance(
    db: AsyncSession, meeting_id: uuid.UUID, rows: list[dict[str, Any]], user: CurrentUser
) -> list[SecretarialAttendance]:
    assert user.company_id is not None
    meeting = await get_meeting(db, meeting_id, user.company_id)
    if meeting.status in ("minutes_signed", "closed"):
        raise ValidationError("The minutes are signed; attendance can no longer be changed")

    by_person = {
        row.person_id: row
        for row in (
            (
                await db.execute(
                    select(SecretarialAttendance).where(SecretarialAttendance.meeting_id == meeting_id)
                )
            )
            .scalars()
            .all()
        )
    }
    out: list[SecretarialAttendance] = []
    for item in rows:
        person_id = uuid.UUID(str(item["person_id"]))
        row = by_person.get(person_id)
        if row is None:
            row = SecretarialAttendance(
                company_id=user.company_id,
                meeting_id=meeting_id,
                person_id=person_id,
                owner=user.id,
                modified_by=user.id,
            )
            db.add(row)
        row.status = item.get("status", "present")
        row.joined_via = item.get("joined_via")
        row.is_chairperson = bool(item.get("is_chairperson", False))
        row.remarks = item.get("remarks")
        out.append(row)

    await db.flush()

    present = sum(1 for r in out if r.status in ("present", "video"))

    # s.174(1) measures the quorum against the board's *total strength*, not against
    # whoever happens to be in the sheet that was submitted. Counting the payload would
    # let a two-person submission on a nine-director board report a quorum that was
    # never there — so the denominator is read from the appointments register.
    strength = (
        await db.execute(
            select(func.count()).select_from(SecretarialAppointment).where(
                SecretarialAppointment.entity_id == meeting.entity_id,
                SecretarialAppointment.ceased_on.is_(None),
                SecretarialAppointment.role_type.in_(("director", "designated_partner", "partner")),
            )
        )
    ).scalar_one()

    meeting.quorum_met = present >= (meeting.quorum_required or _default_quorum(strength))
    await db.flush()
    await db.commit()
    return out


def _default_quorum(total_strength: int) -> int:
    """s.174(1): one third of total strength or two directors, whichever is higher.

    ``total_strength`` is the number of directors in office, not the number who attended.
    """
    return max(2, -(-total_strength // 3))


async def get_attendance(
    db: AsyncSession, meeting_id: uuid.UUID, company_id: uuid.UUID
) -> list[tuple[SecretarialAttendance, str]]:
    await get_meeting(db, meeting_id, company_id)
    rows = await db.execute(
        select(SecretarialAttendance, SecretarialPerson.full_name)
        .join(SecretarialPerson, SecretarialPerson.id == SecretarialAttendance.person_id)
        .where(SecretarialAttendance.meeting_id == meeting_id)
        .order_by(SecretarialAttendance.is_chairperson.desc(), SecretarialPerson.full_name)
    )
    return [(r[0], r[1]) for r in rows.all()]


# --- Papers -----------------------------------------------------------------------


# Values a general meeting's papers take that the meeting record does not hold (template version 3).
PAPER_VALUES = (
    "landmark", "route_map", "evoting_agency", "evoting_start", "evoting_end", "cutoff_date",
    "scrutinizer_name", "mca_circular",
)
_PAPER_TITLES = {
    "proxy_form": "Proxy form (MGT-11)",
    "attendance_slip": "Attendance slip",
    "route_map": "Route map",
    "evoting_notes": "E-voting notes",
    "vc_notes": "Video-conference notes",
    "scrutinizer_report": "Scrutinizer's report",
    "voting_results": "Voting results",
}


def _resolution_table(agenda_payload: list[dict[str, Any]], *, with_votes: bool) -> list[dict[str, Any]]:
    """The resolutions on the agenda, numbered as on the notice: blank For/Against columns for the
    proxy form, or the votes recorded and the result for the scrutinizer's report and the results."""
    rows = []
    for idx, a in enumerate(agenda_payload, start=1):
        if not (a.get("resolution_text") or a.get("resolution_kind") in ("ordinary", "special")):
            continue
        kind = (a.get("resolution_kind") or "").capitalize() or "Not stated"
        if not with_votes:
            rows.append([str(idx), f"{a.get('title', '')} ({kind.lower()} resolution)", "", ""])
            continue
        votes = a.get("votes") or {}
        outcome = a.get("outcome")
        result = {"passed": "Passed", "not_passed": "Not passed"}.get(outcome or "", "Not recorded")
        if votes and outcome == "passed" and a.get("resolution_kind") == "special":
            result = "Passed with the requisite majority"
        rows.append([
            str(idx),
            a.get("title", ""),
            kind,
            block_lib.VOTING_METHODS.get(votes.get("method") or "", "not recorded"),
            f"{int(votes['votes_for']):,}" if votes else "",
            f"{int(votes['votes_against']):,}" if votes else "",
            f"{int(votes.get('invalid') or 0):,}" if votes else "",
            result,
        ])
    if not rows:
        return [{"type": "paragraph", "text": "No resolutions are on the agenda."}]
    columns = (
        ["No.", "Resolution", "Kind", "How voted", "For", "Against", "Invalid", "Result"]
        if with_votes
        else ["Resolution No.", "Resolution", "For", "Against"]
    )
    return [{"type": "table", "columns": columns, "rows": rows}]


async def generate_pack(
    db: AsyncSession,
    meeting_id: uuid.UUID,
    user: CurrentUser,
    fragments: list[str] | None = None,
    values: dict[str, str] | None = None,
) -> list[SecretarialDocument]:
    """Render notice, minutes and attendance from the one agenda.

    They are generated together and from the same source precisely so their numbering
    and wording cannot drift apart.
    """
    assert user.company_id is not None
    meeting = await get_meeting(db, meeting_id, user.company_id)
    entity = await get_entity(db, meeting.entity_id, user.company_id)
    agenda = await get_agenda(db, meeting_id, user.company_id)
    attendance = await get_attendance(db, meeting_id, user.company_id)

    if not agenda:
        raise ValidationError("Add at least one agenda item before generating the papers")

    pack_code = await _pack_for(db, user.company_id, meeting.meeting_type)
    wanted = fragments or ["notice", "minutes_narration", "attendance"]
    general = meeting.meeting_type in GENERAL_MEETINGS

    chair = next((name for row, name in attendance if row.is_chairperson), "the Chairperson")
    ordinal = _ordinal(meeting.serial_no or 1)
    form_data = {
        "meeting_no": ordinal,
        "meeting_date": india_time(meeting.scheduled_at).strftime("%d %B %Y"),
        "meeting_time": india_time(meeting.scheduled_at).strftime("%I:%M %p").lstrip("0"),
        "venue": meeting.venue or "the registered office",
        "notice_date": (meeting.notice_sent_on or date.today()).strftime("%d %B %Y"),
        "chairperson": chair,
        "fy_label": meeting.fy,
        "meeting_label": _type_label(meeting.meeting_type),
    }
    if general:
        # r.20(4): remote e-voting closes at 5 p.m. on the day before the meeting.
        form_data["evoting_end"] = (india_time(meeting.scheduled_at).date() - timedelta(days=1)).strftime("%d %B %Y")
        form_data.update({k: str(v) for k, v in (values or {}).items() if k in PAPER_VALUES and v})

    agenda_payload = [agenda_row(a) for a in agenda]
    # Names for everyone the items mention, including directors who have since left office.
    people = {str(row.person_id): name for row, name in attendance}
    named = {
        str(r["person_id"])
        for a in agenda_payload
        for r in [*(a.get("interests") or []), *(a.get("dissents") or [])]
    } - set(people)
    if named:
        people.update(
            (str(pid), name)
            for pid, name in (
                await db.execute(
                    select(SecretarialPerson.id, SecretarialPerson.full_name).where(
                        SecretarialPerson.id.in_([uuid.UUID(i) for i in named])
                    )
                )
            ).all()
        )
    minutes_args = {
        "people": people,
        # s.184(2) as it applies to a private company (G.S.R. 464(E)): an interested director may take part.
        "private": entity.kind == "company" and entity.entity_class in ("private", "opc"),
        "body": {"board": "Board", "committee": "Committee"}.get(meeting.meeting_type, "meeting"),
    }

    made: list[SecretarialDocument] = []
    for fragment in wanted:
        # The agenda is appended as blocks rather than substituted as a string, so it
        # renders as a real numbered list in every output format.
        annex: list[dict[str, Any]] = []
        if fragment == "notice":
            extra = block_lib.agenda_blocks(agenda_payload, style="notice", general=general)
            if general:
                annex = block_lib.explanatory_statement_blocks(agenda_payload)
        elif fragment == "minutes_narration":
            extra = block_lib.agenda_blocks(agenda_payload, style="minutes", general=general, **minutes_args)
            if not general:
                extra = block_lib.attendance_note_blocks([(name, row.status) for row, name in attendance]) + extra
        elif fragment == "proxy_form":
            extra = _resolution_table(agenda_payload, with_votes=False)
        elif fragment in ("scrutinizer_report", "voting_results"):
            extra = _resolution_table(agenda_payload, with_votes=True)
        elif fragment == "attendance":
            extra = [
                {
                    "type": "table",
                    "columns": ["Sr.", "Name", "Status", "Signature"],
                    "rows": [
                        [str(i), name, row.status.replace("_", " ").title(), ""]
                        for i, (row, name) in enumerate(attendance, start=1)
                    ],
                }
            ]
        else:
            extra = []

        titles = {
            "notice": f"Notice — {ordinal} {_type_label(meeting.meeting_type)}",
            "minutes_narration": f"Minutes — {ordinal} {_type_label(meeting.meeting_type)}",
            "attendance": f"Attendance — {ordinal} {_type_label(meeting.meeting_type)}",
            **{k: f"{v} — {ordinal} {_type_label(meeting.meeting_type)}" for k, v in _PAPER_TITLES.items()},
        }

        doc = await document_service.generate(
            db,
            user,
            entity_id=entity.id,
            pack_code=pack_code,
            fragment=fragment,
            form_data=form_data,
            extra_blocks=extra,
            annex_blocks=annex,
            title=titles.get(fragment),
            source_doctype=_DOCTYPE,
            source_id=meeting.id,
            document_date=india_time(meeting.scheduled_at).date(),
            commit=False,
        )
        made.append(doc)

    await db.commit()
    return made


def _ordinal(n: int) -> str:
    if 10 <= n % 100 <= 20:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def _type_label(meeting_type: str) -> str:
    return {
        "board": "Board Meeting",
        "committee": "Committee Meeting",
        "agm": "Annual General Meeting",
        "egm": "Extraordinary General Meeting",
        "partners": "Meeting of Partners",
    }.get(meeting_type, "Meeting")


# --- Lifecycle --------------------------------------------------------------------


async def transition(
    db: AsyncSession,
    meeting_id: uuid.UUID,
    target: str,
    user: CurrentUser,
    *,
    on_date: date | None = None,
    pages: int = 1,
) -> SecretarialMeeting:
    """Advance the meeting. The only place minutes numbers are allocated."""
    assert user.company_id is not None
    meeting = await get_meeting(db, meeting_id, user.company_id)
    _require_transition(meeting, target)
    before = serialize_document(meeting)
    today = on_date or date.today()

    if target == "scheduled":
        meeting.notice_sent_on = meeting.notice_sent_on or today
        check = ss_dates.notice_compliance(
            scheduled_on=india_time(meeting.scheduled_at).date(),
            sent_on=meeting.notice_sent_on,
            meeting_type=meeting.meeting_type,
            shorter_notice=meeting.shorter_notice,
        )
        if check["status"] == "short":
            raise ValidationError(str(check["message"]), field="notice_sent_on")

    elif target == "held":
        # `on_date` is honoured here, not just on the notice and minutes steps. A meeting
        # is routinely marked held some days after it happened — while writing the minutes
        # — and stamping it with today would put the wrong date on the minute book and
        # start the SS-1 fifteen/thirty-day clocks from the wrong day. The scheduled
        # time of day is kept, since that is the time the notice named.
        if meeting.held_at is None:
            meeting.held_at = (
                datetime.combine(on_date, india_time(meeting.scheduled_at).timetz())
                if on_date is not None
                else datetime.now(UTC)
            )
        draft_due, signed_due = ss_dates.minutes_deadlines(india_time(meeting.held_at).date())
        meeting.minutes_draft_due_on = draft_due
        meeting.minutes_signed_due_on = signed_due

    elif target == "minutes_draft":
        meeting.minutes_draft_on = meeting.minutes_draft_on or today

    elif target == "minutes_signed":
        if meeting.minutes_entry_no is None:
            scope = ss_dates.scope_for(meeting.meeting_type, meeting.committee_id)
            entry, page_from, page_to = await ss_dates.allocate_minutes_number(
                db,
                company_id=user.company_id,
                entity_id=meeting.entity_id,
                scope=scope,
                pages=pages,
            )
            meeting.minutes_entry_no = entry
            meeting.minutes_page_from = page_from
            meeting.minutes_page_to = page_to
        meeting.minutes_signed_on = meeting.minutes_signed_on or today
        from app.models.secretarial import SecretarialEntity
        from app.services.secretarial import events as events_service

        entity = await db.get(SecretarialEntity, meeting.entity_id)
        if entity is not None:
            await events_service.on_minutes_signed(db, user, entity, meeting)

    meeting.status = target
    meeting.modified_by = user.id
    await db.flush()

    await log_audit(
        db,
        doctype=_DOCTYPE,
        document_id=meeting.id,
        action="SUBMIT" if target != "cancelled" else "CANCEL",
        user_id=user.id,
        company_id=user.company_id,
        data_before=before,
        data_after=serialize_document(meeting),
    )
    await db.commit()
    if target == "held" and meeting.meeting_type == "agm":
        # The AGM-linked filings (AOC-4, MGT-7, the Board's report) count from the day it was
        # actually held, not from the last day the Act allowed.
        from app.services.secretarial import compliance as compliance_service

        await compliance_service.refresh_for_agm(db, user, meeting)
    return meeting


async def compliance_panel(
    db: AsyncSession, meeting_id: uuid.UUID, company_id: uuid.UUID
) -> dict[str, Any]:
    """The SS-1/SS-2 panel: notice, minutes deadlines, numbering, meeting gap."""
    meeting = await get_meeting(db, meeting_id, company_id)
    scope = ss_dates.scope_for(meeting.meeting_type, meeting.committee_id)
    next_entry, next_page = await ss_dates.peek_minutes_number(
        db, company_id=company_id, entity_id=meeting.entity_id, scope=scope
    )

    previous = (
        await db.execute(
            select(func.max(SecretarialMeeting.scheduled_at)).where(
                SecretarialMeeting.entity_id == meeting.entity_id,
                SecretarialMeeting.meeting_type == meeting.meeting_type,
                SecretarialMeeting.scheduled_at < meeting.scheduled_at,
                SecretarialMeeting.status.notin_(("cancelled", "draft")),
            )
        )
    ).scalar_one_or_none()

    return {
        "notice": ss_dates.notice_compliance(
            scheduled_on=india_time(meeting.scheduled_at).date(),
            sent_on=meeting.notice_sent_on,
            meeting_type=meeting.meeting_type,
            shorter_notice=meeting.shorter_notice,
        ),
        "minutes": ss_dates.minutes_compliance(
            held_on=india_time(meeting.held_at).date() if meeting.held_at else None,
            draft_on=meeting.minutes_draft_on,
            signed_on=meeting.minutes_signed_on,
        ),
        "minutes_book": {
            "scope": scope,
            "allocated_entry_no": meeting.minutes_entry_no,
            "allocated_pages": (
                f"{meeting.minutes_page_from}-{meeting.minutes_page_to}"
                if meeting.minutes_page_from
                else None
            ),
            "next_entry_no": next_entry,
            "next_page_no": next_page,
        },
        "gap_warning": ss_dates.gap_warning(
            india_time(previous).date() if previous else None, india_time(meeting.scheduled_at).date()
        ),
        "quorum": {"required": meeting.quorum_required, "met": meeting.quorum_met},
        "items": await item_quorum_checks(db, meeting),
        "board_powers": await board_power_checks(db, meeting),
    }


async def board_power_checks(db: AsyncSession, meeting: SecretarialMeeting) -> list[dict[str, Any]]:
    """Board items typed by hand that read as a matter of s.179(3) or Rule 8 of the Meetings of Board Rules.

    Such a matter is decided only at a meeting of the Board, and a company that is not private files the
    resolution in MGT-14 within thirty days (s.117(3)(g); private companies are exempt by G.S.R. 464(E)). A
    library entry carries this in its published data; an item typed by hand is read from its words, the
    same keyword check that blocks a circular, so it can be wrong both ways and says so."""
    if meeting.meeting_type != "board":
        return []
    from app.services.secretarial import eligibility
    from app.services.secretarial.resolution_library import LIBRARY_PREFIX, PRIVATE_CLASSES

    entity = await db.get(SecretarialEntity, meeting.entity_id)
    if entity is None or entity.kind != "company":
        return []
    rows = (
        await db.execute(
            select(SecretarialAgendaItem)
            .where(SecretarialAgendaItem.meeting_id == meeting.id)
            .order_by(SecretarialAgendaItem.seq)
        )
    ).scalars().all()
    out = []
    for a in rows:
        if (a.pack_code or "").startswith(LIBRARY_PREFIX) or not a.resolution_text:
            continue
        hits = eligibility.matters(a.title, a.resolution_text, a.body)
        if not hits:
            continue
        if entity.entity_class in PRIVATE_CLASSES:
            mgt14 = None
        elif entity.entity_class == "public":
            mgt14 = "s.117(3)(g)"
        else:
            mgt14 = "s.117(3)(g); not needed if the company is private (G.S.R. 464(E)), confirm"
        out.append({
            "seq": a.seq,
            "title": a.title,
            "matters": hits,
            "mgt14": mgt14,
            "note": (
                "Read from the item's words: it reads as "
                + "; ".join(f"{h['matter']} ({h['reference']})" for h in hits)
                + ". Pass it at this meeting, not by circulation."
                + (f" MGT-14 is due within thirty days ({mgt14}); signing the minutes raises the row." if mgt14 else
                   " A private company does not file it in MGT-14 (G.S.R. 464(E)), so long as it is not in default "
                   "in filing its financial statements or annual return (as amended on 13 June 2017).")
                + (" Wrong match? Insert the library entry instead, or close the MGT-14 row with a note." if mgt14 else
                   " Wrong match? Insert the library entry instead.")
            ),
        })
    return out


async def item_quorum_checks(db: AsyncSession, meeting: SecretarialMeeting) -> list[dict[str, Any]]:
    """The quorum item by item, for the items in which a director was interested.

    An interested director is not reckoned for the quorum on that item (SS-1), and where the
    interested directors are two-thirds or more of the board's total strength, the quorum is the
    directors present who are not interested, being not less than two (s.174(3)). A private company
    may count an interested director after disclosure, and let them take part (G.S.R. 464(E)); in any
    other company a director who stayed on an item they were interested in is flagged, because
    s.184(2) bars it for the interests it covers."""
    if meeting.meeting_type not in _BOARD_LIKE:
        return []
    items = [
        a for a in (
            await db.execute(
                select(SecretarialAgendaItem)
                .where(SecretarialAgendaItem.meeting_id == meeting.id)
                .order_by(SecretarialAgendaItem.seq)
            )
        ).scalars()
        if a.interests
    ]
    if not items:
        return []
    entity = await db.get(SecretarialEntity, meeting.entity_id)
    private = entity is not None and entity.kind == "company" and entity.entity_class in ("private", "opc")
    strength = len(await eligible_participants(db, meeting))
    present = {
        str(r.person_id)
        for r in (
            await db.execute(
                select(SecretarialAttendance).where(SecretarialAttendance.meeting_id == meeting.id)
            )
        ).scalars()
        if r.status in ("present", "video")
    }
    quorum = meeting.quorum_required or _default_quorum(strength)
    out = []
    for a in items:
        interested = {str(r["person_id"]) for r in a.interests or []}
        withdrew = {str(r["person_id"]) for r in a.interests or [] if r.get("withdrew", True)}
        stayed = (interested - withdrew) & present
        warnings: list[str] = []
        if private:
            counted, required = present - withdrew, quorum
            basis = "a private company may count an interested director after disclosure (G.S.R. 464(E))"
        elif strength and len(interested) * 3 >= 2 * strength:
            counted, required = present - interested, 2
            basis = (
                "the interested directors are two-thirds or more of the board, so the quorum is the "
                "directors present who are not interested, being not less than two (s.174(3))"
            )
        else:
            counted, required = present - interested, quorum
            basis = "an interested director is not counted for the quorum on the item (SS-1)"
            if stayed:
                warnings.append(
                    "a director interested in this item stayed for it; s.184(2) bars that where they hold "
                    "more than 2% of, or are promoter, manager or CEO of, the other body corporate, or a "
                    "partner, owner or member of the other firm or entity; confirm"
                )
        met = len(counted) >= required
        if not met:
            warnings.insert(
                0,
                f"{len(counted)} director(s) counted for the quorum on this item, {required} needed: {basis}",
            )
        out.append(
            {
                "seq": a.seq,
                "title": a.title,
                "interested": len(interested),
                "counted_for_quorum": len(counted),
                "quorum_required": required,
                "quorum_met": met,
                "basis": basis,
                "warnings": warnings,
            }
        )
    return out


async def update_meeting(
    db: AsyncSession,
    meeting_id: uuid.UUID,
    patch: dict[str, Any],
    user: CurrentUser,
) -> SecretarialMeeting:
    """Edit a meeting's particulars, keeping the statutory clock honest.

    Two things a blind ``setattr`` loop got wrong. Once the minutes are signed the row
    *is* the minute book, so it stops being editable — a correction there is a fresh
    entry, not a quiet overwrite. And moving the date has to move the notice and minutes
    deadlines with it; leaving them frozen at values computed for the old date turns the
    SS panel into a green light that means nothing.
    """
    assert user.company_id is not None
    meeting = await get_meeting(db, meeting_id, user.company_id)

    if meeting.status in ("minutes_signed", "closed", "cancelled"):
        raise ValidationError(
            f"This meeting is {meeting.status.replace('_', ' ')} and can no longer be edited. "
            "Record a correction at the next meeting instead."
        )

    before = serialize_document(meeting)
    for field, value in patch.items():
        setattr(meeting, field, value)

    if "scheduled_at" in patch and patch["scheduled_at"] is not None:
        scheduled_on = india_time(meeting.scheduled_at).date()
        draft_due, signed_due = ss_dates.minutes_deadlines(scheduled_on)
        meeting.notice_due_on = ss_dates.notice_due_on(scheduled_on, meeting.meeting_type)
        meeting.minutes_draft_due_on = draft_due
        meeting.minutes_signed_due_on = signed_due

    meeting.modified_by = user.id
    await db.flush()
    await log_audit(
        db,
        doctype=_DOCTYPE,
        document_id=meeting.id,
        action="UPDATE",
        user_id=user.id,
        company_id=user.company_id,
        data_before=before,
        data_after=serialize_document(meeting),
    )
    await db.commit()
    return meeting


async def entity_names(
    db: AsyncSession, entity_ids: set[uuid.UUID]
) -> dict[uuid.UUID, str]:
    """Entity id → name, for list rows that span more than one client."""
    if not entity_ids:
        return {}
    rows = await db.execute(
        select(SecretarialEntity.id, SecretarialEntity.entity_name).where(
            SecretarialEntity.id.in_(entity_ids)
        )
    )
    return {row.id: row.entity_name for row in rows}


async def list_meetings(
    db: AsyncSession,
    company_id: uuid.UUID,
    *,
    entity_id: uuid.UUID | None = None,
    fy: str | None = None,
    meeting_type: str | None = None,
    status: str | None = None,
    page: int = 1,
    page_size: int = 50,
) -> tuple[list[SecretarialMeeting], int]:
    stmt = select(SecretarialMeeting).where(SecretarialMeeting.company_id == company_id)
    if entity_id:
        stmt = stmt.where(SecretarialMeeting.entity_id == entity_id)
    # Plan §8.1: a delegated user sees only the entities their grant named.
    stmt = await scope_entities(db, stmt, SecretarialMeeting.entity_id, company_id)
    if fy:
        stmt = stmt.where(SecretarialMeeting.fy == fy)
    if meeting_type:
        stmt = stmt.where(SecretarialMeeting.meeting_type == meeting_type)
    if status:
        stmt = stmt.where(SecretarialMeeting.status == status)
    return await paginate(db, stmt.order_by(SecretarialMeeting.scheduled_at.desc()), page, page_size)
