"""Finders: "what is due today?" for each reminder type (docs/REMINDERS_AND_NOTIFICATIONS_PLAN.md §5, §8.1).

Each finder runs inside one company's context and returns every record that is **open** for its type
(not only the ones with a stage today): the engine works out the stage per person, and a record the
finder no longer returns is resolved (§8.3). ``closed`` gives the reason ("Paid", "Cancelled") for
records that dropped out, where one can be told.

The finders reuse what the application already computes: invoice outstanding and due dates, the TDS
payable report, the advance-tax calendar, the secretarial compliance calendar and tasks, the drafts
queue (``/me/pending``) and the advisor invitations.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import func, select, union_all
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.models.core import Company
from app.services.reminders import filing
from app.services.reminders.engine import Due
from app.services.reminders.people import PersonContext
from app.services.reminders.stages import rupees, when_words

logger = get_logger(__name__)


@dataclass
class FinderRun:
    db: AsyncSession
    company: Company
    ctx: PersonContext
    today: date

    @property
    def company_id(self) -> uuid.UUID:
        return self.company.id


Finder = Callable[[FinderRun], Awaitable[list[Due]]]
Closer = Callable[[FinderRun, set[str]], Awaitable[dict[str, str]]]


def _key(doctype: str, record_id: uuid.UUID) -> str:
    return f"{doctype}:{record_id}"


def _id_of(record_key: str) -> uuid.UUID | None:
    try:
        return uuid.UUID(record_key.split(":", 1)[1])
    except (IndexError, ValueError):
        return None


# --- money -------------------------------------------------------------------------------------


async def _invoices(run: FinderRun, *, sales: bool, lo: date | None, hi: date | None) -> list:
    from app.models.accounts.invoicing import PurchaseInvoice, SalesInvoice  # noqa: PLC0415
    from app.models.buying import Supplier  # noqa: PLC0415
    from app.models.selling import Customer  # noqa: PLC0415

    model, party, party_name, party_fk = (
        (SalesInvoice, Customer, Customer.customer_name, SalesInvoice.customer_id) if sales
        else (PurchaseInvoice, Supplier, Supplier.supplier_name, PurchaseInvoice.supplier_id)
    )
    stmt = (
        select(model.id, model.name, model.due_date, model.outstanding_amount, model.owner, party_name,
               *([PurchaseInvoice.bill_no] if not sales else []))
        .join(party, party.id == party_fk)
        .where(model.company_id == run.company_id, model.docstatus == 1, model.outstanding_amount > 0,
               model.due_date.is_not(None), model.is_return.is_(False))
    )
    if lo is not None:
        stmt = stmt.where(model.due_date >= lo)
    if hi is not None:
        stmt = stmt.where(model.due_date <= hi)
    return (await run.db.execute(stmt)).all()


async def receivable_invoice_overdue(run: FinderRun) -> list[Due]:
    out = []
    for row in await _invoices(run, sales=True, lo=None, hi=run.today - timedelta(days=1)):
        days = (run.today - row.due_date).days
        amount = rupees(row.outstanding_amount)
        out.append(Due(
            "receivable.invoice_overdue", _key("Sales Invoice", row.id),
            title=f"{row.name} is {days} day{'s' if days != 1 else ''} overdue",
            body=f"{row.customer_name} owes {amount}. It was due on {row.due_date:%d %b %Y}.",
            due_on=row.due_date, reference_doctype="Sales Invoice", reference_id=row.id,
            link={"screen": "sales_invoice", "id": str(row.id), "web_path": f"/sales-invoices/{row.id}"},
            data={"amount": str(row.outstanding_amount), "party": row.customer_name, "number": row.name},
            mine={row.owner} if row.owner else set(), own_area="selling", record_owner=row.owner,
            line=f"{row.name} · {row.customer_name} · {amount} · {days} days overdue",
        ))
    return out


async def _closed_invoices(run: FinderRun, keys: set[str], *, sales: bool) -> dict[str, str]:
    from app.models.accounts.invoicing import PurchaseInvoice, SalesInvoice  # noqa: PLC0415

    model = SalesInvoice if sales else PurchaseInvoice
    ids = {k: _id_of(k) for k in keys if not k.startswith("group:")}
    if not ids:
        return {}
    rows = {r.id: r for r in (await run.db.execute(
        select(model.id, model.docstatus, model.outstanding_amount, model.due_date).where(
            model.id.in_([i for i in ids.values() if i])))).all()}
    out = {}
    for key, rid in ids.items():
        row = rows.get(rid) if rid else None
        if row is None:
            out[key] = "Deleted"
        elif row.docstatus == 2:
            out[key] = "Cancelled"
        elif (row.outstanding_amount or 0) <= 0:
            out[key] = "Paid"
        elif row.due_date and row.due_date < run.today:
            out[key] = "Now overdue"
    return out


async def closed_sales(run: FinderRun, keys: set[str]) -> dict[str, str]:
    return await _closed_invoices(run, keys, sales=True)


async def closed_purchases(run: FinderRun, keys: set[str]) -> dict[str, str]:
    return await _closed_invoices(run, keys, sales=False)


def _bill_due(row, today: date, *, overdue: bool) -> Due:
    amount = rupees(row.outstanding_amount)
    ref = f" ({row.bill_no})" if row.bill_no else ""
    if overdue:
        days = (today - row.due_date).days
        title = f"Bill {row.name}{ref} is {days} day{'s' if days != 1 else ''} overdue"
        line = f"{row.name} · {row.supplier_name} · {amount} · {days} days overdue"
    else:
        title = f"Bill {row.name} from {row.supplier_name} ({amount}) is due {when_words(row.due_date, today)}"
        line = f"{row.name} · {row.supplier_name} · {amount} · due {row.due_date:%d %b}"
    return Due(
        "payable.bill_overdue" if overdue else "payable.bill_due_soon", _key("Purchase Invoice", row.id),
        title=title, body=f"{row.supplier_name}: {amount} still to pay. Due on {row.due_date:%d %b %Y}.",
        due_on=row.due_date, reference_doctype="Purchase Invoice", reference_id=row.id,
        link={"screen": "purchase_invoice", "id": str(row.id), "web_path": f"/purchase-invoices/{row.id}"},
        data={"amount": str(row.outstanding_amount), "party": row.supplier_name, "number": row.name},
        mine={row.owner} if row.owner else set(), own_area="buying", record_owner=row.owner, line=line,
    )


async def payable_bill_due_soon(run: FinderRun) -> list[Due]:
    rows = await _invoices(run, sales=False, lo=run.today, hi=run.today + timedelta(days=7))
    return [_bill_due(r, run.today, overdue=False) for r in rows]


async def payable_bill_overdue(run: FinderRun) -> list[Due]:
    rows = await _invoices(run, sales=False, lo=None, hi=run.today - timedelta(days=1))
    return [_bill_due(r, run.today, overdue=True) for r in rows]


# --- GST, TDS, income tax ----------------------------------------------------------------------

_STATUTORY_LINK = {"screen": "statutory_calendar", "web_path": "/analytics-reports?report=statutory-calendar"}


async def _gst_applies(run: FinderRun) -> bool:
    from app.services import gst_settings  # noqa: PLC0415

    if not (run.company.tax_id or "").strip():
        return False
    try:
        return not await gst_settings.is_composition(run.db, run.company_id)
    except Exception:  # noqa: BLE001 — an unreadable setting must not stop the other types
        return True


def _since(run: FinderRun) -> date:
    created = run.company.creation
    return created.date() if isinstance(created, datetime) else run.today


async def _gst(run: FinderRun, *, late: bool) -> list[Due]:
    if not await _gst_applies(run):
        return []
    lo, hi = (run.today - timedelta(days=120), run.today - timedelta(days=1)) if late else (
        run.today, run.today + timedelta(days=7))
    obligations = filing.gst_obligations(lo, hi, not_before=_since(run))
    done = await filing.marks(run.db, run.company_id, [o.key for o in obligations])
    out = []
    for ob in obligations:
        if ob.key in done:
            continue
        if late:
            title = f"{ob.what} was due on {ob.due_on:%d %b}"
            body = "The late fee grows each day. Mark it filed if it is done."
        else:
            title = f"{ob.what} is due on {ob.due_on:%d %b} ({when_words(ob.due_on, run.today)})"
            body = "File it on the GST portal, then mark it filed here."
        out.append(Due(
            "gst.return_late" if late else "gst.return_due", ob.key, title=title, body=body, due_on=ob.due_on,
            link={**_STATUTORY_LINK, "id": ob.key}, data={"obligation_key": ob.key, "form": ob.form},
            line=f"{ob.what} · due {ob.due_on:%d %b}",
        ))
    return out


async def gst_return_due(run: FinderRun) -> list[Due]:
    return await _gst(run, late=False)


async def gst_return_late(run: FinderRun) -> list[Due]:
    return await _gst(run, late=True)


async def closed_filings(run: FinderRun, keys: set[str]) -> dict[str, str]:
    done = await filing.marks(run.db, run.company_id, [k for k in keys if not k.startswith("group:")])
    return {k: f"Marked filed on {m.filed_on:%d %b %Y}" for k, m in done.items()}


async def tds_deposit_due(run: FinderRun) -> list[Due]:
    from app.services.reports.tds import challan_due, tds_payable_vs_deposited  # noqa: PLC0415

    try:
        report = await tds_payable_vs_deposited(run.db, run.company_id, as_of=run.today)
    except Exception:  # noqa: BLE001
        logger.warning("reminders_tds_report_failed", company_id=str(run.company_id))
        return []
    out = []
    for row in report.rows:
        if not row.get("unpaid") or row["unpaid"] <= 0:
            continue
        month: date = row["month"]
        due = challan_due(month)
        if due < run.today:
            continue  # tds.deposit_due warns before the date; the statutory calendar shows what is late
        key = f"TDSPAY:{month:%Y-%m}"
        amount = rupees(row["unpaid"])
        out.append(Due(
            "tds.deposit_due", key, title=f"Deposit TDS of {amount} for {month:%B %Y} by {due:%d %b}",
            body=f"Sections: {row.get('sections') or 'TDS'}. Interest runs at 1.5% a month after the due date.",
            due_on=due, link={**_STATUTORY_LINK, "id": key}, data={"amount": str(row["unpaid"])},
            line=f"TDS {month:%b %Y} · {amount} · by {due:%d %b}",
        ))
    return out


async def tds_return_due(run: FinderRun) -> list[Due]:
    if not (run.company.tan or "").strip():
        return []
    obligations = filing.tds_return_obligations(
        run.today - timedelta(days=60), run.today + timedelta(days=7), not_before=_since(run))
    done = await filing.marks(run.db, run.company_id, [o.key for o in obligations])
    out = []
    for ob in obligations:
        if ob.key in done:
            continue
        late = ob.due_on < run.today
        title = (f"{ob.what} was due on {ob.due_on:%d %b}" if late
                 else f"{ob.what} is due on {ob.due_on:%d %b} ({when_words(ob.due_on, run.today)})")
        out.append(Due(
            "tds.return_due", ob.key, title=title,
            body=("Late fee of ₹200 a day (Section 234E). Mark it filed if it is done." if late
                  else "File it on the TRACES / income-tax portal, then mark it filed here."),
            due_on=ob.due_on, link={**_STATUTORY_LINK, "id": ob.key}, data={"obligation_key": ob.key},
            line=f"{ob.what} · due {ob.due_on:%d %b}",
        ))
    return out


async def incometax_advance_tax_due(run: FinderRun) -> list[Due]:
    from app.models import statutory as stat  # noqa: PLC0415
    from app.services.taxation import calendar as calendar_service  # noqa: PLC0415

    ay = await run.db.scalar(select(stat.AssessmentYear).where(
        stat.AssessmentYear.fy_start <= run.today, stat.AssessmentYear.fy_end >= run.today))
    if ay is None:
        return []
    try:
        cal = await calendar_service.get_advance_tax_calendar(run.db, run.company_id, ay_code=ay.code)
    except Exception:  # noqa: BLE001 — no computation or estimate yet: nothing to remind about
        return []
    out = []
    for inst in cal.instalments:
        if inst.shortfall <= 0 or not (run.today <= inst.due_date <= run.today + timedelta(days=7)):
            continue
        key = f"ADVTAX:{ay.code}:{inst.code}"
        out.append(Due(
            "incometax.advance_tax_due", key,
            title=f"Advance tax instalment due {inst.due_date:%d %b}: shortfall {rupees(inst.shortfall)}",
            body=f"{inst.label} for AY {ay.code}. Paid so far {rupees(inst.paid_to_date)} of "
                 f"{rupees(inst.required_cumulative)} required by then.",
            due_on=inst.due_date, link={**_STATUTORY_LINK, "id": key}, data={"shortfall": str(inst.shortfall)},
            line=f"Advance tax {inst.label} · {rupees(inst.shortfall)} · {inst.due_date:%d %b}",
        ))
    return out


async def closed_advance_tax(run: FinderRun, keys: set[str]) -> dict[str, str]:  # noqa: ARG001
    return {k: "Paid, or no shortfall left" for k in keys}


# --- company law -------------------------------------------------------------------------------


async def _entity_names(run: FinderRun, ids: set[uuid.UUID]) -> dict[uuid.UUID, str]:
    from app.models.secretarial import SecretarialEntity  # noqa: PLC0415

    if not ids:
        return {}
    return dict((await run.db.execute(
        select(SecretarialEntity.id, SecretarialEntity.entity_name).where(SecretarialEntity.id.in_(list(ids))))).all())


async def _compliance(run: FinderRun, *, overdue: bool) -> list[Due]:
    from app.models.secretarial import PracticeClientIndex, SecretarialComplianceItem, SecretarialTask  # noqa: PLC0415
    from app.models.secretarial.compliance import CLOSED_STATUSES  # noqa: PLC0415
    from app.models.secretarial.practice import TASK_CLOSED_STATUSES  # noqa: PLC0415

    item = SecretarialComplianceItem
    stmt = select(item).where(item.company_id == run.company_id, item.status.notin_(CLOSED_STATUSES))
    stmt = stmt.where(item.due_on < run.today) if overdue else stmt.where(
        item.due_on >= run.today, item.due_on <= run.today + timedelta(days=30))
    rows = (await run.db.execute(stmt)).scalars().all()
    if not rows:
        return []
    names = await _entity_names(run, {r.entity_id for r in rows})
    task_holders: dict[uuid.UUID, set[uuid.UUID]] = {}
    for item_id, user_id in (await run.db.execute(
        select(SecretarialTask.item_id, SecretarialTask.assigned_to_user_id).where(
            SecretarialTask.company_id == run.company_id, SecretarialTask.item_id.in_([r.id for r in rows]),
            SecretarialTask.status.notin_(tuple(TASK_CLOSED_STATUSES)),
            SecretarialTask.assigned_to_user_id.is_not(None)))).all():
        task_holders.setdefault(item_id, set()).add(user_id)
    reviewers = dict((await run.db.execute(
        select(PracticeClientIndex.entity_id, PracticeClientIndex.assigned_to_user_id).where(
            PracticeClientIndex.company_id == run.company_id,
            PracticeClientIndex.entity_id.in_({r.entity_id for r in rows})))).all())
    out = []
    for row in rows:
        entity = names.get(row.entity_id, "")
        what = row.form_code or row.title
        mine = {u for u in (row.assigned_to_user_id, reviewers.get(row.entity_id)) if u} | task_holders.get(row.id, set())
        if overdue:
            days = (run.today - row.due_on).days
            title = f"{what} for {entity} is {days} day{'s' if days != 1 else ''} overdue"
            body = f"{row.title}. It was due on {row.due_on:%d %b %Y}. Additional fees may run each day."
        else:
            title = f"{what} for {entity} is due on {row.due_on:%d %b} ({when_words(row.due_on, run.today)})"
            body = f"{row.title}, financial year {row.fy}." if row.fy else row.title
        out.append(Due(
            "cosec.filing_overdue" if overdue else "cosec.filing_due", _key("Secretarial Compliance Item", row.id),
            title=title, body=body, due_on=row.due_on,
            reference_doctype="Secretarial Compliance Item", reference_id=row.id,
            link={"screen": "compliance_item", "id": str(row.id), "web_path": f"/secretarial/compliance?item={row.id}"},
            data={"entity": entity, "form": row.form_code}, mine=mine,
            line=f"{what} · {entity} · {row.due_on:%d %b}",
        ))
    return out


async def cosec_filing_due(run: FinderRun) -> list[Due]:
    return await _compliance(run, overdue=False)


async def cosec_filing_overdue(run: FinderRun) -> list[Due]:
    return await _compliance(run, overdue=True)


async def closed_compliance(run: FinderRun, keys: set[str]) -> dict[str, str]:
    from app.models.secretarial import SecretarialComplianceItem  # noqa: PLC0415

    ids = {k: _id_of(k) for k in keys if not k.startswith("group:")}
    rows = dict((await run.db.execute(select(SecretarialComplianceItem.id, SecretarialComplianceItem.status).where(
        SecretarialComplianceItem.id.in_([i for i in ids.values() if i])))).all()) if ids else {}
    words = {"filed": "Filed", "completed": "Completed", "waived": "Waived", "not_applicable": "Not applicable"}
    out = {}
    for key, rid in ids.items():
        status = rows.get(rid)
        if status is None:
            out[key] = "Removed"
        elif status in words:
            out[key] = words[status]
        else:
            out[key] = "Now overdue"
    return out


async def cosec_task_due(run: FinderRun) -> list[Due]:
    from app.models.secretarial import SecretarialTask  # noqa: PLC0415
    from app.models.secretarial.practice import TASK_CLOSED_STATUSES  # noqa: PLC0415

    rows = (await run.db.execute(select(SecretarialTask).where(
        SecretarialTask.company_id == run.company_id, SecretarialTask.status.notin_(tuple(TASK_CLOSED_STATUSES)),
        SecretarialTask.assigned_to_user_id.is_not(None), SecretarialTask.due_on.is_not(None),
        SecretarialTask.due_on <= run.today + timedelta(days=3)))).scalars().all()
    out = []
    for task in rows:
        assert task.due_on is not None and task.assigned_to_user_id is not None
        late = task.due_on < run.today
        title = (f"Task '{task.title}' was due {when_words(task.due_on, run.today)}" if late
                 else f"Task '{task.title}' is due {when_words(task.due_on, run.today)}")
        out.append(Due(
            "cosec.task_due", _key("Secretarial Task", task.id), title=title[:200],
            body=f"{task.entity_name}. Due on {task.due_on:%d %b %Y}." if task.entity_name else f"Due on {task.due_on:%d %b %Y}.",
            due_on=task.due_on, reference_doctype="Secretarial Task", reference_id=task.id,
            link={"screen": "secretarial_task", "id": str(task.id), "web_path": f"/secretarial/tasks?task={task.id}"},
            only_users={task.assigned_to_user_id}, mine={task.assigned_to_user_id},
            line=f"{task.title} · {task.due_on:%d %b}",
        ))
    return out


async def closed_tasks(run: FinderRun, keys: set[str]) -> dict[str, str]:
    from app.models.secretarial import SecretarialTask  # noqa: PLC0415

    ids = {k: _id_of(k) for k in keys if not k.startswith("group:")}
    rows = dict((await run.db.execute(select(SecretarialTask.id, SecretarialTask.status).where(
        SecretarialTask.id.in_([i for i in ids.values() if i])))).all()) if ids else {}
    return {k: {"done": "Done", "cancelled": "Cancelled"}.get(rows.get(rid) or "", "No longer due")
            for k, rid in ids.items()}


def approval_due(approval, requester_name: str, *, stage: str) -> Due:
    summary = approval.summary or approval.action.replace("_", " ")
    return Due(
        "cosec.approval_waiting", _key("Secretarial Approval", approval.id),
        title=f"{requester_name} asks you to approve: {summary}"[:200],
        body=approval.requested_reason or "Open the approvals list to approve or reject it.",
        stage=stage, reference_doctype="Secretarial Approval", reference_id=approval.id,
        link={"screen": "secretarial_approval", "id": str(approval.id),
              "web_path": f"/secretarial/approvals?approval={approval.id}"},
        exclude_users={approval.requested_by} if approval.requested_by else set(), priority="high",
        line=summary,
    )


async def cosec_approval_waiting(run: FinderRun) -> list[Due]:
    """Pending approvals. The first alert goes when it is asked for (``alerts``); this adds one
    more after 2 days, and keeps the open ones open."""
    from app.models.core import User  # noqa: PLC0415
    from app.models.secretarial import SecretarialApproval  # noqa: PLC0415

    rows = (await run.db.execute(select(SecretarialApproval).where(
        SecretarialApproval.company_id == run.company_id, SecretarialApproval.status == "pending"))).scalars().all()
    names = dict((await run.db.execute(select(User.id, User.first_name).where(
        User.id.in_({r.requested_by for r in rows if r.requested_by})))).all()) if rows else {}
    out = []
    for approval in rows:
        age = (run.today - approval.creation.date()).days
        stage = "after_2" if age >= 2 else "new"
        out.append(approval_due(approval, names.get(approval.requested_by, "Someone"), stage=stage))
    return out


async def closed_approvals(run: FinderRun, keys: set[str]) -> dict[str, str]:
    from app.models.secretarial import SecretarialApproval  # noqa: PLC0415

    ids = {k: _id_of(k) for k in keys if not k.startswith("group:")}
    rows = dict((await run.db.execute(select(SecretarialApproval.id, SecretarialApproval.status).where(
        SecretarialApproval.id.in_([i for i in ids.values() if i])))).all()) if ids else {}
    return {k: (rows.get(rid) or "closed").capitalize() for k, rid in ids.items()}


# --- drafts ------------------------------------------------------------------------------------


async def work_drafts_waiting(run: FinderRun) -> list[Due]:
    """One a day per person, when drafts they can submit have waited at least a day."""
    from app.core.database import set_document_scope  # noqa: PLC0415
    from app.core.document_scopes import own_only_setting  # noqa: PLC0415
    from app.core.security import CurrentUser  # noqa: PLC0415
    from app.services import pending_approvals  # noqa: PLC0415

    out = []
    for member in run.ctx.members:
        user = CurrentUser({"sub": str(member.user_id), "email": member.email, "company_id": str(run.company_id),
                            "roles": sorted(member.roles)})
        if member.own_areas:
            await set_document_scope(run.db, member.user_id, own_only_setting(member.own_areas))
        try:
            parts = await pending_approvals._selects(run.db, user, None)  # noqa: SLF001
            if not parts:
                continue
            union = union_all(*parts).subquery()
            count, oldest = (await run.db.execute(select(func.count(), func.min(union.c.creation)))).one()
        finally:
            if member.own_areas:
                await set_document_scope(run.db, member.user_id, "")
        if not count or oldest is None:
            continue
        age = (datetime.now(UTC) - oldest).days
        if age < 1:
            continue
        out.append(Due(
            "work.drafts_waiting", f"drafts:{member.user_id}", title=f"{count} draft{'s' if count != 1 else ''} waiting for you to submit",
            body=f"The oldest has waited {age} day{'s' if age != 1 else ''}.", stage=f"day:{run.today.isoformat()}",
            link={"screen": "drafts_waiting", "id": "drafts", "web_path": "/my-drafts"},
            only_users={member.user_id}, mine={member.user_id}, data={"count": int(count)},
        ))
    return out


async def closed_drafts(run: FinderRun, keys: set[str]) -> dict[str, str]:  # noqa: ARG001
    return {k: "No drafts waiting" for k in keys}


# --- access and practice -----------------------------------------------------------------------


async def access_ending_soon(run: FinderRun) -> list[Due]:
    from app.models.secretarial import Engagement  # noqa: PLC0415

    rows = (await run.db.execute(select(Engagement).where(
        Engagement.status == "active", Engagement.ends_on.is_not(None),
        Engagement.ends_on >= run.today, Engagement.ends_on <= run.today + timedelta(days=30),
        (Engagement.client_company_id == run.company_id) | (Engagement.firm_company_id == run.company_id),
    ))).scalars().all()
    out = []
    for grant in rows:
        assert grant.ends_on is not None
        business_side = grant.client_company_id == run.company_id
        if business_side:
            title = f"{grant.firm_name or 'Your practice'}'s access to your records ends on {grant.ends_on:%d %b %Y}"
            link = {"screen": "advisors", "id": str(grant.id), "web_path": "/advisors"}
        else:
            title = f"Your access to {grant.client_name or grant.entity_name}'s records ends on {grant.ends_on:%d %b %Y}"
            link = {"screen": "practice_client", "id": str(grant.id), "web_path": "/practice"}
        out.append(Due(
            "access.ending_soon", _key("Engagement", grant.id), title=title[:200],
            body="Extend it before then, or it stops the day after." if business_side
            else "Ask the business to extend it if the work continues.",
            due_on=grant.ends_on, link=link, line=title,
        ))
    return out


async def access_consent_waiting(run: FinderRun) -> list[Due]:
    """A business's own request to appoint a practice, waiting for an owner's consent. (A
    practice's request emailed to an owner is found across companies by ``global_consent_dues``.)"""
    from app.models.secretarial import EngagementInvitation  # noqa: PLC0415
    from app.models.secretarial.engagement import BUSINESS_FLOWS  # noqa: PLC0415

    now = datetime.now(UTC)
    rows = (await run.db.execute(select(EngagementInvitation).where(
        EngagementInvitation.issued_by_company_id == run.company_id,
        EngagementInvitation.flow.in_(BUSINESS_FLOWS), EngagementInvitation.stage == "awaiting_consent",
        EngagementInvitation.status == "pending", EngagementInvitation.expires_at > now))).scalars().all()
    return [consent_due(inv, firm=inv.addressed_to_name or "A practice", today=run.today, mine=set()) for inv in rows]


def consent_due(inv, *, firm: str, today: date, mine: set[uuid.UUID], only: set[uuid.UUID] | None = None) -> Due:
    age = (today - inv.creation.date()).days
    return Due(
        "access.consent_waiting", _key("Engagement Invitation", inv.id),
        title=f"{firm} asks to see your company's records"[:200],
        body=(f"Requested by {inv.requested_by_name}. " if getattr(inv, "requested_by_name", None) else "")
        + f"Approve or decline before {inv.expires_at:%d %b %Y}.",
        stage="after_3" if age >= 3 else "new", reference_doctype="Engagement Invitation", reference_id=inv.id,
        link={"screen": "advisor_request", "id": str(inv.id), "web_path": f"/consent/request/{inv.id}"},
        priority="high", only_users=only, mine=mine, line=f"{firm} · access request",
    )


async def _owner_targets(db: AsyncSession, users: list) -> dict[uuid.UUID, uuid.UUID]:
    """For each user who owns a company: the one company their consent notifications go to
    (their default company if they own it, else the oldest one they own)."""
    from app.core.permissions import SUPERUSER_ROLE  # noqa: PLC0415
    from app.models.core import UserRole  # noqa: PLC0415

    if not users:
        return {}
    owned: dict[uuid.UUID, list[uuid.UUID]] = {}
    for user_id, company_id in (await db.execute(
        select(UserRole.user_id, UserRole.company_id).join(Company, Company.id == UserRole.company_id).where(
            UserRole.user_id.in_([u.id for u in users]), UserRole.role == SUPERUSER_ROLE,
            UserRole.company_id.is_not(None),
        ).order_by(Company.creation)
    )).all():
        owned.setdefault(user_id, []).append(company_id)
    out = {}
    for user in users:
        companies = owned.get(user.id)
        if companies:
            out[user.id] = user.default_company_id if user.default_company_id in companies else companies[0]
    return out


async def consent_target_company(db: AsyncSession, email: str) -> uuid.UUID | None:
    from app.models.core import User  # noqa: PLC0415

    user = await db.scalar(select(User).where(func.lower(User.email) == email.strip().lower()))
    if user is None:
        return None
    return (await _owner_targets(db, [user])).get(user.id)


async def global_consent_dues(db: AsyncSession, today: date) -> dict[uuid.UUID, list[Due]]:
    """A practice's emailed request names an address, not a company. When that address belongs
    to someone who owns a company here, the request waits in that person's notifications too,
    in one company they own. ``db`` is unscoped: the request lives in the practice's tenant and
    its policy lets an unscoped session read it."""
    from app.models.core import User  # noqa: PLC0415
    from app.models.secretarial import EngagementInvitation  # noqa: PLC0415

    now = datetime.now(UTC)
    rows = (await db.execute(select(EngagementInvitation).where(
        EngagementInvitation.flow == "practice_request", EngagementInvitation.status == "pending",
        EngagementInvitation.expires_at > now, EngagementInvitation.recipient_email.is_not(None),
    ))).scalars().all()
    if not rows:
        return {}
    emails = {(r.recipient_email or "").lower() for r in rows}
    users = (await db.execute(
        select(User).where(func.lower(User.email).in_(emails), User.is_active.is_(True)))).scalars().all()
    by_email = {u.email.lower(): u for u in users}
    targets = await _owner_targets(db, list(users))
    out: dict[uuid.UUID, list[Due]] = {}
    for inv in rows:
        user = by_email.get((inv.recipient_email or "").lower())
        target = targets.get(user.id) if user else None
        if user is None or target is None or inv.issued_by_company_id == target:
            continue
        due = consent_due(inv, firm=inv.issued_by_name or "A practice", today=today, mine={user.id}, only={user.id})
        out.setdefault(target, []).append(due)
    return out


async def practice_client_request_received(run: FinderRun) -> list[Due]:
    from app.models.secretarial import EngagementInvitation  # noqa: PLC0415
    from app.models.secretarial.engagement import BUSINESS_FLOWS  # noqa: PLC0415

    now = datetime.now(UTC)
    rows = (await run.db.execute(select(EngagementInvitation).where(
        EngagementInvitation.addressed_to_company_id == run.company_id,
        EngagementInvitation.flow.in_(BUSINESS_FLOWS), EngagementInvitation.stage == "awaiting_firm",
        EngagementInvitation.status == "pending", EngagementInvitation.expires_at > now))).scalars().all()
    out = []
    for inv in rows:
        age = (run.today - inv.creation.date()).days
        business = inv.issued_by_name or "A business"
        out.append(Due(
            "practice.client_request_received", _key("Engagement Invitation", inv.id),
            title=f"{business} would like you as their advisor"[:200],
            body=f"Accept or decline before {inv.expires_at:%d %b %Y}.", stage="after_3" if age >= 3 else "new",
            reference_doctype="Engagement Invitation", reference_id=inv.id,
            link={"screen": "practice_client", "id": str(inv.id), "web_path": "/practice"},
            priority="high", line=f"{business} · wants you as advisor",
        ))
    return out


async def closed_invitations(run: FinderRun, keys: set[str]) -> dict[str, str]:  # noqa: ARG001
    return {k: "Answered, withdrawn or expired" for k in keys}


# --- the register --------------------------------------------------------------------------------


@dataclass(frozen=True)
class FinderSpec:
    find: Finder
    closed: Closer | None = None
    default_reason: str = "No longer due"


FINDERS: dict[str, FinderSpec] = {
    "receivable.invoice_overdue": FinderSpec(receivable_invoice_overdue, closed_sales),
    "payable.bill_due_soon": FinderSpec(payable_bill_due_soon, closed_purchases),
    "payable.bill_overdue": FinderSpec(payable_bill_overdue, closed_purchases),
    "gst.return_due": FinderSpec(gst_return_due, closed_filings, "Due date passed"),
    "gst.return_late": FinderSpec(gst_return_late, closed_filings),
    "tds.deposit_due": FinderSpec(tds_deposit_due, None, "Deposited, or the due date passed"),
    "tds.return_due": FinderSpec(tds_return_due, closed_filings),
    "incometax.advance_tax_due": FinderSpec(incometax_advance_tax_due, closed_advance_tax),
    "cosec.filing_due": FinderSpec(cosec_filing_due, closed_compliance),
    "cosec.filing_overdue": FinderSpec(cosec_filing_overdue, closed_compliance),
    "cosec.task_due": FinderSpec(cosec_task_due, closed_tasks),
    "cosec.approval_waiting": FinderSpec(cosec_approval_waiting, closed_approvals),
    "work.drafts_waiting": FinderSpec(work_drafts_waiting, closed_drafts),
    "access.ending_soon": FinderSpec(access_ending_soon, None, "Extended or ended"),
    "access.consent_waiting": FinderSpec(access_consent_waiting, closed_invitations),
    "practice.client_request_received": FinderSpec(practice_client_request_received, closed_invitations),
}
