"""Alerts: reminders started by an event, not by the clock (docs/REMINDERS_AND_NOTIFICATIONS_PLAN.md §5, §8.1).

Called by the code where the event happens, **after it has committed**: an approval asked for, a
client's upload, a person added to a client team, a role changed. ``emit`` opens its own session in
the company's context, so a failure here can never roll back or break the user's action, and it
never raises.

    await alerts.emit(company_id, "cosec.approval_waiting", [due])

The same four checks apply as for reminders (§6.1): roles, the person's choice, "only mine", and
the delivery log, so an alert is sent once per person per stage. Alerts are never bundled.
"""

from __future__ import annotations

import uuid
from datetime import date

from app.core.config import get_settings
from app.core.logging import get_logger
from app.services.reminders import catalogue as cat
from app.services.reminders.engine import Due, Outcome, deliver, resolve_record

logger = get_logger(__name__)


async def emit(company_id: uuid.UUID | None, type_key: str, dues: list[Due], *, today: date | None = None) -> Outcome:
    """Deliver event alerts to the people of one company. Never raises."""
    from app.core.database import async_session_factory, set_company_context  # noqa: PLC0415
    from app.models.core import Company  # noqa: PLC0415
    from app.services.reminders.people import load_context  # noqa: PLC0415

    out = Outcome()
    if company_id is None or not dues or not get_settings().reminders_enabled:
        return out
    rtype = cat.get(type_key)
    if rtype is None:
        logger.warning("reminders.unknown_type", type_key=type_key)
        return out
    try:
        async with async_session_factory() as db:
            await set_company_context(db, company_id)
            company = await db.get(Company, company_id)
            if company is None:
                return out
            ctx = await load_context(db, company_id, company.company_name)
            out = await deliver(db, ctx, rtype, dues, today=today or date.today(), bundle=False,
                                record_nobody=False)
            await db.commit()
    except Exception:  # noqa: BLE001 - an alert must never break the action that caused it
        logger.exception("reminders.emit_failed", type_key=type_key, company_id=str(company_id))
    return out


async def resolve(company_id: uuid.UUID | None, record_key: str, reason: str, *, kinds: list[str] | None = None) -> int:
    """Close the live notifications about a record now (paid, filed, answered). Never raises."""
    from app.core.database import async_session_factory, set_company_context  # noqa: PLC0415

    if company_id is None or not get_settings().reminders_enabled:
        return 0
    try:
        async with async_session_factory() as db:
            await set_company_context(db, company_id)
            n = await resolve_record(db, company_id, record_key, reason, kinds=kinds)
            await db.commit()
            return n
    except Exception:  # noqa: BLE001
        logger.exception("reminders.resolve_failed", record_key=record_key)
        return 0


# --- the events of Phase 1 -------------------------------------------------------------------------


async def approval_requested(company_id: uuid.UUID, approval_id: uuid.UUID) -> None:
    """An approval was asked for: tell the people who can give it, at once."""
    from app.core.database import async_session_factory, set_company_context  # noqa: PLC0415
    from app.models.core import User  # noqa: PLC0415
    from app.models.secretarial import SecretarialApproval  # noqa: PLC0415
    from app.services.reminders.finders import approval_due  # noqa: PLC0415

    try:
        async with async_session_factory() as db:
            await set_company_context(db, company_id)
            approval = await db.get(SecretarialApproval, approval_id)
            if approval is None or approval.status != "pending":
                return
            name = "Someone"
            if approval.requested_by:
                user = await db.get(User, approval.requested_by)
                name = (user.full_name if user else None) or name
            due = approval_due(approval, name, stage="new")
    except Exception:  # noqa: BLE001
        logger.exception("reminders.approval_requested_failed")
        return
    await emit(company_id, "cosec.approval_waiting", [due])


async def approval_decided(company_id: uuid.UUID, approval_id: uuid.UUID) -> None:
    """A checker decided: tell the person who asked, and close the "waiting" alerts."""
    from app.core.database import async_session_factory, set_company_context  # noqa: PLC0415
    from app.models.core import User  # noqa: PLC0415
    from app.models.secretarial import SecretarialApproval  # noqa: PLC0415

    try:
        async with async_session_factory() as db:
            await set_company_context(db, company_id)
            approval = await db.get(SecretarialApproval, approval_id)
            if approval is None or approval.status == "pending":
                return
            checker = await db.get(User, approval.decided_by) if approval.decided_by else None
            requester = approval.requested_by
            status = approval.status
            summary = approval.summary or approval.action.replace("_", " ")
            note = approval.decision_note
    except Exception:  # noqa: BLE001
        logger.exception("reminders.approval_decided_failed")
        return
    key = f"Secretarial Approval:{approval_id}"
    await resolve(company_id, key, status.capitalize(), kinds=["cosec.approval_waiting"])
    if requester is None:
        return
    who = (checker.full_name if checker else None) or "A checker"
    await emit(company_id, "cosec.approval_decided", [Due(
        "cosec.approval_decided", key, title=f"{who} {status} your request: {summary}"[:200],
        body=note or None, stage=status, reference_doctype="Secretarial Approval", reference_id=approval_id,
        link={"screen": "secretarial_approval", "id": str(approval_id),
              "web_path": f"/secretarial/approvals?approval={approval_id}"},
        only_users={requester}, mine={requester},
    )])


