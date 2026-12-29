"""Client request lists: the firm's side (workbench plan 2.5). The client's side is in api/v1/portal.py."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import PermissionDeniedError
from app.core.field_masking import masked_as
from app.core.logging import get_logger
from app.core.permissions import has_permission, require_permission
from app.core.security import CurrentUser, get_tenant_db
from app.models.secretarial import SecretarialClientRequestItem
from app.schemas.secretarial_requests import (
    ClientReminderKeys,
    ClientRemindNowKeys,
    ClientRequestIn,
    ClientRequestItemIn,
    ClientRequestKeys,
    ClientRequestReasonIn,
    ClientRequestReviewIn,
    ClientRequestSendIn,
    ClientRequestUpdateIn,
)
from app.services.secretarial import client_requests as service
from app.services.secretarial import financial_facts as facts_service
from app.services.secretarial.common import get_entity

router = APIRouter(prefix="/secretarial/client-requests", tags=["secretarial: practice"])
logger = get_logger(__name__)

ENTITY_DOCTYPE = "Secretarial Entity"
FACTS_DOCTYPE = "Secretarial Financial Facts"


@router.get("/templates", summary="The standard request lists")
async def list_templates(
    _user: Annotated[CurrentUser, Depends(require_permission(ENTITY_DOCTYPE, "read"))],
) -> list[dict]:
    return service.templates()


@router.get("", summary="Request lists sent to clients, with how far each has got")
@masked_as(ClientRequestKeys)
async def list_requests(
    current_user: Annotated[CurrentUser, Depends(require_permission(ENTITY_DOCTYPE, "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
    entity_id: uuid.UUID | None = None,
    status: str | None = Query(default=None, pattern=r"^(draft|sent|closed|cancelled)$"),
) -> list[dict]:
    assert current_user.company_id is not None
    return await service.list_requests(db, current_user.company_id, entity_id=entity_id, status=status)


@router.get("/files", summary="Files client requests have landed in an entity's records")
async def entity_files(
    current_user: Annotated[CurrentUser, Depends(require_permission(ENTITY_DOCTYPE, "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
    entity_id: uuid.UUID = Query(...),
) -> list[dict]:
    assert current_user.company_id is not None
    return await service.entity_files(db, current_user.company_id, entity_id)


@router.post(
    "",
    status_code=201,
    summary="Start a request list, from a template or item by item",
    description=(
        "A draft until it is sent. A template's items are copied in and can then be edited on this list only. "
        "A company whose books are kept here takes its figures from the ledger, so its list asks for documents only: "
        "a template's figure items are left out, and a figure item typed in is refused."
    ),
)
@masked_as(ClientRequestKeys)
async def create_request(
    payload: ClientRequestIn,
    current_user: Annotated[CurrentUser, Depends(require_permission(ENTITY_DOCTYPE, "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> dict:
    assert current_user.company_id is not None
    request = await service.create(
        db,
        current_user,
        entity_id=payload.entity_id,
        title=payload.title,
        fy=payload.fy,
        template=payload.template,
        message=payload.message,
        due_on=payload.due_on,
        items=[i.model_dump() for i in payload.items],
        notes=payload.notes,
    )
    await db.commit()
    return await service.detail(db, current_user.company_id, request.id)


@router.get("/{request_id}", summary="One request list, item by item")
@masked_as(ClientRequestKeys)
async def get_request(
    request_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(require_permission(ENTITY_DOCTYPE, "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> dict:
    assert current_user.company_id is not None
    return await service.detail(db, current_user.company_id, request_id)


@router.patch("/{request_id}", summary="Change the title, message, due date or notes")
@masked_as(ClientRequestKeys)
async def update_request(
    request_id: uuid.UUID,
    payload: ClientRequestUpdateIn,
    current_user: Annotated[CurrentUser, Depends(require_permission(ENTITY_DOCTYPE, "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> dict:
    assert current_user.company_id is not None
    await service.update(db, current_user, request_id, payload.model_dump(exclude_unset=True))
    await db.commit()
    return await service.detail(db, current_user.company_id, request_id)


@router.post("/{request_id}/items", status_code=201, summary="Ask for one more thing")
@masked_as(ClientRequestKeys)
async def add_item(
    request_id: uuid.UUID,
    payload: ClientRequestItemIn,
    current_user: Annotated[CurrentUser, Depends(require_permission(ENTITY_DOCTYPE, "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> dict:
    assert current_user.company_id is not None
    await service.add_item(db, current_user, request_id, payload.model_dump())
    await db.commit()
    return await service.detail(db, current_user.company_id, request_id)


@router.delete("/{request_id}/items/{item_id}", summary="Take an unanswered item off the list")
@masked_as(ClientRequestKeys)
async def remove_item(
    request_id: uuid.UUID,
    item_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(require_permission(ENTITY_DOCTYPE, "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> dict:
    assert current_user.company_id is not None
    await service.remove_item(db, current_user, request_id, item_id)
    await db.commit()
    return await service.detail(db, current_user.company_id, request_id)


@router.post(
    "/{request_id}/send",
    summary="Send the list to the client (or send a fresh link)",
    description=(
        "Mints the client's link, which answers this list only and needs no login. Sending again revokes the "
        "earlier link. The link expires 30 days after sending, or 14 days after the due date if that is later.\n\n"
        "**The link is returned once.** Only its hash is stored."
    ),
)
@masked_as(ClientRequestKeys)
async def send_request(
    request_id: uuid.UUID,
    payload: ClientRequestSendIn,
    current_user: Annotated[CurrentUser, Depends(require_permission(ENTITY_DOCTYPE, "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> dict:
    assert current_user.company_id is not None
    request, link, email_status = await service.send(
        db,
        current_user,
        request_id,
        recipient_email=payload.recipient_email,
        recipient_name=payload.recipient_name,
        send_email=payload.send_email,
    )
    await db.commit()
    return {
        "request": await service.detail(db, current_user.company_id, request.id),
        "link": link,
        "email_status": email_status,
    }


@router.post("/{request_id}/close", summary="Close the list; the link stops working")
@masked_as(ClientRequestKeys)
async def close_request(
    request_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(require_permission(ENTITY_DOCTYPE, "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> dict:
    assert current_user.company_id is not None
    await service.close(db, current_user, request_id)
    await db.commit()
    return await service.detail(db, current_user.company_id, request_id)


@router.post("/{request_id}/cancel", summary="Cancel the list; the link stops working")
@masked_as(ClientRequestKeys)
async def cancel_request(
    request_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(require_permission(ENTITY_DOCTYPE, "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> dict:
    assert current_user.company_id is not None
    await service.close(db, current_user, request_id, cancel=True)
    await db.commit()
    return await service.detail(db, current_user.company_id, request_id)


@router.post(
    "/{request_id}/items/{item_id}/accept",
    summary="Accept a reply: it lands in the records",
    description=(
        "A document's file moves to the entity's records, under the item's category. A figure is written into the "
        "entity's financial figures for the year (this needs the right to change them), and the calendar for that "
        "year is re-run, as when figures are typed in by hand."
    ),
)
@masked_as(ClientRequestKeys)
async def accept_item(
    request_id: uuid.UUID,
    item_id: uuid.UUID,
    payload: ClientRequestReviewIn,
    current_user: Annotated[CurrentUser, Depends(require_permission(ENTITY_DOCTYPE, "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> dict:
    assert current_user.company_id is not None
    target = await db.get(SecretarialClientRequestItem, item_id)
    if target is not None and target.kind == "figure" and not await has_permission(
        db, current_user, FACTS_DOCTYPE, "write"
    ):
        raise PermissionDeniedError("Accepting a figure changes the financial figures, which you cannot change")
    item = await service.accept_item(db, current_user, request_id, item_id, note=payload.note)
    fy = item.fy
    kind = item.kind
    detail = await service.detail(db, current_user.company_id, request_id)
    await db.commit()
    if kind == "figure" and fy:
        # After the commit, and swallowing failures, as the hand-typed path does: the figure is saved either
        # way, and a calendar refresh that trips over an unpublished rule must not read as a refusal.
        try:
            entity = await get_entity(db, detail["entity_id"], current_user.company_id)
            await facts_service.reevaluate_applicability(db, entity, fy, current_user)
        except Exception:  # noqa: BLE001 — see above
            logger.warning("client_request_reevaluate_failed", request_id=str(request_id), fy=fy)
    return detail


@router.post("/{request_id}/items/{item_id}/return", summary="Send a reply back, with the reason")
@masked_as(ClientRequestKeys)
async def return_item(
    request_id: uuid.UUID,
    item_id: uuid.UUID,
    payload: ClientRequestReasonIn,
    current_user: Annotated[CurrentUser, Depends(require_permission(ENTITY_DOCTYPE, "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> dict:
    assert current_user.company_id is not None
    await service.return_item(db, current_user, request_id, item_id, reason=payload.reason)
    await db.commit()
    return await service.detail(db, current_user.company_id, request_id)


@router.post("/{request_id}/items/{item_id}/waive", summary="No longer needed, with the reason")
@masked_as(ClientRequestKeys)
async def waive_item(
    request_id: uuid.UUID,
    item_id: uuid.UUID,
    payload: ClientRequestReasonIn,
    current_user: Annotated[CurrentUser, Depends(require_permission(ENTITY_DOCTYPE, "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> dict:
    assert current_user.company_id is not None
    await service.waive_item(db, current_user, request_id, item_id, reason=payload.reason)
    await db.commit()
    return await service.detail(db, current_user.company_id, request_id)


@router.post(
    "/{request_id}/remind",
    summary="Remind the client now",
    description=(
        "Emails the client a fresh upload link (earlier links stop working). At most once a day: 409 "
        "ERR_ALREADY_REMINDED. Returns the reminder history."
    ),
)
@masked_as(ClientRemindNowKeys)
async def remind_now(
    request_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(require_permission(ENTITY_DOCTYPE, "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> dict:
    from app.services.reminders import requests as chasers  # noqa: PLC0415

    assert current_user.company_id is not None
    return await chasers.remind_now(db, current_user.company_id, request_id, current_user.id)


@router.get("/{request_id}/reminders", summary="Reminders sent to the client for this list")
@masked_as(ClientReminderKeys)
async def reminder_history(
    request_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(require_permission(ENTITY_DOCTYPE, "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> list[dict]:
    from app.services.reminders import requests as chasers  # noqa: PLC0415

    assert current_user.company_id is not None
    return await chasers.history(db, current_user.company_id, request_id)
