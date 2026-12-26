"""Time and fees for a practice (workbench plan 3.3): time on tasks, the rate card, fees per assignment,
and fees invoiced as a draft Sales Invoice in the firm's own books."""

import uuid
from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import PermissionDeniedError
from app.core.permissions import has_permission, require_permission
from app.core.security import CurrentUser, get_tenant_db
from app.schemas.secretarial_billing import FeeIn, FeeInvoiceIn, FeeRateIn, FeeUpdateIn, TimeEntryIn
from app.services.secretarial import billing as service

router = APIRouter(prefix="/secretarial", tags=["secretarial: practice"])

TASK_DOCTYPE = "Secretarial Task"
INVOICE_DOCTYPE = "Sales Invoice"


# --- Time ---------------------------------------------------------------------------------------


@router.get("/tasks/{task_id}/time", summary="The time logged on a task")
async def task_time(
    task_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(require_permission(TASK_DOCTYPE, "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> dict[str, Any]:
    assert current_user.company_id is not None
    return await service.task_time(db, current_user.company_id, task_id)


@router.post(
    "/tasks/{task_id}/time",
    status_code=201,
    summary="Log your time on a task for one day",
    description="Not for a day still to come, and not more than 24 hours for one person on one day across all tasks.",
)
async def log_time(
    task_id: uuid.UUID,
    payload: TimeEntryIn,
    current_user: Annotated[CurrentUser, Depends(require_permission(TASK_DOCTYPE, "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> dict[str, Any]:
    assert current_user.company_id is not None
    await service.log_time(db, current_user, task_id, **payload.model_dump())
    await db.commit()
    return await service.task_time(db, current_user.company_id, task_id)


@router.delete("/time-entries/{entry_id}", status_code=204, summary="Remove time you logged")
async def delete_time(
    entry_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(require_permission(TASK_DOCTYPE, "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> Response:
    await service.delete_time(db, current_user, entry_id)
    await db.commit()
    return Response(status_code=204)


@router.get("/time-summary", summary="Time logged in a period, by person and by client")
async def time_summary(
    current_user: Annotated[CurrentUser, Depends(require_permission(TASK_DOCTYPE, "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
    start: date = Query(...),
    end: date = Query(...),
    user_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    assert current_user.company_id is not None
    return await service.time_summary(db, current_user.company_id, start=start, end=end, user_id=user_id)


# --- The rate card ------------------------------------------------------------------------------


@router.get("/fee-rates", summary="The firm's standard fee for each kind of task")
async def list_rates(
    current_user: Annotated[CurrentUser, Depends(require_permission(TASK_DOCTYPE, "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> list[dict[str, Any]]:
    assert current_user.company_id is not None
    return await service.list_rates(db, current_user.company_id)


@router.put("/fee-rates", summary="Set the standard fee for a kind of task")
async def set_rate(
    payload: FeeRateIn,
    current_user: Annotated[CurrentUser, Depends(require_permission(TASK_DOCTYPE, "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> list[dict[str, Any]]:
    assert current_user.company_id is not None
    await service.set_rate(db, current_user, **payload.model_dump())
    await db.commit()
    return await service.list_rates(db, current_user.company_id)


@router.delete("/fee-rates/{rate_id}", status_code=204, summary="Remove a standard fee")
async def delete_rate(
    rate_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(require_permission(TASK_DOCTYPE, "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> Response:
    await service.delete_rate(db, current_user, rate_id)
    await db.commit()
    return Response(status_code=204)


# --- Fees ---------------------------------------------------------------------------------------


@router.get("/fees", summary="Fees, with the time behind each and the invoice it is on")
async def list_fees(
    current_user: Annotated[CurrentUser, Depends(require_permission(TASK_DOCTYPE, "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
    entity_id: uuid.UUID | None = None,
    status: str | None = Query(default=None, pattern=r"^(unbilled|invoiced|cancelled)$"),
) -> list[dict[str, Any]]:
    assert current_user.company_id is not None
    rows = await service.list_fees(db, current_user.company_id, entity_id=entity_id, status=status)
    await db.commit()  # fees whose invoice was cancelled were released
    return rows


@router.get("/fees/unbilled-work", summary="Finished tasks with no fee yet")
async def unbilled_work(
    current_user: Annotated[CurrentUser, Depends(require_permission(TASK_DOCTYPE, "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
    entity_id: uuid.UUID | None = None,
) -> list[dict[str, Any]]:
    assert current_user.company_id is not None
    return await service.unbilled_work(db, current_user.company_id, entity_id=entity_id)


@router.get("/fees/customer", summary="The customer to bill a client as, and why")
async def suggest_customer(
    current_user: Annotated[CurrentUser, Depends(require_permission(TASK_DOCTYPE, "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
    entity_id: uuid.UUID = Query(...),
) -> dict[str, Any]:
    assert current_user.company_id is not None
    return await service.suggest_customer(db, current_user.company_id, entity_id)


@router.post(
    "/fees",
    status_code=201,
    summary="Raise a fee for a client, from a finished task or on its own",
    description=(
        "From a task, the fee takes the task's title and the rate card's fee and item for that kind of task unless "
        "they are given. One live fee per task. The customer defaults to the one on the client's last fee, or a "
        "customer with the client's exact name."
    ),
)
async def create_fee(
    payload: FeeIn,
    current_user: Annotated[CurrentUser, Depends(require_permission(TASK_DOCTYPE, "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> dict[str, Any]:
    assert current_user.company_id is not None
    fee = await service.create_fee(db, current_user, **payload.model_dump())
    await db.commit()
    return next(f for f in await service.list_fees(db, current_user.company_id, entity_id=fee.entity_id) if f["id"] == fee.id)


@router.patch("/fees/{fee_id}", summary="Change an unbilled fee")
async def update_fee(
    fee_id: uuid.UUID,
    payload: FeeUpdateIn,
    current_user: Annotated[CurrentUser, Depends(require_permission(TASK_DOCTYPE, "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> dict[str, Any]:
    assert current_user.company_id is not None
    fee = await service.update_fee(db, current_user, fee_id, payload.model_dump(exclude_unset=True))
    await db.commit()
    return next(f for f in await service.list_fees(db, current_user.company_id, entity_id=fee.entity_id) if f["id"] == fee.id)


@router.post("/fees/{fee_id}/cancel", summary="Cancel an unbilled fee")
async def cancel_fee(
    fee_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(require_permission(TASK_DOCTYPE, "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> dict[str, Any]:
    fee = await service.cancel_fee(db, current_user, fee_id)
    await db.commit()
    return {"id": fee.id, "status": fee.status}


@router.post(
    "/fees/invoice",
    status_code=201,
    summary="Invoice fees for one customer as a draft Sales Invoice",
    description=(
        "A line per fee, for the fee's item (its SAC and GST rate) or as free text. The invoice is a draft in "
        "Selling: check its GST and place of supply there and submit it. Needs the right to create sales invoices. "
        "If the invoice is cancelled, its fees can be invoiced again."
    ),
)
async def invoice_fees(
    payload: FeeInvoiceIn,
    current_user: Annotated[CurrentUser, Depends(require_permission(TASK_DOCTYPE, "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> dict[str, Any]:
    if not await has_permission(db, current_user, INVOICE_DOCTYPE, "create"):
        raise PermissionDeniedError("You cannot create sales invoices")
    return await service.invoice_fees(db, current_user, **payload.model_dump())
