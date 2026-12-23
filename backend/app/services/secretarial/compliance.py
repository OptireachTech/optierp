"""The compliance calendar — generation, status, and the reminder sweep.

Generation is deliberately conservative. It **inserts** rows that do not exist and
refreshes the due date of rows nobody has touched; it never overwrites a status, an
assignee or an SRN. Re-running it after a rule's due date is corrected therefore fixes
the untouched rows and leaves work in progress alone, which is the only behaviour that
makes a "regenerate" button safe to press.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError, ValidationError
from app.core.logging import get_logger
from app.core.security import CurrentUser
from app.models.secretarial import (
    SecretarialComplianceItem,
    SecretarialComplianceReminder,
    SecretarialEntity,
    SecretarialMeeting,
    SecretarialSettings,
)
from app.models.secretarial.compliance import CLOSED_STATUSES, DEFAULT_REMINDER_OFFSETS
from app.schemas.secretarial import (
    ComplianceItemUpdate,
    GenerateCalendarIn,
    GenerateCalendarResult,
)
from app.services.audit import log_audit, serialize_document
from app.services.secretarial import applicability as applicability_engine
from app.services.secretarial import content as content_service
from app.services.secretarial import financial_facts as facts_service
from app.services.secretarial import approvals
from app.services.secretarial import events as events_service
from app.services.secretarial.common import (
    add_months,
    compute_due_date,
    current_fy,
    fy_period,
    get_entity,
    parse_fy,
    scope_entities,
    enforce_entity_access,
)

logger = get_logger(__name__)

_DOCTYPE = "Secretarial Compliance Item"

# The note the engine writes on a row whose applicability it could not settle. It is the engine's
# own, so the engine may retire it once the figures arrive; anything a person typed is left alone.
UNDECIDED_NOTE = "Applicability could not be decided automatically"

# s.2(85) read with the Companies (Specification of Definitions Details) Rules: a small company is a
# private company whose paid-up capital is at most Rs 4 crore and turnover at most Rs 40 crore (and
# which is neither a holding nor a subsidiary company, nor a section 8 company - the module cannot see
# group structure from here, so that part is left to the reviewing CS and said in the row's note).
SMALL_PAID_UP = 40_000_000
SMALL_TURNOVER = 400_000_000
# The XBRL rules reach listed companies, and unlisted ones with paid-up capital of Rs 5 crore or more
# or turnover of Rs 100 crore or more. Flagged for the reviewing CS: these are the module's reading of
# the rules, not a copy of a notification.
XBRL_PAID_UP = 50_000_000
XBRL_TURNOVER = 1_000_000_000

_AGM_HELD_STATUSES = ("held", "minutes_draft", "minutes_signed", "closed")


def _num(value) -> float | None:
    try:
        return None if value is None else float(value)
    except (TypeError, ValueError):
        return None


def size_verdict(
    rule_code: str, entity: SecretarialEntity, facts: dict, in_group: bool = False
) -> tuple[str, list[str]] | None:
    """Overrides for the two rules whose applicability turns on the size of the company.

    Returns ``None`` when the rule is decided by its own predicate. The three-way answer is kept:
    a figure that has not been entered gives *cannot tell*, never a silent exemption.
    """
    V = applicability_engine.Verdict
    paid_up, turnover = _num(facts.get("paid_up_capital")), _num(facts.get("turnover"))

    if rule_code in ("MGT-7", "MGT-7A") and entity.kind == "company" and entity.entity_class == "private":
        if in_group:
            # s.2(85): a holding or subsidiary company is never a small company, whatever its size.
            note = "the group register shows a holding or subsidiary relationship, so it is not a small company"
            return (V.NOT_APPLICABLE if rule_code == "MGT-7A" else V.APPLIES), [note]
        if paid_up is not None and turnover is not None:
            small = paid_up <= SMALL_PAID_UP and turnover <= SMALL_TURNOVER
            note = (
                f"paid-up capital {paid_up:,.0f} and turnover {turnover:,.0f} against the small-company "
                f"limits of {SMALL_PAID_UP:,} and {SMALL_TURNOVER:,} (the group register shows no holding "
                "or subsidiary link)"
            )
            if (rule_code == "MGT-7A") == small:
                return V.APPLIES, [note]
            return V.NOT_APPLICABLE, [note]
        if rule_code == "MGT-7A":
            return V.NOT_APPLICABLE, ["paid-up capital or turnover not entered, so MGT-7 is shown"]
        return V.UNKNOWN, [
            "paid-up capital or turnover is not entered; if the company is a small company "
            f"(paid-up up to {SMALL_PAID_UP:,}, turnover up to {SMALL_TURNOVER:,}) file MGT-7A instead"
        ]

    if rule_code == "AOC-4-XBRL" and entity.kind == "company":
        if entity.is_listed:
            return V.APPLIES, ["a listed company"]
        if paid_up is None and turnover is None:
            return V.UNKNOWN, [
                f"paid-up capital and turnover are not entered (XBRL applies from {XBRL_PAID_UP:,} "
                f"paid-up or {XBRL_TURNOVER:,} turnover)"
            ]
        if (paid_up or 0) >= XBRL_PAID_UP or (turnover or 0) >= XBRL_TURNOVER:
            return V.APPLIES, ["paid-up capital or turnover is at or above the XBRL threshold"]
        if paid_up is None or turnover is None:
            return V.UNKNOWN, ["one of paid-up capital and turnover is not entered"]
        return V.NOT_APPLICABLE, ["paid-up capital and turnover are both below the XBRL thresholds"]

    return None


async def _in_group(
    db: AsyncSession, entity: SecretarialEntity, period_start: date, period_end: date
) -> bool:
    """Is the company a holding, subsidiary or fellow subsidiary at any point in the year?

    Read from the group register. An empty register proves nothing (most groups are not recorded),
    so this can only ever rule a company *out* of the small-company relief, never into it."""
    from app.models.secretarial import SecretarialGroupLink

    hit = await db.scalar(
        select(SecretarialGroupLink.id).where(
            SecretarialGroupLink.entity_id == entity.id,
            SecretarialGroupLink.relation.in_(("holding", "subsidiary", "fellow_subsidiary")),
            SecretarialGroupLink.valid_from <= period_end,
            (SecretarialGroupLink.valid_to.is_(None)) | (SecretarialGroupLink.valid_to >= period_start),
        ).limit(1)
    )
    return hit is not None


async def held_agm_date(
    db: AsyncSession, entity: SecretarialEntity, period_end: date
) -> date | None:
    """The date the AGM for the year ending ``period_end`` was actually held, if it has been.

    The first AGM held after the year closed, within fifteen months of it - late is still *that*
    year's AGM, and a meeting inside the year belongs to the year before."""
    rows = (
        await db.execute(
            select(SecretarialMeeting.held_at)
            .where(
                SecretarialMeeting.entity_id == entity.id,
                SecretarialMeeting.meeting_type == "agm",
                SecretarialMeeting.status.in_(_AGM_HELD_STATUSES),
                SecretarialMeeting.held_at.is_not(None),
            )
            .order_by(SecretarialMeeting.held_at)
        )
    ).scalars().all()
    limit = add_months(period_end, 15)
    for held_at in rows:
        d = held_at.date()
        if period_end < d <= limit:
            return d
    return None


