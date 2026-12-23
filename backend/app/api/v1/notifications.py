"""Mobile: register a phone for push, and the in-app alert list."""

import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ValidationError
from app.core.security import CurrentUser, get_current_user, get_tenant_db
from app.services import notification_feed as svc

router = APIRouter(tags=["mobile: notifications"])


class DeviceIn(BaseModel):
    token: str = Field(min_length=10, max_length=500)  # the FCM / APNs token
    platform: Literal["android", "ios"]
    device_id: str | None = Field(default=None, max_length=100)
    app_version: str | None = Field(default=None, max_length=40)


class DeviceOut(BaseModel):
    platform: str
    device_id: str | None
    app_version: str | None
    last_seen_at: datetime


class NotificationOut(BaseModel):
    id: uuid.UUID
    kind: str
    title: str
    body: str | None = None
    reference_doctype: str | None = None
    reference_id: uuid.UUID | None = None
    data: dict | None = None
    created_at: datetime
    read_at: datetime | None = None

    @classmethod
    def of(cls, n) -> "NotificationOut":
        return cls(
            id=n.id, kind=n.kind, title=n.title, body=n.body, reference_doctype=n.reference_doctype,
            reference_id=n.reference_id, data=n.data, created_at=n.creation, read_at=n.read_at,
        )


class NotificationList(BaseModel):
    items: list[NotificationOut]
    total: int
    unread_count: int
    page: int
    page_size: int


class UnreadCount(BaseModel):
    unread_count: int


class MarkedRead(BaseModel):
    marked: int


@router.post(
    "/devices", response_model=DeviceOut, summary="Register this phone for push notifications",
    description="Call after sign-in and whenever the push token changes. Registering the same token "
    "again just refreshes it; a token last registered by someone else moves to the person signing in.",
)
async def register_device(
    payload: DeviceIn,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> DeviceOut:
    row = await svc.register_device(
        db, current_user, token=payload.token, platform=payload.platform,
        device_id=payload.device_id, app_version=payload.app_version,
    )
    return DeviceOut(platform=row.platform, device_id=row.device_id, app_version=row.app_version,
                     last_seen_at=row.last_seen_at)


@router.delete(
    "/devices", status_code=204, summary="Stop pushing to this phone",
    description="Call on sign-out with the same token that was registered.",
)
async def unregister_device(
    token: Annotated[str, Query(min_length=10, max_length=500)],
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> Response:
    await svc.unregister_device(db, current_user, token)
    return Response(status_code=204)


@router.get(
    "/notifications", response_model=NotificationList, summary="My alerts",
    description="The signed-in person's alerts in the active company, newest first, with the unread count.",
)
async def list_notifications(
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    unread_only: bool = False,
) -> NotificationList:
    rows, total, unread = await svc.list_for(db, current_user, page=page, page_size=page_size, unread_only=unread_only)
    return NotificationList(items=[NotificationOut.of(r) for r in rows], total=total, unread_count=unread,
                            page=page, page_size=page_size)


@router.get("/notifications/unread-count", response_model=UnreadCount, summary="Unread alerts (the bell badge)")
async def unread_count(
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> UnreadCount:
    if current_user.company_id is None:
        raise ValidationError("An active company is required")
    return UnreadCount(unread_count=await svc.unread_count(db, current_user))


@router.post("/notifications/read-all", response_model=MarkedRead, summary="Mark every alert read")
async def read_all(
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> MarkedRead:
    return MarkedRead(marked=await svc.mark_all_read(db, current_user))


@router.post("/notifications/{notification_id}/read", response_model=NotificationOut, summary="Mark one alert read")
async def read_one(
    notification_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> NotificationOut:
    return NotificationOut.of(await svc.mark_read(db, current_user, notification_id))
