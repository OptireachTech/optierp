"""Home cards for company secretaries and the compliance team, and the practice's client count
(docs/ROLE_DASHBOARD_PLAN.md §4).

Rules every card here keeps:

* **Entity access.** A person confined to some entities (``user_entity_access``) counts only those
  (``accessible_entity_ids``, the rule the secretarial lists use). Rows with no entity (practice-level
  tasks, approvals) stay visible, as they do on the task board. The builder caches these cards per
  person for that reason.
* **No secretarial records, no card.** Each returns ``None`` when the caller can see no secretarial
  entity in this organisation, so a trading company's owner is not shown "Meetings: 0". The one
  exception: on a compliance or practice Home, "Compliance due" stays with ``setup_needed``.
* Overdue = due date passed and not closed; due soon = within 7 days, as on the tax and practice cards.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import exists, false, func, or_, select, true

from app.models.practice import PracticeClient, PracticeProfile
from app.models.secretarial import (
    SecretarialApproval,
    SecretarialClientRequest,
    SecretarialClientRequestItem,
    SecretarialComplianceItem,
    SecretarialDsc,
    SecretarialEntity,
    SecretarialMeeting,
    SecretarialTask,
)
from app.models.secretarial.compliance import CLOSED_STATUSES
from app.models.secretarial.practice import TASK_CLOSED_STATUSES
from app.services import dashboard_series as monthly
from app.services.dashboard_common import (
    DUE_SOON_DAYS,
    CardResult,
    Ctx,
    deadline_tone,
    due_status,
    join,
    months_ahead,
    plural,
    series,
)
from app.services.reports import common
from app.services.secretarial.common import accessible_entity_ids

Item = SecretarialComplianceItem
IST = ZoneInfo("Asia/Kolkata")
DSC_WINDOW_DAYS = 30
MEETING_WINDOW_DAYS = 30
EVIDENCE_LOOKBACK_DAYS = 365
LIVE_MEETING = ("draft", "scheduled", "circulated")
MEETING_LABEL = {"board": "Board meeting", "agm": "AGM", "egm": "EGM", "committee": "Committee meeting",
                 "partners": "Partners' meeting"}

Allowed = frozenset | None


def _in(col, allowed: Allowed, *, or_null: bool = False):
    """``col`` within the caller's entities (always true when they are not restricted)."""
    if allowed is None:
        return true()
    cond = col.in_(allowed) if allowed else false()
    return or_(cond, col.is_(None)) if or_null else cond


async def _scope(c: Ctx) -> Allowed | str:
    """The caller's entities, or "none" when they can see no secretarial entity here."""
    allowed = await accessible_entity_ids(c.db, c.company_id)
    found = await c.db.scalar(select(exists().where(
        SecretarialEntity.company_id == c.company_id, _in(SecretarialEntity.id, allowed))))
    return allowed if found else "none"


def _day_start(d: date) -> datetime:
    return datetime.combine(d, time.min, tzinfo=IST)


# --- obligations ------------------------------------------------------------------------------


async def obligations(c: Ctx) -> CardResult | None:
    allowed = await _scope(c)
    if allowed == "none":
        if c.persona not in ("compliance", "practice"):
            return None
        # A company secretary's Home is never blank: before the first company or LLP is set up
        # it says so, rather than hiding every card.
        return Decimal(0), None, {"setup_needed": True, "_tone": "neutral",
                                  "_summary": "No company or LLP set up in Secretarial yet"}
    open_ = (Item.company_id == c.company_id, Item.status.notin_(CLOSED_STATUSES), _in(Item.entity_id, allowed))
    soon, month = c.today + timedelta(days=DUE_SOON_DAYS), c.today + timedelta(days=30)
    row = (await c.db.execute(
        select(
            func.count().filter(Item.due_on < c.today),
            func.count().filter(Item.due_on >= c.today, Item.due_on <= soon),
            func.count().filter(Item.due_on >= c.today, Item.due_on <= month),
            func.count(),
            func.count().filter(Item.assigned_to_user_id == c.user.id),
        ).where(*open_)
    )).one()
    overdue, due_week, due_month, open_total, mine = (int(x) for x in row)

    # This financial year so far: how much of what fell due is done.
    fy = common.indian_fy(c.today)
    done_row = (await c.db.execute(
        select(func.count().filter(Item.status.in_(("completed", "filed"))), func.count()).where(
            Item.company_id == c.company_id, _in(Item.entity_id, allowed),
            Item.status.notin_(("not_applicable", "waived")),
            Item.due_on >= fy.from_date, Item.due_on <= c.today,
        )
    )).one()
    done, fell_due = int(done_row[0]), int(done_row[1])
    pct = round(Decimal(done) * 100 / fell_due) if fell_due else None

    nxt = (await c.db.execute(
        select(Item.id, Item.title, Item.form_code, Item.due_on, Item.status, Item.assigned_to_user_id,
               SecretarialEntity.entity_name)
        .join(SecretarialEntity, SecretarialEntity.id == Item.entity_id)
        .where(*open_, Item.due_on <= month).order_by(Item.due_on, SecretarialEntity.entity_name).limit(8)
    )).all()
    ahead = await monthly.due_ahead(c.db, open_, Item.due_on, c.today)
    return Decimal(overdue + due_week), None, {
        "overdue": overdue,
        "due_within_7_days": due_week,
        "due_within_30_days": due_month,
        "open_total": open_total,
        "assigned_to_me": mine,
        "completion": {"fy": f"{fy.from_date.year}-{str(fy.to_date.year)[2:]}", "done": done, "fell_due": fell_due, "pct": pct},
        "next_items": [{
            "item_id": r.id, "obligation": r.title, "form": r.form_code, "entity_name": r.entity_name,
            "due_date": r.due_on, "days_left": (r.due_on - c.today).days, "status": due_status((r.due_on - c.today).days),
            "assigned_to_me": r.assigned_to_user_id == c.user.id,
        } for r in nxt],
        "_series": series("next_12_months", "count", months_ahead(c.today), ahead),
        "_tone": deadline_tone(overdue, due_week),
        "_summary": join([f"{overdue} overdue" if overdue else "", f"{due_week} due this week" if due_week else "",
                          f"{pct}% of this year's done" if pct is not None else ""], "Nothing due in the next 30 days"),
    }