async def refresh_for_agm(db: AsyncSession, user: CurrentUser, meeting: SecretarialMeeting) -> int:
    """An AGM has just been held: move the AGM-linked deadlines of its year onto the real date.

    Reuses the sweep, which only touches rows nobody has started, so work in progress keeps its date.
    Returns the number of rows refreshed."""
    if meeting.meeting_type != "agm" or meeting.held_at is None:
        return 0
    entity = await db.get(SecretarialEntity, meeting.entity_id)
    if entity is None:
        return 0
    held = meeting.held_at.date()
    # The financial year that closed most recently before the meeting.
    start, _ = fy_period(current_fy(held, entity.fy_end_mmdd), entity.fy_end_mmdd)
    fy = current_fy(start - timedelta(days=1), entity.fy_end_mmdd)
    result = await generate_calendar(db, GenerateCalendarIn(fy=fy, entity_id=entity.id), user)
    return result.items_refreshed


# Statuses the sweep is allowed to move automatically. Anything a human has picked
# up (in_progress, pending_review, filed…) is left alone.
_AUTO_STATUSES = ("upcoming", "due", "overdue")


async def generate_calendar(
    db: AsyncSession, payload: GenerateCalendarIn, user: CurrentUser
) -> GenerateCalendarResult:
    assert user.company_id is not None
    parse_fy(payload.fy)  # reject a malformed year before touching any entity

    if payload.entity_id:
        entities = [await get_entity(db, payload.entity_id, user.company_id)]
    else:
        entities = list(
            (
                await db.execute(
                    select(SecretarialEntity).where(
                        SecretarialEntity.company_id == user.company_id,
                        SecretarialEntity.status == "active",
                    )
                )
            )
            .scalars()
            .all()
        )

    rules = await content_service.published_rules(db, user.company_id)
    all_rules = await content_service.list_rules(db, user.company_id)
    unpublished = len([r for r in all_rules if r.review_status != "published"])

    created = refreshed = skipped = 0
    unknown_applicability: list[str] = []

    for entity in entities:
        period_start, period_end = fy_period(payload.fy, entity.fy_end_mmdd)

        # Phase 4: thresholds are decided from real numbers where we have them.
        # An entity whose books are in this account gets them derived from the
        # ledger; everyone else from whatever was entered by hand.
        facts = await facts_service.get_facts(db, entity, payload.fy)
        predicate_context = applicability_engine.build_context(entity, facts)
        is_first_fy = bool(
            entity.incorporated_on and period_start <= entity.incorporated_on <= period_end
        )

        existing = {
            row.rule_code: row
            for row in (
                (
                    await db.execute(
                        select(SecretarialComplianceItem).where(
                            SecretarialComplianceItem.company_id == user.company_id,
                            SecretarialComplianceItem.entity_id == entity.id,
                            SecretarialComplianceItem.fy == payload.fy,
                        )
                    )
                )
                .scalars()
                .all()
            )
        }

        agm_held_on = await held_agm_date(db, entity, period_end)
        in_group = await _in_group(db, entity, period_start, period_end)

        for rule in rules:
            if rule.code in events_service.EVENT_ONLY_CODES:
                # Raised when the event happens (events.py), not by the year turning.
                continue
            verdict, reasons = applicability_engine.evaluate(
                rule.applicability, predicate_context
            )
            override = size_verdict(rule.code, entity, facts or {}, in_group)
            if override is not None:
                verdict, reasons = override
            if verdict == applicability_engine.Verdict.NOT_APPLICABLE:
                stale = existing.get(rule.code)
                if stale is not None and (stale.notes or "").startswith(UNDECIDED_NOTE):
                    # Added earlier as "cannot tell"; the figures now say no. Nothing is removed
                    # on the strength of a number moving, but the row must stop saying it is
                    # undecided.
                    stale.notes = (
                        "Now judged not applicable from the figures entered: "
                        + "; ".join(reasons)
                        + " Mark it not applicable if you agree."
                    )
                    stale.modified_by = user.id
                skipped += 1
                continue
            if verdict == applicability_engine.Verdict.UNKNOWN:
                # Never silently exempt a company because a figure is missing —
                # that is how a compliance tool tells someone they owe nothing.
                # The row is created and flagged for a human instead.
                unknown_applicability.append(f"{entity.entity_name}: {rule.code}")
            # An entity incorporated after the year closed has no obligations for it.
            if entity.incorporated_on and entity.incorporated_on > period_end:
                skipped += 1
                continue

            due_on = compute_due_date(
                rule.due_formula,
                period_start=period_start,
                period_end=period_end,
                is_first_fy=is_first_fy,
                agm_held_on=agm_held_on,
            )
            if due_on is None:
                # Event-based rules are created when the event is captured, not here.
                continue

            row = existing.get(rule.code)
            if row is None:
                db.add(
                    SecretarialComplianceItem(
                        company_id=user.company_id,
                        entity_id=entity.id,
                        rule_id=rule.id,
                        rule_code=rule.code,
                        title=rule.title,
                        form_code=rule.form_code,
                        act_section=" ".join(filter(None, [rule.act, rule.section])) or None,
                        fy=payload.fy,
                        period_start=period_start,
                        period_end=period_end,
                        due_on=due_on,
                        status="overdue" if due_on < date.today() else "upcoming",
                        notes=(
                            UNDECIDED_NOTE + ": " + "; ".join(reasons)
                            if verdict == applicability_engine.Verdict.UNKNOWN
                            else None
                        ),
                        owner=user.id,
                        modified_by=user.id,
                    )
                )
                created += 1
            elif row.status in _AUTO_STATUSES and row.due_on != due_on:
                # Only correct rows nobody has started working on.
                row.due_on = due_on
                row.rule_id = rule.id
                row.title = rule.title
                row.modified_by = user.id
                refreshed += 1

            if (
                row is not None
                and verdict == applicability_engine.Verdict.APPLIES
                and (row.notes or "").startswith(UNDECIDED_NOTE)
            ):
                # The doubt that put the flag there has been settled: it applies.
                row.notes = None
                row.modified_by = user.id

    await db.flush()
    await db.commit()

    if unpublished:
        logger.info(
            "secretarial_calendar_unpublished_rules_ignored",
            company_id=str(user.company_id),
            count=unpublished,
        )
    if unknown_applicability:
        logger.info(
            "secretarial_calendar_applicability_unknown",
            company_id=str(user.company_id),
            count=len(unknown_applicability),
        )

    return GenerateCalendarResult(
        fy=payload.fy,
        entities_processed=len(entities),
        rules_evaluated=len(rules),
        items_created=created,
        items_refreshed=refreshed,
        items_skipped_not_applicable=skipped,
        unpublished_rules_ignored=unpublished,
        applicability_unknown=len(unknown_applicability),
    )


