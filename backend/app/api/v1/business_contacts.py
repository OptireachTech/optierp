"""The app's contacts list: people who are not under a customer or supplier (leads, other contacts).

``GET /business-contacts?include_party_contacts=true`` also lists the people under customers and
suppliers (read-only here; edit those through the Contact screens). Creating or changing a phone or
email another contact already has answers 409 with the matches; resend with ``allow_duplicate`` to
save anyway.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.idempotency import IdempotentRoute
from app.core.permissions import require_permission
from app.core.security import CurrentUser, get_tenant_db
from app.schemas.capture import (
    BusinessContactCreate, BusinessContactResponse, BusinessContactUpdate, ContactKind, ContactListItem,
)
from app.schemas.common import ListResponse, MessageResponse
from app.services import business_contacts as service

router = APIRouter(prefix="/business-contacts", tags=["contacts"], route_class=IdempotentRoute)
DOCTYPE = service.DOCTYPE
Db = Annotated[AsyncSession, Depends(get_tenant_db)]


@router.get("", response_model=ListResponse[ContactListItem], summary="Search the contacts list")
async def list_contacts(
    user: Annotated[CurrentUser, Depends(require_permission(DOCTYPE, "read"))], db: Db,
    q: Annotated[str | None, Query(description="Name, company, email or phone")] = None,
    kind: ContactKind | None = None,
    include_party_contacts: bool = False,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 50,
) -> ListResponse[ContactListItem]:
    if include_party_contacts:
        items, total = await service.list_all_contacts(db, user, q=q, kind=kind, page=page, page_size=page_size)
    else:
        rows, total = await service.list_business_contacts(db, user.company_id, q=q, kind=kind, page=page, page_size=page_size)  # type: ignore[arg-type]
        items = [ContactListItem(
            id=r.id, source="business", kind=r.kind, name=r.name, designation=r.designation, company_name=r.company_name,
            mobile=r.mobile, phone=r.phone, email=r.email) for r in rows]
    return ListResponse(items=items, total=total, page=page, page_size=page_size)


@router.post("", response_model=BusinessContactResponse, status_code=201, summary="Add a contact")
async def create_contact(
    payload: BusinessContactCreate, user: Annotated[CurrentUser, Depends(require_permission(DOCTYPE, "create"))], db: Db,
) -> BusinessContactResponse:
    return service.to_response(await service.create_business_contact(db, payload, user))


@router.get("/{contact_id}", response_model=BusinessContactResponse, summary="One contact")
async def get_contact(
    contact_id: uuid.UUID, user: Annotated[CurrentUser, Depends(require_permission(DOCTYPE, "read"))], db: Db,
) -> BusinessContactResponse:
    assert user.company_id is not None
    return service.to_response(await service.get_business_contact(db, contact_id, user.company_id))


@router.patch("/{contact_id}", response_model=BusinessContactResponse, summary="Change a contact")
async def update_contact(
    contact_id: uuid.UUID, payload: BusinessContactUpdate,
    user: Annotated[CurrentUser, Depends(require_permission(DOCTYPE, "write"))], db: Db,
) -> BusinessContactResponse:
    return service.to_response(await service.update_business_contact(db, contact_id, payload, user))


@router.delete("/{contact_id}", response_model=MessageResponse, summary="Delete a contact")
async def delete_contact(
    contact_id: uuid.UUID, user: Annotated[CurrentUser, Depends(require_permission(DOCTYPE, "delete"))], db: Db,
) -> MessageResponse:
    await service.delete_business_contact(db, contact_id, user)
    return MessageResponse(message="Contact deleted")
