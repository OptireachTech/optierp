"""Event-driven obligations — the calendar rows the financial-year sweep cannot create.

``compliance.generate_calendar`` schedules what recurs with the year. DIR-12 (a director joined
or left), INC-22 (the office moved), CHG-1/CHG-4 (a charge was created or satisfied), BEN-2
(a significant beneficial owner declared), ADT-1 (an auditor was appointed), MGT-14, SH-7 and
INC-28 all fall due because something *happened*, so they were rules with no date and nothing
ever raised them. This module is the consumer those rules never had.

Design decisions, because each has a cheaper wrong alternative:

* **One row per occurrence.** The calendar's unique key is (entity, rule_code, fy). Two directors
  appointed in one year need two DIR-12 rows, so an event row is stored under the code
  ``DIR-12:<event date>-<source id>``. Nothing needs a schema change, and the same event can never
  raise two rows.
* **Only rules a reviewer has published.** An unreviewed rule produces nothing here either, for the
  same reason it produces nothing in the sweep.
* **Never silent about a missing rule.** The caller is told nothing was raised (``None``) so a
  hook can skip quietly, but an explicit request through the API says why it refused.
* **The due date is the statutory window from the event** and lives in one table, ``EVENT_RULES``,
  so a reviewer correcting a window changes one line.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ValidationError
from app.core.security import CurrentUser
from app.models.secretarial import SecretarialComplianceItem, SecretarialEntity
from app.services.secretarial import applicability as applicability_engine
from app.services.secretarial import content as content_service
from app.services.secretarial.common import add_months, current_fy, fy_period


@dataclass(frozen=True)
class EventRule:
    days: int
    label: str  # the event, in words, for the row's note
    section: str
    # Where the Act says "six months" rather than a number of days, calendar months are exact.
    months: int = 0


# Windows from the event, with the section that sets them. Where the Act's window is "30 days" the
# count starts the day after the event, which adding ``days`` to the event date gives.
EVENT_RULES: dict[str, EventRule] = {
    "DIR-12": EventRule(30, "appointment, change or cessation of a director or KMP", "s.170(2); Rule 18 of the Appointment Rules"),
    "INC-22": EventRule(30, "change of the registered office", "s.12(5)"),
    "CHG-1": EventRule(30, "creation or modification of a charge", "s.77(1)"),
    "CHG-4": EventRule(30, "satisfaction of a charge", "s.82(1)"),
    "BEN-2": EventRule(30, "receipt of a declaration of significant beneficial ownership", "s.90(4); Rule 4 of the SBO Rules"),
    "ADT-1": EventRule(15, "appointment of an auditor", "s.139(1) read with Rule 4"),
    "MGT-14": EventRule(30, "passing of a resolution that has to be filed", "s.117(1)"),
    "SH-7": EventRule(30, "increase of authorised share capital", "s.64(1)"),
    "INC-28": EventRule(30, "an order of the Tribunal or Authority", "s.232; Rule 25 of the Compromises Rules"),
    "KMP-VACANCY": EventRule(0, "a vacancy in a key managerial post", "s.203(4)", months=6),
    "FIRST-BOARD-MEETING": EventRule(30, "incorporation", "s.173(1)"),
}

# The sweep skips these: they are raised by an event, not by the year turning. (ADT-1 used to be
# added every year and waived in most; the Act asks for it after an appointment.)
EVENT_ONLY_CODES = frozenset(EVENT_RULES)

_CODE_MAX = 60


def event_code(rule_code: str, event_on: date, source_id: uuid.UUID | str | None) -> str:
    """The calendar ``rule_code`` of one occurrence, short enough for the column."""
    tail = f"{event_on:%Y%m%d}"
    if source_id:
        tail += "-" + str(source_id).replace("-", "")[:8]
    return f"{rule_code}:{tail}"[:_CODE_MAX]


async def raise_event_item(
    db: AsyncSession,
    user: CurrentUser,
    entity: SecretarialEntity,
    rule_code: str,
    *,
    event_on: date,
    source_id: uuid.UUID | str | None = None,
    detail: str | None = None,
    strict: bool = False,
) -> SecretarialComplianceItem | None:
    """Put one event-driven obligation on the entity's calendar.

    Idempotent per (rule, event date, source). Returns ``None`` when there is nothing to raise —
    the rule is not published, or does not apply to this kind of entity — unless ``strict``, in
    which case that is an error the caller can show.
    """
    assert user.company_id is not None
    spec = EVENT_RULES.get(rule_code)
    if spec is None:
        raise ValidationError(f"'{rule_code}' is not an event-driven obligation", field="rule_code")

    rules = await content_service.published_rules(db, user.company_id)
    rule = next((r for r in rules if r.code == rule_code), None)
    if rule is None:
        if strict:
            raise ValidationError(
                f"{rule_code} has not been reviewed and published, so it cannot be put on the calendar. "
                "Publish it under Statutory content review first.",
                field="rule_code",
            )
        return None

    verdict, reasons = applicability_engine.evaluate(
        rule.applicability, applicability_engine.build_context(entity, None)
    )
    if verdict == applicability_engine.Verdict.NOT_APPLICABLE:
        if strict:
            raise ValidationError(
                f"{rule_code} does not apply to {entity.entity_name}: {'; '.join(reasons)}",
                field="rule_code",
            )
        return None

    code = event_code(rule_code, event_on, source_id)
    fy = current_fy(event_on, entity.fy_end_mmdd)
    existing = await db.scalar(
        select(SecretarialComplianceItem).where(
            SecretarialComplianceItem.entity_id == entity.id,
            SecretarialComplianceItem.rule_code == code,
            SecretarialComplianceItem.fy == fy,
        )
    )
    if existing is not None:
        return existing

    period_start, period_end = fy_period(fy, entity.fy_end_mmdd)
    due_on = add_months(event_on, spec.months) if spec.months else event_on + timedelta(days=spec.days)
    window = f"{spec.months} months" if spec.months else f"{spec.days} days"
    note = f"Raised by {spec.label} on {event_on.isoformat()}; due within {window} ({spec.section})."
    if detail:
        note = f"{detail}. {note}"
    item = SecretarialComplianceItem(
        company_id=user.company_id,
        entity_id=entity.id,
        rule_id=rule.id,
        rule_code=code,
        title=f"{rule.title} — {detail}" if detail else rule.title,
        form_code=rule.form_code,
        act_section=" ".join(filter(None, [rule.act, rule.section])) or None,
        fy=fy,
        period_start=period_start,
        period_end=period_end,
        due_on=due_on,
        status="overdue" if due_on < date.today() else "upcoming",
        notes=note,
        owner=user.id,
        modified_by=user.id,
    )
    db.add(item)
    await db.flush()
    return item


async def on_appointment(
    db: AsyncSession, user: CurrentUser, entity: SecretarialEntity, appointment, person_name: str, *, ceased: bool
) -> None:
    """DIR-12 for a director or KMP joining or leaving. A designated partner's change is Form 4, which
    is not a rule here, so it is left alone rather than mislabelled."""
    if entity.kind != "company" or appointment.role_type not in ("director", "kmp", "secretary"):
        return
    when = appointment.ceased_on if ceased else appointment.appointed_on
    if when is None:
        return
    verb = "ceased" if ceased else "appointed"
    await raise_event_item(
        db,
        user,
        entity,
        "DIR-12",
        event_on=when,
        source_id=f"{appointment.id}{'c' if ceased else 'a'}",
        detail=f"{person_name} {verb} as {appointment.role_type.replace('_', ' ')}",
    )
    # A KMP post left empty has its own, longer, clock: the Board must fill it.
    if ceased and appointment.role_type in ("kmp", "secretary"):
        await raise_event_item(
            db,
            user,
            entity,
            "KMP-VACANCY",
            event_on=when,
            source_id=f"{appointment.id}v",
            detail=f"{person_name} left the post of {appointment.designation or appointment.role_type}",
        )


async def on_registered_office_change(
    db: AsyncSession, user: CurrentUser, entity: SecretarialEntity, *, changed_on: date | None = None
) -> None:
    if entity.kind != "company":
        return
    await raise_event_item(
        db, user, entity, "INC-22", event_on=changed_on or date.today(),
        source_id=uuid.uuid4(), detail="Registered office changed",
    )


async def on_register_row(
    db: AsyncSession, user: CurrentUser, entity: SecretarialEntity, row, *, before: dict | None = None
) -> None:
    """Hooks for the registers that carry an event: charges, beneficial owners, auditors.

    ``before`` is the row's values prior to an update, so that a date being *filled in* counts as
    the event and an unrelated edit to the same row does not raise anything a second time (the
    per-source key makes a repeat harmless anyway)."""
    name = type(row).__name__
    if name == "SecretarialCharge":
        if row.created_on:
            await raise_event_item(
                db, user, entity, "CHG-1", event_on=row.created_on, source_id=row.id,
                detail=f"Charge in favour of {row.holder_name}",
            )
        if row.satisfied_on:
            await raise_event_item(
                db, user, entity, "CHG-4", event_on=row.satisfied_on, source_id=row.id,
                detail=f"Satisfaction of charge to {row.holder_name}",
            )
    elif name == "SecretarialBeneficialOwner":
        # Only a *significant* beneficial owner's declaration reaches BEN-2.
        if str(row.classification).lower() in ("sbo", "ubo") and (row.declared_on or row.valid_from):
            await raise_event_item(
                db, user, entity, "BEN-2", event_on=row.declared_on or row.valid_from,
                source_id=row.id, detail=f"Declaration by {row.person_name}",
            )
    elif name == "SecretarialAuditor":
        if row.appointed_on and getattr(row, "auditor_type", "statutory") == "statutory":
            await raise_event_item(
                db, user, entity, "ADT-1", event_on=row.appointed_on, source_id=row.id,
                detail=f"Appointment of {row.firm_name}",
            )


async def on_minutes_signed(
    db: AsyncSession, user: CurrentUser, entity: SecretarialEntity, meeting
) -> int:
    """MGT-14 for every *special* resolution recorded in signed minutes (s.117(3)(a)).

    Minutes are what record that a resolution passed, so this runs when they are signed, not when the
    agenda is drafted. An item the minutes mark as not passed raises nothing; ordinary and board
    resolutions raise nothing either - a board resolution reaches MGT-14 only for the s.179(3) list,
    which the module cannot tell from the item, so the CS adds those from the calendar.
    Returns how many rows were raised."""
    from app.models.secretarial import SecretarialAgendaItem

    if entity.kind != "company":
        return 0
    held = (meeting.held_at.date() if meeting.held_at else None) or meeting.scheduled_at.date()
    items = (
        await db.execute(
            select(SecretarialAgendaItem).where(
                SecretarialAgendaItem.meeting_id == meeting.id,
                SecretarialAgendaItem.resolution_kind == "special",
            )
        )
    ).scalars().all()
    raised = 0
    for item in items:
        if item.is_passed is False:
            continue
        row = await raise_event_item(
            db, user, entity, "MGT-14", event_on=held, source_id=item.id,
            detail=f"Special resolution: {item.title[:80]}",
        )
        raised += 1 if row is not None else 0
    return raised


async def on_entity_created(db: AsyncSession, user: CurrentUser, entity: SecretarialEntity) -> None:
    """The first board meeting, for a company that has only just been incorporated. A company
    onboarded years after incorporation must not be told it is overdue for a meeting it has
    long since held, so only a recent incorporation raises it."""
    if entity.kind != "company" or not entity.incorporated_on:
        return
    if entity.incorporated_on < date.today() - timedelta(days=90):
        return
    await raise_event_item(
        db, user, entity, "FIRST-BOARD-MEETING", event_on=entity.incorporated_on,
        source_id=entity.id, detail="First board meeting",
    )
