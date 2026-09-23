"""Phase 6 — the task board, the approvals queue, and ownership transfer.

Read the module docstrings of ``services.secretarial.tasks``,
``services.secretarial.approvals`` and ``services.secretarial.ownership`` before
changing anything here. In particular: a task is not an obligation, an approval is
a gate on an *action* rather than a document state, and an ownership transfer is
the one operation in this module with no undo.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ValidationError
from app.core.permissions import require_permission
from app.core.security import CurrentUser, get_tenant_db
from app.models.secretarial import SecretarialSettings
from app.models.secretarial.practice import APPROVAL_ACTIONS
from app.schemas.common import ListResponse
from app.schemas.secretarial_practice import (
    ApprovalDecisionIn,
    ClientPortalInviteIn,
    ClientPortalInviteOut,
    ClientPortalUserOut,
    ApprovalResponse,
    ApprovalSettingsIn,
    ChecklistItemIn,
    ChecklistItemOut,
    ChecklistTickIn,
    OwnershipTransferIn,
    OwnershipTransferOut,
    TaskCreate,
    TaskResponse,
    TaskTemplateOut,
    TaskUpdate,
)
from app.services.secretarial import approvals as approval_service
from app.services.secretarial import client_portal as client_portal_service
from app.services.secretarial import ownership as ownership_service
from app.services.secretarial import tasks as task_service
from app.services.secretarial.common import get_entity

router = APIRouter(prefix="/secretarial", tags=["secretarial: practice"])

TASK_DOCTYPE = "Secretarial Task"
APPROVAL_DOCTYPE = "Secretarial Approval"
ENTITY_DOCTYPE = "Secretarial Entity"


def _with_progress(tasks: list, progress: dict) -> list[TaskResponse]:
    out = []
    for task in tasks:
        done, total = progress.get(task.id, (0, 0))
        row = TaskResponse.model_validate(task)
        row.checklist_done = done
        row.checklist_total = total
        out.append(row)
    return out


# --- Tasks -------------------------------------------------------------------------


@router.get(
    "/task-templates",
    response_model=list[TaskTemplateOut],
    summary="Checklist templates",
    description=(
        "Each carries the statutory timing for its steps — 'DIR-12 within 30 days of "
        "appointment' — which is the part of a checklist worth more than a to-do list. "
        "Items are copied onto a task at creation, so editing one task's checklist "
        "never rewrites the template or any task already signed off against it."
    ),
)
async def list_templates(
    _user: Annotated[CurrentUser, Depends(require_permission(TASK_DOCTYPE, "read"))],
) -> list[TaskTemplateOut]:
    return [
        TaskTemplateOut(
            code=t["code"],
            title=t["title"],
            matches_rule_codes=t.get("matches_rule_codes", []),
            item_count=len(t.get("items", [])),
        )
        for t in task_service.templates()
    ]


@router.post("/tasks", response_model=TaskResponse, status_code=201, summary="Create a task")
async def create_task(
    payload: TaskCreate,
    current_user: Annotated[CurrentUser, Depends(require_permission(TASK_DOCTYPE, "create"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> TaskResponse:
    return TaskResponse.model_validate(await task_service.create_task(db, payload, current_user))


@router.post(
    "/compliance/items/{item_id}/task",
    response_model=TaskResponse,
    status_code=201,
    summary="Start work on an obligation",
    description=(
        "Creates a task carrying the checklist that obligation's rule implies, due on "
        "the same date. Idempotent — pressing it twice returns the existing task "
        "rather than producing a second card for one obligation.\n\n"
        "The obligation itself stays the system of record: cancelling the task never "
        "makes a statutory deadline disappear."
    ),
)
async def task_from_item(
    item_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(require_permission(TASK_DOCTYPE, "create"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
    assign_to: uuid.UUID | None = None,
) -> TaskResponse:
    return TaskResponse.model_validate(
        await task_service.create_from_item(db, item_id, current_user, assign_to=assign_to)
    )


@router.get("/tasks", response_model=ListResponse[TaskResponse], summary="The task board")
async def list_tasks(
    current_user: Annotated[CurrentUser, Depends(require_permission(TASK_DOCTYPE, "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
    entity_id: uuid.UUID | None = None,
    status: str | None = None,
    open_only: bool = False,
    assigned_to: uuid.UUID | None = None,
    task_type: str | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 50,
) -> ListResponse[TaskResponse]:
    assert current_user.company_id is not None
    items, total = await task_service.list_tasks(
        db,
        current_user.company_id,
        entity_id=entity_id,
        status=status,
        open_only=open_only,
        assigned_to=assigned_to,
        task_type=task_type,
        page=page,
        page_size=page_size,
    )
    progress = await task_service.progress(db, [t.id for t in items])
    return ListResponse(
        items=_with_progress(items, progress), total=total, page=page, page_size=page_size
    )


@router.get("/tasks/counts", response_model=dict[str, int], summary="Counts per status")
async def task_counts(
    current_user: Annotated[CurrentUser, Depends(require_permission(TASK_DOCTYPE, "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> dict[str, int]:
    assert current_user.company_id is not None
    return await task_service.board_counts(db, current_user.company_id)


@router.get("/tasks/{task_id}", response_model=TaskResponse, summary="Fetch one task")
async def get_task(
    task_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(require_permission(TASK_DOCTYPE, "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> TaskResponse:
    assert current_user.company_id is not None
    task = await task_service.get_task(db, task_id, current_user.company_id)
    progress = await task_service.progress(db, [task.id])
    return _with_progress([task], progress)[0]


@router.patch(
    "/tasks/{task_id}",
    response_model=TaskResponse,
    summary="Update a task",
    description="`blocked` requires a reason: a blocked task with no reason reads the "
    "same as one nobody has looked at, which is the failure the state exists to prevent.",
)
async def update_task(
    task_id: uuid.UUID,
    payload: TaskUpdate,
    current_user: Annotated[CurrentUser, Depends(require_permission(TASK_DOCTYPE, "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> TaskResponse:
    return TaskResponse.model_validate(
        await task_service.update_task(db, task_id, payload, current_user)
    )


@router.get(
    "/tasks/{task_id}/checklist",
    response_model=list[ChecklistItemOut],
    summary="The task's checklist",
)
async def get_checklist(
    task_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(require_permission(TASK_DOCTYPE, "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> list[ChecklistItemOut]:
    assert current_user.company_id is not None
    rows = await task_service.checklist(db, task_id, current_user.company_id)
    return [ChecklistItemOut.model_validate(r) for r in rows]


@router.post(
    "/tasks/{task_id}/checklist",
    response_model=ChecklistItemOut,
    status_code=201,
    summary="Add a step",
)
async def add_checklist_item(
    task_id: uuid.UUID,
    payload: ChecklistItemIn,
    current_user: Annotated[CurrentUser, Depends(require_permission(TASK_DOCTYPE, "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> ChecklistItemOut:
    return ChecklistItemOut.model_validate(
        await task_service.add_checklist_item(db, task_id, payload.label, current_user)
    )


@router.post(
    "/checklist-items/{item_id}/tick",
    response_model=ChecklistItemOut,
    summary="Tick or untick a step",
)
async def tick_checklist_item(
    item_id: uuid.UUID,
    payload: ChecklistTickIn,
    current_user: Annotated[CurrentUser, Depends(require_permission(TASK_DOCTYPE, "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> ChecklistItemOut:
    return ChecklistItemOut.model_validate(
        await task_service.tick(db, item_id, done=payload.is_done, user=current_user)
    )


# --- Maker–checker -----------------------------------------------------------------


@router.get(
    "/approvals",
    response_model=ListResponse[ApprovalResponse],
    summary="The approvals queue",
    description="Defaults to what is waiting. Pass `status=approved` or `rejected` for "
    "the history, or `mine=true` for requests you raised yourself.",
)
async def list_approvals(
    current_user: Annotated[CurrentUser, Depends(require_permission(APPROVAL_DOCTYPE, "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
    status: str | None = "pending",
    action: str | None = None,
    mine: bool = False,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 50,
) -> ListResponse[ApprovalResponse]:
    assert current_user.company_id is not None
    items, total = await approval_service.list_approvals(
        db,
        current_user.company_id,
        status=status,
        action=action,
        mine=current_user.id if mine else None,
        page=page,
        page_size=page_size,
    )
    return ListResponse(
        items=[ApprovalResponse.model_validate(a) for a in items],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post(
    "/approvals/{approval_id}/decide",
    response_model=ApprovalResponse,
    summary="Approve or reject",
    description=(
        "The one rule that holds whatever permissions say: **the checker cannot be "
        "the maker.** A partner holding every atom in the system would otherwise "
        "satisfy the control by approving their own request, which is not a control."
    ),
)
async def decide_approval(
    approval_id: uuid.UUID,
    payload: ApprovalDecisionIn,
    current_user: Annotated[CurrentUser, Depends(require_permission(APPROVAL_DOCTYPE, "submit"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> ApprovalResponse:
    return ApprovalResponse.model_validate(
        await approval_service.decide(
            db,
            approval_id,
            approve=payload.approve,
            note=payload.decision_note,
            user=current_user,
        )
    )


@router.post(
    "/approvals/{approval_id}/withdraw",
    response_model=ApprovalResponse,
    summary="Withdraw your own request",
)
async def withdraw_approval(
    approval_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(require_permission(APPROVAL_DOCTYPE, "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> ApprovalResponse:
    return ApprovalResponse.model_validate(
        await approval_service.withdraw(db, approval_id, current_user)
    )


@router.get(
    "/approval-settings",
    response_model=ApprovalSettingsIn,
    summary="Which actions need a second signature",
)
async def read_approval_settings(
    current_user: Annotated[CurrentUser, Depends(require_permission(APPROVAL_DOCTYPE, "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> ApprovalSettingsIn:
    assert current_user.company_id is not None
    settings = await db.scalar(
        select(SecretarialSettings).where(
            SecretarialSettings.company_id == current_user.company_id
        )
    )
    return ApprovalSettingsIn(
        require_approval_for=(settings.require_approval_for if settings else None) or []
    )


@router.put(
    "/approval-settings",
    response_model=ApprovalSettingsIn,
    summary="Choose which actions need a second signature",
    description=(
        "Off by default, and deliberately so: a sole practitioner forced to find a "
        "second approver could never issue a CTC, and a control that has to be worked "
        f"around is worse than none. Available actions: {', '.join(APPROVAL_ACTIONS)}."
    ),
)
async def write_approval_settings(
    payload: ApprovalSettingsIn,
    current_user: Annotated[CurrentUser, Depends(require_permission(APPROVAL_DOCTYPE, "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> ApprovalSettingsIn:
    assert current_user.company_id is not None
    settings = await db.scalar(
        select(SecretarialSettings).where(
            SecretarialSettings.company_id == current_user.company_id
        )
    )
    if settings is None:
        settings = SecretarialSettings(company_id=current_user.company_id)
        db.add(settings)
    settings.require_approval_for = list(payload.require_approval_for)
    settings.modified_by = current_user.id
    await db.commit()
    return ApprovalSettingsIn(require_approval_for=settings.require_approval_for or [])


# --- Ownership transfer ------------------------------------------------------------


@router.post(
    "/entities/{entity_id}/transfer-ownership",
    response_model=OwnershipTransferOut,
    summary="Hand a managed client's records to their own account",
    description=(
        "The managed → delegated promotion of plan §2.2. A practice onboards a client "
        "who is not yet an OptiReach customer, so the firm's tenant holds the entity. "
        "When the client signs up, their records move to *their* tenant and the firm "
        "keeps an ordinary engagement — so if the client later changes advisers, the "
        "records do not move again.\n\n"
        "**There is no undo.** Every secretarial table carrying this entity is "
        "rewritten in one transaction, which is why the entity's name has to be typed "
        "back to confirm."
    ),
)
async def transfer_ownership(
    entity_id: uuid.UUID,
    payload: OwnershipTransferIn,
    current_user: Annotated[CurrentUser, Depends(require_permission(ENTITY_DOCTYPE, "delete"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> OwnershipTransferOut:
    assert current_user.company_id is not None
    from_company_id = current_user.company_id
    entity = await get_entity(db, entity_id, from_company_id)
    if payload.confirm_entity_name.strip().casefold() != entity.entity_name.strip().casefold():
        raise ValidationError(
            f"Type the entity's name exactly to confirm: {entity.entity_name}",
            field="confirm_entity_name",
        )

    moved, engagement = await ownership_service.transfer_entity_ownership(
        db,
        entity_id=entity_id,
        to_company_id=payload.to_company_id,
        user=current_user,
        keep_access=payload.keep_access,
        financial_access=payload.financial_access,
        grant_to_user_ids=payload.grant_to_user_ids or None,
    )
    return OwnershipTransferOut(
        entity_id=moved.id,
        entity_name=moved.entity_name,
        from_company_id=from_company_id,
        to_company_id=payload.to_company_id,
        engagement_id=engagement.id if engagement else None,
        message=(
            f"{moved.entity_name} now belongs to the client's own account."
            + (
                " You keep access through an engagement they can revoke at any time."
                if engagement
                else " You no longer have access to it."
            )
        ),
    )


# --- Client portal: the firm's side ------------------------------------------------


@router.get(
    "/client-portal/users",
    response_model=list[ClientPortalUserOut],
    summary="Who at the client can see their own records",
)
async def list_portal_users(
    current_user: Annotated[CurrentUser, Depends(require_permission(ENTITY_DOCTYPE, "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
    entity_id: uuid.UUID | None = None,
) -> list[ClientPortalUserOut]:
    assert current_user.company_id is not None
    rows = await client_portal_service.list_portal_users(
        db, current_user.company_id, entity_id=entity_id
    )
    return [ClientPortalUserOut.model_validate(r) for r in rows]


@router.post(
    "/client-portal/users",
    response_model=ClientPortalInviteOut,
    status_code=201,
    summary="Give someone at the client read-only sight of their records",
    description=(
        "Answers the standing question every practice fields — \"where do we stand on "
        "the AGM?\" — without a phone call to somebody who has to go and look.\n\n"
        "No account is created: no password, no role, no ability to switch company. "
        "Access is a link scoped to one entity that expires in 30 days, and every "
        "route behind it is read-only, so a client cannot alter a statutory register "
        "by accident and you never have to explain that they did.\n\n"
        "**The link is returned once.** Only its hash is stored."
    ),
)
async def invite_portal_user(
    payload: ClientPortalInviteIn,
    current_user: Annotated[CurrentUser, Depends(require_permission(ENTITY_DOCTYPE, "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> ClientPortalInviteOut:
    row, link = await client_portal_service.invite(
        db,
        current_user,
        entity_id=payload.entity_id,
        email=payload.email,
        full_name=payload.full_name,
        role_label=payload.role_label,
        notes=payload.notes,
    )
    return ClientPortalInviteOut(user=ClientPortalUserOut.model_validate(row), link=link)


@router.post(
    "/client-portal/users/{portal_user_id}/revoke",
    response_model=ClientPortalUserOut,
    summary="Take that access back",
    description="Immediate — the link stops working on the next click.",
)
async def revoke_portal_user(
    portal_user_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(require_permission(ENTITY_DOCTYPE, "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> ClientPortalUserOut:
    return ClientPortalUserOut.model_validate(
        await client_portal_service.revoke(db, current_user, portal_user_id)
    )
