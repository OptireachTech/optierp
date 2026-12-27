"""Chasing clients for request lists, and telling the firm when they go quiet (reminders plan §5.6).

To the client (an outsider, so a company setting, ``ext.client_documents``): an email with a fresh
upload link before the due date, on the day, then every few days while items are still to send, up
to a limit. To the firm (``requests.client_silent``): a notification once the client has had that
many reminders without sending anything.

The schedule is the company's (Company settings → Reminders, §7.5); the defaults are 3 days before,
on the day, every 3 days after, 5 reminders at most, tell the firm after 3.
"""

from __future__ import annotations

import uuid
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError, ValidationError
from app.core.logging import get_logger
from app.models.reminders import ReminderDelivery
from app.services.reminders.engine import Due, record_delivery
from app.services.reminders.stages import stage_for

logger = get_logger(__name__)

EXT_TYPE = "ext.client_documents"
DEFAULT_SCHEDULE = {"enabled": True, "before_days": [3, 0], "every_days": 3, "max_reminders": 5, "tell_firm_after": 3}


def schedule_of(raw: dict | None) -> dict:
    out = dict(DEFAULT_SCHEDULE)
    for key, value in (raw or {}).items():
        if key in out and value is not None:
            out[key] = value
    out["before_days"] = sorted({int(d) for d in out["before_days"] if 0 <= int(d) <= 30}, reverse=True)
    out["every_days"] = max(1, min(int(out["every_days"]), 30))
    out["max_reminders"] = max(0, min(int(out["max_reminders"]), 20))
    out["tell_firm_after"] = max(1, min(int(out["tell_firm_after"]), 20))
    out["enabled"] = bool(out["enabled"])
    return out


def _record(request_id: uuid.UUID) -> str:
    return f"Client Request:{request_id}"


async def _sent_reminders(db: AsyncSession, company_id: uuid.UUID, request_id: uuid.UUID) -> list[ReminderDelivery]:
    return list((await db.execute(select(ReminderDelivery).where(
        ReminderDelivery.company_id == company_id, ReminderDelivery.type_key == EXT_TYPE,
        ReminderDelivery.record_key == _record(request_id), ReminderDelivery.status == "sent",
    ).order_by(ReminderDelivery.creation))).scalars().all())


async def history(db: AsyncSession, company_id: uuid.UUID, request_id: uuid.UUID) -> list[dict]:
    rows = (await db.execute(select(ReminderDelivery).where(
        ReminderDelivery.company_id == company_id, ReminderDelivery.type_key == EXT_TYPE,
        ReminderDelivery.record_key == _record(request_id)).order_by(ReminderDelivery.creation))).scalars().all()
    return [{"sent_on": r.sent_on, "at": r.creation, "stage": r.stage, "status": r.status,
             "to": r.recipient.removeprefix("email:"), "reason": r.reason,
             "manual": r.stage.startswith("manual:")} for r in rows]


async def _send(db: AsyncSession, company_id: uuid.UUID, request, *, stage: str, actor_id: uuid.UUID | None,
                today: date, number: int) -> bool:
    from app.services.secretarial import client_requests  # noqa: PLC0415

    status, error = await client_requests.remind(db, company_id, request.id, actor_id=actor_id, reminder_no=number)
    await record_delivery(
        db, company_id=company_id, today=today, type_key=EXT_TYPE, record_key=_record(request.id), stage=stage,
        recipient=f"email:{request.recipient_email}", channel="email",
        status="sent" if status == "Sent" else "failed", user_id=actor_id, reason=error,
    )
    return status == "Sent"


