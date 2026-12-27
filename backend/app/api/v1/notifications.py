"""Mobile and web: the notification list (docs/REMINDERS_AND_NOTIFICATIONS_PLAN.md §9.2), and phone
registration for push (§9.1, not used while push is off).

Every route here works on the signed-in person's own notifications only, in any company they belong
to; nobody can read anyone else's.
"""

import uuid
from datetime import date, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field, model_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import CurrentUser, get_current_user, get_tenant_db
from app.services import notification_feed as svc
from app.services.reminders import catalogue as cat
from app.services.reminders.stages import due_label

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


class GroupOut(BaseModel):
    count: int
    label: str


class NotificationOut(BaseModel):
    id: uuid.UUID
    company_id: uuid.UUID
    company_name: str | None = None
    kind: str
    category: str | None = None
    type_label: str | None = None
    priority: str = "normal"
    title: str
    body: str | None = None
    reference_doctype: str | None = None
    reference_id: uuid.UUID | None = None
    link: dict | None = None
    actions: list[str] = Field(default_factory=list)
    due_on: date | None = None
    due_label: str | None = Field(default=None, description="Ready-made chip text: 'Due in 3 days', '7 days overdue'.")
    stage: str | None = None
    group: GroupOut | None = None
    data: dict | None = None
    created_at: datetime
    updated_at: datetime | None = None
    read_at: datetime | None = None
    resolved_at: datetime | None = None
    resolved_reason: str | None = None
    snoozed_until: datetime | None = None

    @classmethod
    def of(cls, n, company_names: dict | None = None) -> "NotificationOut":
        rtype = cat.get(n.kind)
        group = None
        if n.group_count:
            noun = rtype.group_noun if rtype else "items"
            group = GroupOut(count=n.group_count, label=f"{n.group_count} {noun}")
        actions = list(n.actions or [])
        if not actions:
            actions = ["open"] if (n.link or n.reference_id) else []
        data = dict(n.data or {})
        data.pop("due_label", None)
        if group:
            data.pop("items", None)
        return cls(
            id=n.id, company_id=n.company_id, company_name=(company_names or {}).get(n.company_id), kind=n.kind,
            category=n.category or (rtype.category if rtype else None),
            type_label=rtype.label if rtype else None, priority=n.priority or "normal", title=n.title, body=n.body,
            reference_doctype=n.reference_doctype, reference_id=n.reference_id, link=n.link, actions=actions,
            due_on=n.due_on, due_label=due_label(n.due_on, date.today()) if n.due_on else None, stage=n.stage,
            group=group, data=data or None, created_at=n.creation, updated_at=n.updated_at, read_at=n.read_at,
            resolved_at=n.resolved_at, resolved_reason=n.resolved_reason, snoozed_until=n.snoozed_until,
        )


class NotificationList(BaseModel):
    items: list[NotificationOut]
    total: int
    unread_count: int
    page: int
    page_size: int


class UnreadCount(BaseModel):
    unread_count: int


class CompanyCount(BaseModel):
    company_id: uuid.UUID
    company_name: str
    unread_count: int
    active: bool


class MarkedRead(BaseModel):
    marked: int


class ReadAllIn(BaseModel):
    company_id: uuid.UUID | None = None
    all_companies: bool = False
    category: str | None = Field(default=None, max_length=30)


class SnoozeIn(BaseModel):
    until: datetime | None = None
    preset: Literal["later_today", "tomorrow", "next_week"] | None = None

    @model_validator(mode="after")
    def _one(self) -> "SnoozeIn":
        if (self.until is None) == (self.preset is None):
            raise ValueError("Give either until or preset")
        return self


class MuteIn(BaseModel):
    this_type_only: bool = True
    until: datetime | None = None


class GroupItemOut(BaseModel):
    record_key: str
    title: str
    line: str | None = None
    due_label: str | None = None
    link: dict | None = None
    stage: str | None = None


class GroupList(BaseModel):
    notification: NotificationOut
    items: list[GroupItemOut]


class WhyOut(BaseModel):
    why: str
    type_key: str
    type_label: str | None = None
    locked: bool = False
    settings_path: str = Field(description="Web path of the setting to change.")


Me = Annotated[CurrentUser, Depends(get_current_user)]
Db = Annotated[AsyncSession, Depends(get_tenant_db)]


async def _names(db: AsyncSession, user: CurrentUser) -> dict:
    return await svc.my_companies(db, user)


@router.post(
    "/devices", response_model=DeviceOut, summary="Register this phone for push notifications",
    description="Not used while push is switched off (reminders plan §9.1). Registering the same token again "
    "just refreshes it; a token last registered by someone else moves to the person signing in.",
)
async def register_device(payload: DeviceIn, current_user: Me, db: Db) -> DeviceOut:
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
    token: Annotated[str, Query(min_length=10, max_length=500)], current_user: Me, db: Db,
) -> Response:
    await svc.unregister_device(db, current_user, token)
    return Response(status_code=204)