async def refresh_statuses(db: AsyncSession, company_id: uuid.UUID, *, on: date | None = None) -> int:
    """Move ``upcoming`` → ``due`` → ``overdue`` as dates pass. Touches nothing else."""
    today = on or date.today()
    rows = (
        (
            await db.execute(
                select(SecretarialComplianceItem).where(
                    SecretarialComplianceItem.company_id == company_id,
                    SecretarialComplianceItem.status.in_(_AUTO_STATUSES),
                )
            )
        )
        .scalars()
        .all()
    )
    changed = 0
    for row in rows:
        if row.due_on < today:
            target = "overdue"
        elif (row.due_on - today).days <= 30:
            target = "due"
        else:
            target = "upcoming"
        if row.status != target:
            row.status = target
            changed += 1
    if changed:
        await db.flush()
        await db.commit()
    return changed


async def list_items(
    db: AsyncSession,
    company_id: uuid.UUID,
    *,
    entity_id: uuid.UUID | None = None,
    fy: str | None = None,
    status: str | None = None,
    open_only: bool = False,
    due_before: date | None = None,
    assigned_to: uuid.UUID | None = None,
    page: int = 1,
    page_size: int = 100,
) -> tuple[list[tuple[SecretarialComplianceItem, str]], int]:
    stmt = (
        select(SecretarialComplianceItem, SecretarialEntity.entity_name)
        .join(SecretarialEntity, SecretarialEntity.id == SecretarialComplianceItem.entity_id)
        .where(SecretarialComplianceItem.company_id == company_id)
    )
    if entity_id:
        stmt = stmt.where(SecretarialComplianceItem.entity_id == entity_id)
    # Plan §8.1: a delegated user sees only the entities their grant named.
    stmt = await scope_entities(db, stmt, SecretarialComplianceItem.entity_id, company_id)
    if fy:
        stmt = stmt.where(SecretarialComplianceItem.fy == fy)
    if status:
        stmt = stmt.where(SecretarialComplianceItem.status == status)
    if open_only:
        stmt = stmt.where(SecretarialComplianceItem.status.notin_(CLOSED_STATUSES))
    if due_before:
        stmt = stmt.where(SecretarialComplianceItem.due_on <= due_before)
    if assigned_to:
        stmt = stmt.where(SecretarialComplianceItem.assigned_to_user_id == assigned_to)

    stmt = stmt.order_by(SecretarialComplianceItem.due_on, SecretarialEntity.entity_name)
    total = (
        await db.execute(select(func.count()).select_from(stmt.order_by(None).subquery()))
    ).scalar_one()
    rows = (await db.execute(stmt.limit(page_size).offset((page - 1) * page_size))).all()
    return [(row[0], row[1]) for row in rows], int(total)


