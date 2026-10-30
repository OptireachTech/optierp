"""The practice task board, and the checklists that make it worth more than a list.

Plan §5 (task state machine) and §7 ("optional auto-task with checklist").

The one design point worth stating before anything else: **a task is not an
obligation.** The compliance calendar says what the Act requires and when; a task
says who is doing something about it. Conflating them is tempting and wrong —
cancelling work would make a statutory deadline vanish, and an obligation nobody
has picked up yet would be invisible. So a task *points at* an item, the item stays
the system of record, and a task can equally exist with no item behind it, because
plenty of real practice work ("collect DSCs for the Mehta group") is not one
obligation.

Checklists are copied from a template at creation rather than referenced. That is
what lets a firm strike a step off one client's AGM without editing every AGM
checklist it has ever produced, and what stops a template edit from silently
rewriting history on work already signed off.

The state machine is hand-rolled to match the rest of the module (``meeting.py``,
``capital.py``, ``circular.py``), not driven by ``app.core.workflow`` — which
exists, is generic, and is used by precisely nothing.
"""

from __future__ import annotations

import json
import uuid
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError, ValidationError
from app.core.security import CurrentUser
from app.models.secretarial import (
    SecretarialComplianceItem,
    SecretarialTask,
    SecretarialTaskChecklistItem,
)
from app.models.secretarial.practice import TASK_CLOSED_STATUSES
from app.schemas.secretarial_practice import TaskCreate, TaskUpdate
from app.services.audit import log_audit, serialize_document
from app.services.pagination import paginate
from app.services.secretarial.common import accessible_entity_ids, enforce_entity_access, get_entity, scope_entities

_DOCTYPE = "Secretarial Task"

_TEMPLATES_PATH = Path(__file__).resolve().parents[3] / "data" / "seeds" / "secretarial_task_templates.json"

# Which transitions are legal. `blocked` is reachable from anything live and leads
# back to in_progress, because "stuck" is a condition rather than a stage.
_NEXT: dict[str, tuple[str, ...]] = {
    "open": ("in_progress", "blocked", "done", "cancelled"),
    "in_progress": ("blocked", "done", "cancelled", "open"),
    "blocked": ("in_progress", "open", "cancelled"),
    "done": ("in_progress",),  # reopening is allowed; it is not a terminal claim
    "cancelled": (),
}


@lru_cache
def templates() -> list[dict[str, Any]]:
    """The seeded checklist catalogue. Cached for the process lifetime — it is a
    read-only data file, same treatment as the rule catalogue."""
    if not _TEMPLATES_PATH.exists():
        return []
    return json.loads(_TEMPLATES_PATH.read_text(encoding="utf-8"))


def template_for(code: str | None) -> dict[str, Any] | None:
    if not code:
        return None
    for tpl in templates():
        if tpl["code"] == code:
            return tpl
    return None


def template_for_rule(rule_code: str | None) -> dict[str, Any] | None:
    """The checklist that fits a compliance rule, if one does.

    Returning ``None`` rather than a generic fallback is deliberate: an empty
    checklist is honest, whereas a made-up one invites a firm to tick steps that do
    not correspond to anything the Act asks for.
    """
    if not rule_code:
        return None
    for tpl in templates():
        if rule_code in tpl.get("matches_rule_codes", []):
            return tpl
    return None


def _check_transition(current: str, target: str) -> None:
    if current == target:
        return
    if target not in _NEXT.get(current, ()):
        allowed = ", ".join(_NEXT.get(current, ())) or "nothing — it is closed"
        raise ValidationError(
            f"A task that is {current} cannot become {target}. From here it can go to: {allowed}."
        )


async def get_task(db: AsyncSession, task_id: uuid.UUID, company_id: uuid.UUID) -> SecretarialTask:
    task = await db.get(SecretarialTask, task_id)
    if task is None or task.company_id != company_id:
        raise NotFoundError("Task not found")
    await enforce_entity_access(db, task.entity_id, company_id, "Task")
    return task


def _apply_checklist(
    db: AsyncSession, task: SecretarialTask, template: dict[str, Any] | None
) -> int:
    if not template:
        return 0
    for seq, item in enumerate(template.get("items", []), start=1):
        db.add(
            SecretarialTaskChecklistItem(
                company_id=task.company_id,
                task_id=task.id,
                seq=seq,
                label=item["label"],
                statutory_note=item.get("statutory_note"),
            )
        )
    return len(template.get("items", []))