@router.get(
    "/notifications", response_model=NotificationList, summary="My notifications",
    description="Newest first (by updated_at: a later reminder stage moves a row to the top). In the active "
    "company, one company (`company_id`) or all of mine (`all_companies=true`). `status`: unread, all "
    "(default; snoozed ones are hidden until they come back) or resolved.",
)
async def list_notifications(
    current_user: Me, db: Db,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    unread_only: bool = False,
    status: Literal["unread", "all", "resolved"] = "all",
    category: Annotated[str | None, Query(max_length=30)] = None,
    all_companies: bool = False,
    company_id: uuid.UUID | None = None,
) -> NotificationList:
    rows, total, unread = await svc.list_for(
        db, current_user, page=page, page_size=page_size, unread_only=unread_only, status=status,
        category=category, all_companies=all_companies, company_id=company_id,
    )
    names = await _names(db, current_user)
    return NotificationList(items=[NotificationOut.of(r, names) for r in rows], total=total, unread_count=unread,
                            page=page, page_size=page_size)


@router.get("/notifications/unread-count", response_model=UnreadCount, summary="Unread notifications (the bell badge)")
async def unread_count(current_user: Me, db: Db, all_companies: bool = False) -> UnreadCount:
    return UnreadCount(unread_count=await svc.unread_count(db, current_user, all_companies=all_companies))


@router.get(
    "/notifications/companies", response_model=list[CompanyCount], summary="Unread per company",
    description="For the company filter and a badge across companies. Companies I have left are not listed.",
)
async def companies(current_user: Me, db: Db) -> list[CompanyCount]:
    return [CompanyCount(**c) for c in await svc.counts_by_company(db, current_user)]


@router.post("/notifications/read-all", response_model=MarkedRead, summary="Mark notifications read")
async def read_all(current_user: Me, db: Db, payload: ReadAllIn | None = None) -> MarkedRead:
    body = payload or ReadAllIn()
    return MarkedRead(marked=await svc.mark_all_read(
        db, current_user, company_id=body.company_id, all_companies=body.all_companies, category=body.category))


@router.post("/notifications/{notification_id}/read", response_model=NotificationOut, summary="Mark one read")
async def read_one(notification_id: uuid.UUID, current_user: Me, db: Db) -> NotificationOut:
    row = await svc.mark_read(db, current_user, notification_id)
    return NotificationOut.of(row, await _names(db, current_user))


@router.post("/notifications/{notification_id}/unread", response_model=NotificationOut, summary="Mark one unread")
async def unread_one(notification_id: uuid.UUID, current_user: Me, db: Db) -> NotificationOut:
    row = await svc.mark_unread(db, current_user, notification_id)
    return NotificationOut.of(row, await _names(db, current_user))


@router.post(
    "/notifications/{notification_id}/snooze", response_model=NotificationOut, summary="Snooze one",
    description="`{until}` or `{preset: later_today | tomorrow | next_week}` (09:00 in my time zone). It comes "
    "back unread then.",
)
async def snooze_one(notification_id: uuid.UUID, payload: SnoozeIn, current_user: Me, db: Db) -> NotificationOut:
    row = await svc.snooze(db, current_user, notification_id, until=payload.until, preset=payload.preset)
    return NotificationOut.of(row, await _names(db, current_user))


@router.post(
    "/notifications/{notification_id}/mute", response_model=NotificationOut, summary="Stop reminding me about this",
    description="No more reminders about this record (a bundle: its records), until `until` or for good. "
    "Undo from GET /me/reminders/mutes.",
)
async def mute_one(notification_id: uuid.UUID, payload: MuteIn, current_user: Me, db: Db) -> NotificationOut:
    row = await svc.mute(db, current_user, notification_id, this_type_only=payload.this_type_only,
                         until=payload.until)
    return NotificationOut.of(row, await _names(db, current_user))


@router.get("/notifications/{notification_id}/group", response_model=GroupList, summary="The records in a bundle")
async def group(notification_id: uuid.UUID, current_user: Me, db: Db) -> GroupList:
    row, items = await svc.group_items(db, current_user, notification_id)
    return GroupList(notification=NotificationOut.of(row, await _names(db, current_user)),
                     items=[GroupItemOut(**{k: i.get(k) for k in GroupItemOut.model_fields}) for i in items])


@router.get("/notifications/{notification_id}/why", response_model=WhyOut, summary="Why am I getting this?")
async def why(notification_id: uuid.UUID, current_user: Me, db: Db) -> WhyOut:
    row = await svc.get_mine(db, current_user, notification_id)
    rtype = cat.get(row.kind)
    text = row.why or (
        f"'{rtype.label}' is on for you." if rtype else "This was sent to you directly by an action in the application."
    )
    return WhyOut(why=text, type_key=row.kind, type_label=rtype.label if rtype else None,
                  locked=bool(rtype and rtype.locked), settings_path=f"/notifications/settings?type={row.kind}")