async def get_item(
    db: AsyncSession, item_id: uuid.UUID, company_id: uuid.UUID
) -> SecretarialComplianceItem:
    item = await db.get(SecretarialComplianceItem, item_id)
    if item is None or item.company_id != company_id:
        raise NotFoundError("Compliance item not found")
    await enforce_entity_access(db, item.entity_id, company_id, "Compliance item")
    return item


async def update_item(
    db: AsyncSession, item_id: uuid.UUID, payload: ComplianceItemUpdate, user: CurrentUser
) -> SecretarialComplianceItem:
    assert user.company_id is not None
    item = await get_item(db, item_id, user.company_id)
    data = payload.model_dump(exclude_unset=True)

    target_status = data.get("status", item.status)
    if target_status == "waived" and not (data.get("waived_reason") or item.waived_reason):
        raise ValidationError(
            "Waiving a statutory obligation needs a reason on the record",
            field="waived_reason",
        )
    if target_status == "waived" and item.status != "waived":
        # Waiving says a statutory obligation will not be met and that this was a
        # decision rather than an oversight. Worth a second signature where a firm
        # has asked for one.
        await approvals.guard(
            db,
            action="compliance.waive",
            doctype=_DOCTYPE,
            document_id=item.id,
            entity_id=item.entity_id,
            user=user,
            summary=f"Waive {item.title} ({item.fy})",
            payload={"waived_reason": data.get("waived_reason") or item.waived_reason},
        )
    if target_status in ("filed", "completed"):
        # Completion without evidence is how a calendar becomes fiction.
        if not (data.get("filed_on") or item.filed_on or data.get("completed_on") or item.completed_on):
            data.setdefault("completed_on", date.today())

    before = serialize_document(item)
    previous_status = item.status
    for field, value in data.items():
        setattr(item, field, value)
    item.modified_by = user.id

    if item.status != previous_status:
        # Append-only trail: who moved it, when, and why (plan §19.10).
        from app.models.secretarial import SecretarialStatusHistory

        db.add(
            SecretarialStatusHistory(
                company_id=user.company_id,
                item_id=item.id,
                from_status=previous_status,
                to_status=item.status,
                reason=data.get("waived_reason") or data.get("notes"),
                changed_by=user.id,
            )
        )
    await db.flush()
    await log_audit(
        db,
        doctype=_DOCTYPE,
        document_id=item.id,
        action="UPDATE",
        user_id=user.id,
        company_id=user.company_id,
        data_before=before,
        data_after=serialize_document(item),
    )
    await db.commit()
    return item