async def remind_now(db: AsyncSession, company_id: uuid.UUID, request_id: uuid.UUID, actor_id: uuid.UUID) -> dict:
    """"Remind now" from the firm: at most once a day (409 ``ERR_ALREADY_REMINDED``)."""
    from app.models.secretarial import SecretarialClientRequest  # noqa: PLC0415

    today = date.today()
    request = await db.get(SecretarialClientRequest, request_id)
    if request is None or request.company_id != company_id:
        from app.core.exceptions import NotFoundError  # noqa: PLC0415

        raise NotFoundError("Request list not found")
    already = await db.scalar(select(func.count()).select_from(ReminderDelivery).where(
        ReminderDelivery.company_id == company_id, ReminderDelivery.type_key == EXT_TYPE,
        ReminderDelivery.record_key == _record(request_id), ReminderDelivery.sent_on == today,
        ReminderDelivery.status == "sent"))
    if already:
        raise ConflictError("The client was already reminded today", code="ERR_ALREADY_REMINDED")
    if request.status != "sent" or not request.recipient_email:
        raise ValidationError("Send the list before reminding the client", field="status")
    number = len(await _sent_reminders(db, company_id, request_id)) + 1
    ok = await _send(db, company_id, request, stage=f"manual:{today.isoformat()}", actor_id=actor_id, today=today,
                     number=number)
    await db.commit()
    return {"sent": ok, "reminder_no": number, "history": await history(db, company_id, request_id)}


async def run_for_company(db: AsyncSession, company_id: uuid.UUID, schedule: dict, today: date) -> tuple[int, list[Due]]:
    """Send today's chasers for every open list; return how many went and the firm's
    ``requests.client_silent`` dues (one per list that has gone quiet)."""
    from app.models.secretarial import SecretarialClientRequest, SecretarialClientRequestItem  # noqa: PLC0415
    from app.models.secretarial import SecretarialEntity  # noqa: PLC0415

    sched = schedule_of(schedule)
    lists = (await db.execute(select(SecretarialClientRequest).where(
        SecretarialClientRequest.company_id == company_id, SecretarialClientRequest.status == "sent",
        SecretarialClientRequest.recipient_email.is_not(None)))).scalars().all()
    sent = 0
    silent: list[Due] = []
    for request in lists:
        items = (await db.execute(select(SecretarialClientRequestItem).where(
            SecretarialClientRequestItem.request_id == request.id))).scalars().all()
        still = [i for i in items if i.status in ("pending", "returned")]
        if not still:
            continue
        reminders = await _sent_reminders(db, company_id, request.id)
        if sched["enabled"] and request.due_on is not None and len(reminders) < sched["max_reminders"]:
            stage = stage_for(request.due_on, today, before_days=sched["before_days"], after_days=[sched["every_days"]],
                              repeat_every=sched["every_days"], max_sends=sched["max_reminders"])
            done = {r.stage for r in reminders}
            sent_today = any(r.sent_on == today for r in reminders)
            if stage and stage not in done and not sent_today:
                try:
                    if await _send(db, company_id, request, stage=stage, actor_id=None, today=today,
                                   number=len(reminders) + 1):
                        sent += 1
                        reminders = await _sent_reminders(db, company_id, request.id)
                except ValidationError:
                    pass
        if len(reminders) >= sched["tell_firm_after"]:
            first = reminders[0].creation
            last_answer = max((i.responded_at for i in items if i.responded_at), default=None)
            if last_answer is None or last_answer < first:
                entity = await db.get(SecretarialEntity, request.entity_id)
                name = entity.entity_name if entity else "The client"
                silent.append(Due(
                    "requests.client_silent", _record(request.id),
                    title=f"{name} hasn't answered '{request.title}' after {len(reminders)} reminders"[:200],
                    body=f"{len(still)} of {len(items)} items are still to send"
                         + (f"; it was due on {request.due_on:%d %b %Y}." if request.due_on else "."),
                    stage=f"silent_{len(reminders)}", reference_doctype="Secretarial Client Request",
                    reference_id=request.id,
                    link={"screen": "client_request", "id": str(request.id),
                          "web_path": f"/secretarial/client-requests?id={request.id}"},
                    mine={u for u in (request.owner,) if u}, line=f"{name} · {request.title}",
                ))
    return sent, silent


def responded_due(request, entity_name: str, received: int, today: date, assignee: uuid.UUID | None) -> Due:
    return Due(
        "requests.client_responded", f"Client Request:{request.id}",
        title=f"{entity_name or 'The client'} sent items for '{request.title}'"[:200],
        body=f"{received} item{'s' if received != 1 else ''} waiting for your review.",
        stage=f"day:{today.isoformat()}", reference_doctype="Secretarial Client Request", reference_id=request.id,
        link={"screen": "client_request", "id": str(request.id),
              "web_path": f"/secretarial/client-requests?id={request.id}"},
        mine={u for u in (request.owner, assignee) if u}, line=f"{entity_name} · {request.title}",
    )