async def create_task(
    db: AsyncSession, payload: TaskCreate, user: CurrentUser
) -> SecretarialTask:
    assert user.company_id is not None
    entity_name = None
    if payload.entity_id is not None:
        entity = await get_entity(db, payload.entity_id, user.company_id)
        entity_name = entity.entity_name

    task = SecretarialTask(
        company_id=user.company_id,
        entity_id=payload.entity_id,
        entity_name=entity_name,
        item_id=payload.item_id,
        title=payload.title,
        description=payload.description,
        task_type=payload.task_type,
        priority=payload.priority,
        assigned_to_user_id=payload.assigned_to_user_id,
        due_on=payload.due_on,
        status="open",
        owner=user.id,
        modified_by=user.id,
    )
    db.add(task)
    await db.flush()
    _apply_checklist(db, task, template_for(payload.template_code))
    await db.flush()

    await log_audit(
        db,
        doctype=_DOCTYPE,
        document_id=task.id,
        action="INSERT",
        user_id=user.id,
        company_id=user.company_id,
        data_after=serialize_document(task),
    )
    await db.commit()
    return task


async def create_from_item(
    db: AsyncSession, item_id: uuid.UUID, user: CurrentUser, *, assign_to: uuid.UUID | None = None
) -> SecretarialTask:
    """Turn a calendar obligation into work, with the checklist its rule implies.

    Idempotent by way of the partial unique index on ``item_id``: pressing the
    button twice returns the existing task rather than producing a second board card
    for one obligation.
    """
    assert user.company_id is not None
    item = await db.get(SecretarialComplianceItem, item_id)
    if item is None or item.company_id != user.company_id:
        raise NotFoundError("Compliance item not found")
    # Entity scoping applies here too: an item is reachable only if its entity is.
    entity = await get_entity(db, item.entity_id, user.company_id)

    existing = await db.scalar(
        select(SecretarialTask).where(
            SecretarialTask.item_id == item_id,
            SecretarialTask.company_id == user.company_id,
            SecretarialTask.status != "cancelled",
        )
    )
    if existing is not None:
        return existing

    template = template_for_rule(item.rule_code)
    task = SecretarialTask(
        company_id=user.company_id,
        entity_id=item.entity_id,
        entity_name=entity.entity_name,
        item_id=item.id,
        title=f"{item.title} — {entity.entity_name} ({item.fy})",
        task_type=template["code"] if template else None,
        # The obligation's own date. A task due after its filing deadline would be
        # a board that quietly disagrees with the calendar.
        due_on=item.due_on,
        priority="high" if item.due_on <= date.today() else "normal",
        assigned_to_user_id=assign_to or item.assigned_to_user_id,
        status="open",
        owner=user.id,
        modified_by=user.id,
    )
    db.add(task)
    await db.flush()
    _apply_checklist(db, task, template)
    await db.flush()

    await log_audit(
        db,
        doctype=_DOCTYPE,
        document_id=task.id,
        action="INSERT",
        user_id=user.id,
        company_id=user.company_id,
        data_after=serialize_document(task),
    )
    await db.commit()
    return task


async def update_task(
    db: AsyncSession, task_id: uuid.UUID, payload: TaskUpdate, user: CurrentUser
) -> SecretarialTask:
    assert user.company_id is not None
    task = await get_task(db, task_id, user.company_id)
    before = serialize_document(task)
    data = payload.model_dump(exclude_unset=True)

    target = data.get("status")
    if target is not None:
        _check_transition(task.status, target)
        if target == "blocked" and not (data.get("blocked_reason") or task.blocked_reason):
            raise ValidationError(
                "Say what it is blocked on — a blocked task with no reason reads the same "
                "as one nobody has looked at",
                field="blocked_reason",
            )
        if target == "in_progress" and task.started_on is None:
            task.started_on = date.today()
        if target == "done":
            task.completed_on = date.today()
        elif task.status == "done":
            # Reopening: drop the completion date rather than leaving one that says
            # the work finished on a day it demonstrably did not.
            task.completed_on = None
        if target != "blocked":
            task.blocked_reason = None

    for field, value in data.items():
        setattr(task, field, value)
    task.modified_by = user.id
    await db.flush()

    await log_audit(
        db,
        doctype=_DOCTYPE,
        document_id=task.id,
        action="UPDATE",
        user_id=user.id,
        company_id=user.company_id,
        data_before=before,
        data_after=serialize_document(task),
    )
    await db.commit()
    return task


async def checklist(
    db: AsyncSession, task_id: uuid.UUID, company_id: uuid.UUID
) -> list[SecretarialTaskChecklistItem]:
    await get_task(db, task_id, company_id)
    rows = await db.execute(
        select(SecretarialTaskChecklistItem)
        .where(SecretarialTaskChecklistItem.task_id == task_id)
        .order_by(SecretarialTaskChecklistItem.seq)
    )
    return list(rows.scalars().all())