async def client_responded(company_id: uuid.UUID, request_id: uuid.UUID) -> None:
    """A client sent something on a request list: one alert per list a day to the firm."""
    from app.core.database import async_session_factory, set_company_context  # noqa: PLC0415
    from app.models.secretarial import (  # noqa: PLC0415
        SecretarialClientRequest,
        SecretarialClientRequestItem,
        SecretarialEntity,
    )
    from app.services.reminders.requests import responded_due  # noqa: PLC0415

    try:
        async with async_session_factory() as db:
            await set_company_context(db, company_id)
            request = await db.get(SecretarialClientRequest, request_id)
            if request is None:
                return
            items = (await db.execute(
                SecretarialClientRequestItem.__table__.select().where(
                    SecretarialClientRequestItem.request_id == request_id)
            )).mappings().all()
            received = sum(1 for i in items if i["status"] == "received")
            entity = await db.get(SecretarialEntity, request.entity_id)
            assignee = getattr(entity, "assigned_to", None) if entity else None
            due = responded_due(request, entity.entity_name if entity else "The client", received or 1,
                                date.today(), assignee)
    except Exception:  # noqa: BLE001
        logger.exception("reminders.client_responded_failed")
        return
    await resolve(company_id, f"Client Request:{request_id}", "The client answered", kinds=["requests.client_silent"])
    await emit(company_id, "requests.client_responded", [due])


async def consent_requested(invitation_id: uuid.UUID) -> None:
    """A practice emailed a request to someone who owns a company here: put it in their
    notifications as well, in one company they own."""
    from app.core.database import async_session_factory  # noqa: PLC0415
    from app.services.reminders.finders import global_consent_dues  # noqa: PLC0415

    try:
        async with async_session_factory() as db:
            by_company = await global_consent_dues(db, date.today())
    except Exception:  # noqa: BLE001
        logger.exception("reminders.consent_requested_failed")
        return
    for company_id, dues in by_company.items():
        mine = [d for d in dues if d.reference_id == invitation_id]
        if mine:
            await emit(company_id, "access.consent_waiting", mine)


async def consent_decided(company_id: uuid.UUID | None, invitation_id: uuid.UUID, reason: str,
                          recipient_email: str | None = None) -> None:
    """Answered, withdrawn or expired: close it wherever it was shown. A practice's emailed
    request was shown in a company its recipient owns; the nightly run closes it too."""
    from app.core.database import async_session_factory  # noqa: PLC0415
    from app.services.reminders.finders import consent_target_company  # noqa: PLC0415

    key = f"Engagement Invitation:{invitation_id}"
    targets = {company_id} if company_id else set()
    if recipient_email:
        try:
            async with async_session_factory() as db:
                target = await consent_target_company(db, recipient_email)
            if target:
                targets.add(target)
        except Exception:  # noqa: BLE001
            logger.exception("reminders.consent_decided_failed")
    for target in targets:
        await resolve(target, key, reason, kinds=["access.consent_waiting", "practice.client_request_received"])


async def added_to_client_team(client_key: uuid.UUID, client_name: str, user_ids: list[uuid.UUID],
                               firm_company_id: uuid.UUID, firm_name: str, removed: int = 0, *,
                               notify_business: bool = False) -> None:
    """A partner put people on a client's team: tell them (in the practice), and, when the client
    is a business that appointed the practice (``client_key`` is its company), tell its owners that
    the practice changed who works on their books."""
    today = date.today()
    if user_ids:
        await emit(firm_company_id, "practice.assigned", [Due(
            "practice.assigned", f"Client:{client_key}", title=f"You were added to {client_name}'s team"[:200],
            body="It is now in your client list.", stage=f"day:{today.isoformat()}",
            link={"screen": "practice_client", "id": str(client_key), "web_path": "/practice"},
            only_users={uid}, mine={uid},
        ) for uid in user_ids])
    if notify_business and (user_ids or removed):
        parts = []
        if user_ids:
            parts.append(f"added {len(user_ids)} {'person' if len(user_ids) == 1 else 'people'}")
        if removed:
            parts.append(f"removed {removed}")
        await emit(client_key, "access.changed", [Due(
            "access.changed", f"Practice:{firm_company_id}",
            title=f"{firm_name} {' and '.join(parts)} on your books"[:200],
            body="See who works on your records in Advisors.", stage=f"at:{uuid.uuid4().hex[:12]}",
            link={"screen": "advisors", "id": str(firm_company_id), "web_path": "/advisors"},
        )])


async def role_changed(company_id: uuid.UUID, company_name: str, user_id: uuid.UUID, roles: list[str]) -> None:
    """An owner changed what someone can do in a company: tell that person."""
    what = ", ".join(sorted(roles)) if roles else "no roles"
    await emit(company_id, "team.role_changed", [Due(
        "team.role_changed", f"Member:{user_id}", title=f"Your role in {company_name} changed"[:200],
        body=f"You now have: {what}.", stage=f"at:{uuid.uuid4().hex[:12]}",
        link={"screen": "launcher", "id": str(company_id), "web_path": "/"},
        only_users={user_id}, mine={user_id},
    )])


async def invite_accepted(company_id: uuid.UUID, user_name: str, user_id: uuid.UUID) -> None:
    """Someone accepted an invitation: tell the company's owners."""
    await emit(company_id, "team.invite_accepted", [Due(
        "team.invite_accepted", f"Member:{user_id}", title=f"{user_name} joined your company"[:200],
        body="They can sign in now with the roles you gave them.", stage="joined",
        link={"screen": "team", "id": str(user_id), "web_path": "/team"},
        exclude_users={user_id},
    )])