# --- meetings ---------------------------------------------------------------------------------


async def meetings(c: Ctx) -> CardResult | None:
    allowed = await _scope(c)
    if allowed == "none":
        return None
    M = SecretarialMeeting
    mine = (M.company_id == c.company_id, _in(M.entity_id, allowed))
    start = _day_start(c.today)
    upcoming = (*mine, M.status.in_(LIVE_MEETING), M.scheduled_at >= start,
                M.scheduled_at < start + timedelta(days=MEETING_WINDOW_DAYS + 1))
    month_start = c.today.replace(day=1)
    next_month = (month_start + timedelta(days=32)).replace(day=1)
    notice_open = (M.status.in_(("draft", "scheduled")), M.notice_sent_on.is_(None), M.scheduled_at >= start)
    minutes_open = (M.status.in_(("held", "minutes_draft")), M.minutes_signed_on.is_(None))
    row = (await c.db.execute(
        select(
            func.count().filter(*upcoming[2:]),
            func.count().filter(M.status != "cancelled", M.scheduled_at >= _day_start(month_start),
                                M.scheduled_at < _day_start(next_month)),
            func.count().filter(*notice_open, M.notice_due_on < c.today),
            func.count().filter(*notice_open, M.notice_due_on >= c.today, M.notice_due_on <= c.today + timedelta(days=DUE_SOON_DAYS)),
            func.count().filter(*minutes_open),
            func.count().filter(*minutes_open, M.minutes_signed_due_on < c.today),
        ).where(*mine)
    )).one()
    n_upcoming, this_month, notice_late, notice_soon, minutes_pending, minutes_late = (int(x) for x in row)
    nxt = (await c.db.execute(
        select(M.id, M.meeting_type, M.title, M.serial_no, M.scheduled_at, M.mode, M.notice_sent_on,
               SecretarialEntity.entity_name)
        .join(SecretarialEntity, SecretarialEntity.id == M.entity_id)
        .where(*upcoming).order_by(M.scheduled_at).limit(5)
    )).all()
    first = nxt[0] if nxt else None
    return Decimal(n_upcoming), None, {
        "this_month": this_month,
        "notices_overdue": notice_late,
        "notices_due_within_7_days": notice_soon,
        "minutes_pending": minutes_pending,
        "minutes_overdue": minutes_late,
        "window_days": MEETING_WINDOW_DAYS,
        "next": [{
            "meeting_id": r.id, "type": r.meeting_type, "type_label": MEETING_LABEL.get(r.meeting_type, r.meeting_type),
            "title": r.title, "serial_no": r.serial_no, "entity_name": r.entity_name,
            "scheduled_at": r.scheduled_at, "mode": r.mode, "notice_sent": r.notice_sent_on is not None,
        } for r in nxt],
        "_tone": "critical" if notice_late or minutes_late else "warning" if notice_soon else "neutral",
        "_summary": join([
            f"Next: {MEETING_LABEL.get(first.meeting_type, first.meeting_type)}, {first.scheduled_at.astimezone(IST):%d %b}" if first else "",
            plural(notice_late, "notice") + " late" if notice_late else "",
            f"{plural(minutes_pending, 'minutes book', 'minutes books')} to sign" if minutes_pending else "",
        ], "No meetings in the next 30 days"),
    }