async def summary(
    db: AsyncSession, company_id: uuid.UUID, *, entity_id: uuid.UUID | None = None
) -> dict[str, int]:
    stmt = select(SecretarialComplianceItem.status, func.count()).where(
        SecretarialComplianceItem.company_id == company_id
    )
    if entity_id:
        stmt = stmt.where(SecretarialComplianceItem.entity_id == entity_id)
    # Plan §8.1: the dashboard counts must not total entities the caller cannot open.
    stmt = await scope_entities(db, stmt, SecretarialComplianceItem.entity_id, company_id)
    rows = (await db.execute(stmt.group_by(SecretarialComplianceItem.status))).all()
    return {status: int(count) for status, count in rows}


# --- Reminder dispatch ------------------------------------------------------------


async def due_reminders(
    db: AsyncSession, company_id: uuid.UUID, *, on: date | None = None
) -> list[tuple[SecretarialComplianceItem, int]]:
    """Items whose due date falls exactly on one of the configured lead offsets and
    which have not already had that reminder sent."""
    today = on or date.today()
    settings = await db.scalar(
        select(SecretarialSettings).where(SecretarialSettings.company_id == company_id)
    )
    offsets = list(settings.reminder_offsets or DEFAULT_REMINDER_OFFSETS) if settings else list(
        DEFAULT_REMINDER_OFFSETS
    )

    target_dates = {today + timedelta(days=offset): offset for offset in offsets}
    if not target_dates:
        return []

    rows = (
        (
            await db.execute(
                select(SecretarialComplianceItem).where(
                    SecretarialComplianceItem.company_id == company_id,
                    SecretarialComplianceItem.status.notin_(CLOSED_STATUSES),
                    SecretarialComplianceItem.due_on.in_(list(target_dates)),
                )
            )
        )
        .scalars()
        .all()
    )
    if not rows:
        return []

    already = {
        (r.item_id, r.offset_days)
        for r in (
            (
                await db.execute(
                    select(SecretarialComplianceReminder).where(
                        SecretarialComplianceReminder.item_id.in_([r.id for r in rows])
                    )
                )
            )
            .scalars()
            .all()
        )
    }
    return [
        (row, target_dates[row.due_on])
        for row in rows
        if (row.id, target_dates[row.due_on]) not in already
    ]


async def record_reminder(
    db: AsyncSession,
    item: SecretarialComplianceItem,
    offset_days: int,
    recipients: list[str],
    *,
    error: str | None = None,
) -> None:
    db.add(
        SecretarialComplianceReminder(
            company_id=item.company_id,
            item_id=item.id,
            offset_days=offset_days,
            sent_at=datetime.now(UTC),
            sent_to=recipients,
            status="failed" if error else "sent",
            error_message=error,
        )
    )
    await db.flush()