async def tick(
    db: AsyncSession, item_id: uuid.UUID, *, done: bool, user: CurrentUser
) -> SecretarialTaskChecklistItem:
    assert user.company_id is not None
    row = await db.get(SecretarialTaskChecklistItem, item_id)
    if row is None or row.company_id != user.company_id:
        raise NotFoundError("Checklist item not found")
    # Reached through its task, so entity scoping and tenancy are both enforced.
    await get_task(db, row.task_id, user.company_id)

    row.is_done = done
    row.done_at = func.now() if done else None
    row.done_by = user.id if done else None
    row.modified_by = user.id
    await db.flush()
    await db.commit()
    await db.refresh(row)
    return row


async def add_checklist_item(
    db: AsyncSession, task_id: uuid.UUID, label: str, user: CurrentUser
) -> SecretarialTaskChecklistItem:
    assert user.company_id is not None
    task = await get_task(db, task_id, user.company_id)
    next_seq = (
        await db.scalar(
            select(func.coalesce(func.max(SecretarialTaskChecklistItem.seq), 0) + 1).where(
                SecretarialTaskChecklistItem.task_id == task_id
            )
        )
    ) or 1
    row = SecretarialTaskChecklistItem(
        company_id=task.company_id,
        task_id=task_id,
        seq=int(next_seq),
        label=label,
        owner=user.id,
        modified_by=user.id,
    )
    db.add(row)
    await db.flush()
    await db.commit()
    return row


async def list_tasks(
    db: AsyncSession,
    company_id: uuid.UUID,
    *,
    entity_id: uuid.UUID | None = None,
    status: str | None = None,
    open_only: bool = False,
    assigned_to: uuid.UUID | None = None,
    task_type: str | None = None,
    due_before: date | None = None,
    page: int = 1,
    page_size: int = 50,
) -> tuple[list[SecretarialTask], int]:
    stmt = select(SecretarialTask).where(SecretarialTask.company_id == company_id)
    if entity_id:
        stmt = stmt.where(SecretarialTask.entity_id == entity_id)
    # Plan §8.1, with one wrinkle scope_entities cannot express: a task with no
    # entity is practice-level work that names no client's records, so there is
    # nothing for a grant to withhold and it stays visible.
    allowed = await accessible_entity_ids(db, company_id)
    if allowed is not None:
        stmt = stmt.where(
            SecretarialTask.entity_id.in_(allowed) | SecretarialTask.entity_id.is_(None)
        )
    if status:
        stmt = stmt.where(SecretarialTask.status == status)
    if open_only:
        stmt = stmt.where(SecretarialTask.status.notin_(TASK_CLOSED_STATUSES))
    if assigned_to:
        stmt = stmt.where(SecretarialTask.assigned_to_user_id == assigned_to)
    if task_type:
        stmt = stmt.where(SecretarialTask.task_type == task_type)
    if due_before:
        stmt = stmt.where(SecretarialTask.due_on <= due_before)
    stmt = stmt.order_by(
        SecretarialTask.due_on.is_(None), SecretarialTask.due_on, SecretarialTask.creation.desc()
    )
    return await paginate(db, stmt, page, page_size)


async def board_counts(db: AsyncSession, company_id: uuid.UUID) -> dict[str, int]:
    """One count per status, for the board's column headers."""
    stmt = select(SecretarialTask.status, func.count()).where(
        SecretarialTask.company_id == company_id
    )
    stmt = await scope_entities(db, stmt, SecretarialTask.entity_id, company_id)
    rows = (await db.execute(stmt.group_by(SecretarialTask.status))).all()
    return {status: int(count) for status, count in rows}


async def progress(db: AsyncSession, task_ids: list[uuid.UUID]) -> dict[uuid.UUID, tuple[int, int]]:
    """{task_id: (done, total)} in one query, so a board of 50 cards is one round
    trip rather than 50."""
    if not task_ids:
        return {}
    rows = (
        await db.execute(
            select(
                SecretarialTaskChecklistItem.task_id,
                func.count(),
                func.count().filter(SecretarialTaskChecklistItem.is_done.is_(True)),
            )
            .where(SecretarialTaskChecklistItem.task_id.in_(task_ids))
            .group_by(SecretarialTaskChecklistItem.task_id)
        )
    ).all()
    return {row[0]: (int(row[2]), int(row[1])) for row in rows}