# --- evidence ---------------------------------------------------------------------------------


async def evidence_pending(c: Ctx) -> CardResult | None:
    """Work marked done with no proof on file, and documents still awaited from clients."""
    allowed = await _scope(c)
    if allowed == "none":
        return None
    since = c.today - timedelta(days=EVIDENCE_LOOKBACK_DAYS)
    missing = int(await c.db.scalar(select(func.count()).select_from(Item).where(
        Item.company_id == c.company_id, _in(Item.entity_id, allowed),
        Item.status.in_(("completed", "filed")), Item.evidence_file_id.is_(None),
        func.coalesce(Item.filed_on, Item.completed_on, Item.due_on) >= since,
    )) or 0)
    detail: dict[str, Any] = {"done_without_evidence": missing, "lookback_days": EVIDENCE_LOOKBACK_DAYS}
    awaited = to_review = late_requests = 0
    if c.can("Secretarial Entity"):  # client requests are read under Secretarial Entity
        R, RI = SecretarialClientRequest, SecretarialClientRequestItem
        sent = (R.company_id == c.company_id, R.status == "sent", _in(R.entity_id, allowed))
        row = (await c.db.execute(
            select(func.count().filter(RI.status.in_(("pending", "returned"))), func.count().filter(RI.status == "received"))
            .join(R, R.id == RI.request_id).where(*sent)
        )).one()
        awaited, to_review = int(row[0]), int(row[1])
        open_items = func.count().filter(RI.status.in_(("pending", "received", "returned")))
        reqs = (await c.db.execute(
            select(R.id, R.title, R.due_on, SecretarialEntity.entity_name, open_items.label("open_items"))
            .join(RI, RI.request_id == R.id).join(SecretarialEntity, SecretarialEntity.id == R.entity_id)
            .where(*sent).group_by(R.id, R.title, R.due_on, SecretarialEntity.entity_name)
            .having(open_items > 0).order_by(R.due_on.is_(None), R.due_on)
        )).all()
        late_requests = sum(1 for r in reqs if r.due_on and r.due_on < c.today)
        detail.update({
            "awaited_from_clients": awaited,
            "received_to_review": to_review,
            "requests_overdue": late_requests,
            "requests": [{"request_id": r.id, "title": r.title, "entity_name": r.entity_name, "due_date": r.due_on,
                          "open_items": int(r.open_items)} for r in reqs[:5]],
        })
    total = missing + awaited + to_review
    detail["_tone"] = "critical" if late_requests else "warning" if total else "good"
    detail["_summary"] = join([
        f"{missing} done without proof" if missing else "",
        f"{awaited} awaited from clients" if awaited else "",
        f"{to_review} to review" if to_review else "",
    ], "All evidence on file")
    return Decimal(total), None, detail


# --- tasks ------------------------------------------------------------------------------------


async def sec_tasks(c: Ctx) -> CardResult | None:
    allowed = await _scope(c)
    if allowed == "none":
        return None
    T = SecretarialTask
    live = (T.company_id == c.company_id, T.status.notin_(TASK_CLOSED_STATUSES), _in(T.entity_id, allowed, or_null=True))
    me = T.assigned_to_user_id == c.user.id
    week = c.today + timedelta(days=DUE_SOON_DAYS)
    row = (await c.db.execute(
        select(
            func.count().filter(me),
            func.count().filter(me, T.due_on < c.today),
            func.count().filter(me, T.due_on >= c.today, T.due_on <= week),
            func.count(),
            func.count().filter(T.due_on < c.today),
            func.count().filter(T.status == "blocked"),
            func.count().filter(T.assigned_to_user_id.is_(None)),
        ).where(*live)
    )).one()
    mine, mine_late, mine_week, team, team_late, blocked, unassigned = (int(x) for x in row)
    nxt = (await c.db.execute(
        select(T.id, T.title, T.entity_name, T.due_on, T.status, T.priority)
        .where(*live, me).order_by(T.due_on.is_(None), T.due_on, T.creation).limit(5)
    )).all()
    return Decimal(mine), None, {
        "mine_overdue": mine_late,
        "mine_due_within_7_days": mine_week,
        "team_open": team,
        "team_overdue": team_late,
        "blocked": blocked,
        "unassigned": unassigned,
        "my_next": [{"task_id": r.id, "title": r.title, "entity_name": r.entity_name, "due_date": r.due_on,
                     "status": r.status, "priority": r.priority} for r in nxt],
        "_tone": deadline_tone(mine_late, mine_week) if mine else "neutral",
        "_summary": join([f"{mine_late} overdue" if mine_late else "", f"{mine_week} due this week" if mine_week else "",
                          "" if mine else "None for you", f"{team} open in the team" if team else ""], "No open tasks"),
    }


