"""My reminder settings (docs/REMINDERS_AND_NOTIFICATIONS_PLAN.md §9.4).

Every route is about the signed-in person's own settings, so none needs a document permission: which
types they see is worked out from the roles they hold now.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import CurrentUser, get_current_user, get_tenant_db
from app.schemas.reminders import MobileCodeIn, MobileIn, MobileOut, ReminderGeneralIn, ReminderTypeUpdateIn
from app.services.reminders import my_settings as svc

router = APIRouter(prefix="/me", tags=["mobile: reminders"])

Me = Annotated[CurrentUser, Depends(get_current_user)]
Db = Annotated[AsyncSession, Depends(get_tenant_db)]


@router.get(
    "/reminders", summary="My reminder settings, in one call",
    description="Channels switched on (draw one row per channel), general settings, categories, and the types "
    "this person may have, each with its choices (`supports`), current `setting` and where it came from "
    "(`source`). For the active company, `company_id`, or `all_companies=true`.",
)
async def get_reminders(current_user: Me, db: Db, company_id: uuid.UUID | None = None,
                        all_companies: bool = False) -> dict:
    return await svc.overview(db, current_user, company_id=company_id, all_companies=all_companies)


@router.put(
    "/reminders/types/{key}", summary="Change one reminder type",
    description="Partial body. `for`: this_company or all_companies. 422 ERR_REMINDER_LOCKED when switching off "
    "a compulsory or locked type; 422 for a channel the server does not list; 404 when the type is not "
    "available to me.",
)
async def put_type(key: str, payload: ReminderTypeUpdateIn, current_user: Me, db: Db) -> dict:
    return await svc.update_type(db, current_user, key, payload.as_body())


@router.delete("/reminders/types/{key}", summary="Back to the default (or to my all-companies setting)")
async def reset_type(
    key: str, current_user: Me, db: Db, company_id: uuid.UUID | None = None,
    applies_to: Annotated[str, Query(alias="for", pattern=r"^(this_company|all_companies)$")] = "this_company",
) -> dict:
    return await svc.reset_type(db, current_user, key, company_id=company_id,
                                all_companies=applies_to == "all_companies")


@router.put("/reminders/general", summary="Pause, daily summary, time zone, quiet hours")
async def put_general(payload: ReminderGeneralIn, current_user: Me, db: Db) -> dict:
    return await svc.update_general(db, current_user, payload.as_body())


@router.put(
    "/mobile", response_model=MobileOut, summary="Save my mobile number and send a code to confirm it",
    description="For signing in by mobile number and for WhatsApp. A 6-digit code goes to the number; confirm it "
    "with `/me/mobile/verify`. In development simulation (`OTP_DELIVERY=simulated`) nothing is sent and the code "
    "comes back in `simulated_code` to be shown on screen. With no way to send codes the number is saved "
    "unconfirmed. Confirming a number another account had confirmed moves it to this one.",
)
async def put_mobile(payload: MobileIn, current_user: Me, db: Db) -> MobileOut:
    return MobileOut(**await svc.set_mobile(db, current_user, payload.mobile))


@router.post(
    "/mobile/verify", response_model=MobileOut, summary="Confirm my mobile number with the code sent",
    description="409 ERR_WHATSAPP_OFF when codes cannot be sent (no WhatsApp and no simulation).",
)
async def verify_mobile(payload: MobileCodeIn, current_user: Me, db: Db) -> MobileOut:
    return MobileOut(**await svc.verify_mobile(db, current_user, payload.code))


@router.get("/reminders/mutes", summary="Records I stopped reminders about")
async def list_mutes(current_user: Me, db: Db) -> list[dict]:
    return await svc.mutes(db, current_user)


@router.delete("/reminders/mutes/{mute_id}", status_code=204, summary="Start reminding me again")
async def delete_mute(mute_id: uuid.UUID, current_user: Me, db: Db) -> Response:
    await svc.unmute(db, current_user, mute_id)
    return Response(status_code=204)