# --- approvals --------------------------------------------------------------------------------


async def sec_approvals(c: Ctx) -> CardResult | None:
    """Requests waiting for this person to approve (never their own), else their own requests."""
    allowed = await _scope(c)
    if allowed == "none":
        return None
    A = SecretarialApproval
    pending = (A.company_id == c.company_id, A.status == "pending", _in(A.entity_id, allowed, or_null=True))
    deciding = c.can("Secretarial Approval", "submit")
    row = (await c.db.execute(
        select(func.count().filter(A.requested_by != c.user.id), func.count().filter(A.requested_by == c.user.id),
               func.min(A.creation)).where(*pending)
    )).one()
    for_me, mine, oldest = int(row[0]), int(row[1]), row[2]
    shown = (A.requested_by != c.user.id) if deciding else (A.requested_by == c.user.id)
    rows = (await c.db.execute(
        select(A.id, A.action, A.doctype, A.creation, A.requested_reason, SecretarialEntity.entity_name)
        .outerjoin(SecretarialEntity, SecretarialEntity.id == A.entity_id)
        .where(*pending, shown).order_by(A.creation).limit(5)
    )).all()
    value = for_me if deciding else mine
    return Decimal(value), None, {
        "awaiting_my_decision": for_me if deciding else None,
        "my_requests_pending": mine,
        "oldest_pending_days": (c.today - oldest.astimezone(IST).date()).days if oldest else None,
        "items": [{"approval_id": r.id, "action": r.action, "doctype": r.doctype, "entity_name": r.entity_name,
                   "requested_at": r.creation, "reason": r.requested_reason} for r in rows],
        "_tone": "warning" if value else "good",
        "_summary": join([f"{for_me} for you to decide" if deciding and for_me else "",
                          f"{mine} of yours waiting" if mine else ""], "Nothing waiting for approval"),
    }


# --- digital signatures -----------------------------------------------------------------------


async def dsc_expiring(c: Ctx) -> CardResult | None:
    allowed = await _scope(c)
    if allowed == "none":
        return None
    D = SecretarialDsc
    horizon = c.today + timedelta(days=DSC_WINDOW_DAYS)
    rows = (await c.db.execute(
        select(D.id, D.holder_name, D.expires_on, D.custodian, SecretarialEntity.entity_name)
        .outerjoin(SecretarialEntity, SecretarialEntity.id == D.entity_id)
        .where(D.company_id == c.company_id, D.status == "active", D.expires_on.is_not(None), D.expires_on <= horizon,
               _in(D.entity_id, allowed, or_null=True))
        .order_by(D.expires_on)
    )).all()
    expired = sum(1 for r in rows if r.expires_on < c.today)
    return Decimal(len(rows)), None, {
        "expired": expired,
        "expiring_within_30_days": len(rows) - expired,
        "items": [{"dsc_id": r.id, "holder_name": r.holder_name, "entity_name": r.entity_name, "custodian": r.custodian,
                   "expires_on": r.expires_on, "days_left": (r.expires_on - c.today).days} for r in rows[:8]],
        "_tone": "critical" if expired else "warning" if rows else "good",
        "_summary": join([f"{expired} expired" if expired else "",
                          f"{len(rows) - expired} expiring within 30 days" if len(rows) - expired else ""],
                         "No signatures expiring this month"),
    }


# --- practice clients -------------------------------------------------------------------------


async def practice_clients(c: Ctx) -> CardResult | None:
    """The clients this person works on: every client for a partner or practice manager."""
    from app.services.practice import assignments  # noqa: PLC0415

    if await c.db.scalar(select(PracticeProfile.id).where(PracticeProfile.company_id == c.company_id)) is None:
        return None
    where = [PracticeClient.company_id == c.company_id, PracticeClient.relationship != "self"]
    everyone = await assignments.can_see_all(c.db, c.user, c.company_id)
    if not everyone:
        where.append(PracticeClient.id.in_(await assignments.assigned_client_ids(c.db, c.company_id, c.user.id)))
    by_status = dict((await c.db.execute(
        select(PracticeClient.status, func.count()).where(*where).group_by(PracticeClient.status))).all())
    by_kind = dict((await c.db.execute(
        select(PracticeClient.relationship, func.count()).where(*where).group_by(PracticeClient.relationship))).all())
    total = sum(by_status.values())
    onboarding = int(by_status.get("onboarding", 0))
    return Decimal(total), None, {
        "by_status": by_status,
        "by_kind": by_kind,
        "scope": "all clients" if everyone else "clients assigned to you",
        "_summary": join([f"{by_kind.get('managed', 0)} managed, {by_kind.get('connected', 0)} connected" if total else "",
                          f"{onboarding} onboarding" if onboarding else ""], "No clients yet"),
    }
