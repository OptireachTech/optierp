"""Time and fees for a practice (workbench plan 3.3).

Time is logged on a task by the person who did the work, a day at a time. A fee is what the firm charges a
client for an assignment: raised from a finished task (its standard fee comes from the firm's rate card for
that kind of task) or typed on its own. Fees for one customer are invoiced together as a **draft** Sales
Invoice in the firm's own books, which the firm checks and submits in Selling. A fee whose invoice is later
cancelled is free to be invoiced again, and says which invoice it was on.

Time is not billed by the hour: it is the effort behind a fee, shown against it as an hourly realisation.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError, PermissionDeniedError, ValidationError
from app.core.security import CurrentUser
from app.models.accounts.invoicing import SalesInvoice
from app.models.core import User
from app.models.secretarial import SecretarialEntity, SecretarialFee, SecretarialFeeRate, SecretarialTask, SecretarialTimeEntry
from app.models.secretarial.billing import MAX_MINUTES_A_DAY
from app.models.selling import Customer
from app.models.stock import Item
from app.services.audit import log_audit
from app.services.secretarial.common import enforce_entity_access, get_entity, scope_entities

_FEE_DOCTYPE = "Secretarial Fee"
# A fee marked invoiced whose invoice has gone (a deleted draft sets the link to null) is released, but not
# in the moment between the invoice being made and the fee being linked to it.
_LINK_GRACE = timedelta(minutes=10)


def _hours(minutes: int) -> str:
    h, m = divmod(minutes, 60)
    return f"{h}h {m:02d}m"


# --- Time -----------------------------------------------------------------------------------------


async def _task(db: AsyncSession, task_id: uuid.UUID, company_id: uuid.UUID) -> SecretarialTask:
    task = await db.get(SecretarialTask, task_id)
    if task is None or task.company_id != company_id:
        raise NotFoundError("Task not found")
    if task.entity_id is not None:
        await enforce_entity_access(db, task.entity_id, company_id, "Task")
    return task


async def log_time(db: AsyncSession, user: CurrentUser, task_id: uuid.UUID, *, worked_on: date, minutes: int,
                   note: str | None = None, billable: bool = True) -> SecretarialTimeEntry:
    """The current user's time on a task for one day. Not in the future, and not more than a day's worth
    for one person on one day across all their tasks."""
    assert user.company_id is not None
    task = await _task(db, task_id, user.company_id)
    if task.status == "cancelled":
        raise ValidationError("The task is cancelled", field="task_id")
    if worked_on > date.today():
        raise ValidationError("Time is logged for a day that has happened", field="worked_on")
    if minutes <= 0:
        raise ValidationError("Log at least one minute", field="minutes")
    logged = await db.scalar(
        select(func.coalesce(func.sum(SecretarialTimeEntry.minutes), 0)).where(
            SecretarialTimeEntry.company_id == user.company_id,
            SecretarialTimeEntry.user_id == user.id,
            SecretarialTimeEntry.worked_on == worked_on,
        )
    ) or 0
    if logged + minutes > MAX_MINUTES_A_DAY:
        raise ValidationError(
            f"That makes {_hours(logged + minutes)} on {worked_on:%d %b %Y}, more than the day has; "
            f"{_hours(logged)} is already logged", field="minutes",
        )
    row = SecretarialTimeEntry(
        company_id=user.company_id, task_id=task.id, user_id=user.id, worked_on=worked_on, minutes=minutes,
        note=note, billable=billable, owner=user.id, modified_by=user.id,
    )
    db.add(row)
    await db.flush()
    return row


async def delete_time(db: AsyncSession, user: CurrentUser, entry_id: uuid.UUID) -> None:
    assert user.company_id is not None
    row = await db.get(SecretarialTimeEntry, entry_id)
    if row is None or row.company_id != user.company_id:
        raise NotFoundError("Time entry not found")
    await _task(db, row.task_id, user.company_id)
    if row.user_id != user.id:
        raise PermissionDeniedError("Only the person who logged the time can remove it")
    await db.delete(row)
    await db.flush()


async def _names(db: AsyncSession, user_ids: set[uuid.UUID | None]) -> dict[uuid.UUID, str]:
    ids = {u for u in user_ids if u}
    if not ids:
        return {}
    rows = (await db.execute(select(User.id, User.first_name, User.last_name, User.email).where(User.id.in_(ids)))).all()
    return {r.id: " ".join(p for p in (r.first_name, r.last_name) if p) or r.email for r in rows}


async def task_time(db: AsyncSession, company_id: uuid.UUID, task_id: uuid.UUID) -> dict[str, Any]:
    task = await _task(db, task_id, company_id)
    rows = (
        await db.execute(
            select(SecretarialTimeEntry)
            .where(SecretarialTimeEntry.task_id == task.id)
            .order_by(SecretarialTimeEntry.worked_on.desc(), SecretarialTimeEntry.creation.desc())
        )
    ).scalars().all()
    names = await _names(db, {r.user_id for r in rows})
    total = sum(r.minutes for r in rows)
    return {
        "task_id": task.id,
        "total_minutes": total,
        "billable_minutes": sum(r.minutes for r in rows if r.billable),
        "entries": [
            {"id": r.id, "user_id": r.user_id, "user_name": names.get(r.user_id) if r.user_id else None,
             "worked_on": r.worked_on, "minutes": r.minutes, "note": r.note, "billable": r.billable}
            for r in rows
        ],
    }


async def minutes_by_task(db: AsyncSession, task_ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
    if not task_ids:
        return {}
    rows = (
        await db.execute(
            select(SecretarialTimeEntry.task_id, func.sum(SecretarialTimeEntry.minutes))
            .where(SecretarialTimeEntry.task_id.in_(task_ids))
            .group_by(SecretarialTimeEntry.task_id)
        )
    ).all()
    return {task_id: int(total) for task_id, total in rows}


async def time_summary(db: AsyncSession, company_id: uuid.UUID, *, start: date, end: date,
                       user_id: uuid.UUID | None = None) -> dict[str, Any]:
    """Minutes logged between two days, by person and by client. A task with no client is counted under
    "No client"; a client the user may not see is left out."""
    if end < start:
        raise ValidationError("The period ends before it starts", field="end")
    stmt = (
        select(SecretarialTimeEntry.user_id, SecretarialTask.entity_id, SecretarialEntity.entity_name,
               func.sum(SecretarialTimeEntry.minutes).label("minutes"),
               func.sum(SecretarialTimeEntry.minutes).filter(SecretarialTimeEntry.billable.is_(True)).label("billable"))
        .join(SecretarialTask, SecretarialTask.id == SecretarialTimeEntry.task_id)
        .outerjoin(SecretarialEntity, SecretarialEntity.id == SecretarialTask.entity_id)
        .where(
            SecretarialTimeEntry.company_id == company_id,
            SecretarialTimeEntry.worked_on >= start,
            SecretarialTimeEntry.worked_on <= end,
        )
        .group_by(SecretarialTimeEntry.user_id, SecretarialTask.entity_id, SecretarialEntity.entity_name)
    )
    if user_id:
        stmt = stmt.where(SecretarialTimeEntry.user_id == user_id)
    scoped = await scope_entities(db, select(SecretarialEntity.id), SecretarialEntity.id, company_id)
    stmt = stmt.where(or_(SecretarialTask.entity_id.is_(None), SecretarialTask.entity_id.in_(scoped)))
    rows = (await db.execute(stmt)).all()
    names = await _names(db, {r.user_id for r in rows})
    people: dict[Any, dict[str, Any]] = {}
    clients: dict[Any, dict[str, Any]] = {}
    for r in rows:
        person = people.setdefault(r.user_id, {"user_id": r.user_id, "user_name": names.get(r.user_id) if r.user_id else None,
                                               "minutes": 0, "billable_minutes": 0})
        person["minutes"] += int(r.minutes)
        person["billable_minutes"] += int(r.billable or 0)
        client = clients.setdefault(r.entity_id, {"entity_id": r.entity_id, "entity_name": r.entity_name or "No client",
                                                  "minutes": 0})
        client["minutes"] += int(r.minutes)
    return {
        "start": start, "end": end,
        "total_minutes": sum(p["minutes"] for p in people.values()),
        "people": sorted(people.values(), key=lambda p: -p["minutes"]),
        "clients": sorted(clients.values(), key=lambda c: -c["minutes"]),
    }


# --- The rate card --------------------------------------------------------------------------------


async def _item(db: AsyncSession, item_id: uuid.UUID | None, company_id: uuid.UUID) -> Item | None:
    if item_id is None:
        return None
    item = await db.get(Item, item_id)
    if item is None or item.company_id != company_id:
        raise NotFoundError("Item not found")
    return item


async def list_rates(db: AsyncSession, company_id: uuid.UUID) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            select(SecretarialFeeRate, Item.item_name)
            .outerjoin(Item, Item.id == SecretarialFeeRate.item_id)
            .where(SecretarialFeeRate.company_id == company_id)
            .order_by(SecretarialFeeRate.task_type)
        )
    ).all()
    return [{"id": r.id, "task_type": r.task_type, "description": r.description, "amount": r.amount,
             "item_id": r.item_id, "item_name": name} for r, name in rows]


async def set_rate(db: AsyncSession, user: CurrentUser, *, task_type: str, description: str, amount: Decimal,
                   item_id: uuid.UUID | None) -> SecretarialFeeRate:
    assert user.company_id is not None
    if amount <= 0:
        raise ValidationError("A fee is more than nothing", field="amount")
    await _item(db, item_id, user.company_id)
    row = await db.scalar(
        select(SecretarialFeeRate).where(
            SecretarialFeeRate.company_id == user.company_id, SecretarialFeeRate.task_type == task_type
        )
    )
    if row is None:
        row = SecretarialFeeRate(company_id=user.company_id, task_type=task_type, owner=user.id)
        db.add(row)
    row.description, row.amount, row.item_id, row.modified_by = description, amount, item_id, user.id
    await db.flush()
    return row


async def delete_rate(db: AsyncSession, user: CurrentUser, rate_id: uuid.UUID) -> None:
    assert user.company_id is not None
    row = await db.get(SecretarialFeeRate, rate_id)
    if row is None or row.company_id != user.company_id:
        raise NotFoundError("Fee rate not found")
    await db.delete(row)
    await db.flush()


# --- Fees -----------------------------------------------------------------------------------------


async def suggest_customer(db: AsyncSession, company_id: uuid.UUID, entity_id: uuid.UUID) -> dict[str, Any]:
    """The customer to bill this client as: the one on its last fee, else a customer with its exact name."""
    entity = await get_entity(db, entity_id, company_id)
    last = await db.execute(
        select(Customer.id, Customer.customer_name)
        .join(SecretarialFee, SecretarialFee.customer_id == Customer.id)
        .where(SecretarialFee.entity_id == entity.id, SecretarialFee.company_id == company_id)
        .order_by(SecretarialFee.creation.desc())
        .limit(1)
    )
    row = last.first()
    if row:
        return {"customer_id": row.id, "customer_name": row.customer_name, "basis": "billed on this client's last fee"}
    same = (
        await db.execute(
            select(Customer.id, Customer.customer_name).where(
                Customer.company_id == company_id,
                func.lower(Customer.customer_name) == entity.entity_name.lower(),
                Customer.disabled.is_(False),
            ).limit(2)
        )
    ).all()
    if len(same) == 1:
        return {"customer_id": same[0].id, "customer_name": same[0].customer_name, "basis": "a customer with the client's name"}
    return {"customer_id": None, "customer_name": None,
            "basis": "no customer found for this client: pick one, or add the client as a customer in Selling"}


async def _customer(db: AsyncSession, customer_id: uuid.UUID | None, company_id: uuid.UUID) -> Customer | None:
    if customer_id is None:
        return None
    customer = await db.get(Customer, customer_id)
    if customer is None or customer.company_id != company_id:
        raise NotFoundError("Customer not found")
    if customer.disabled:
        raise ValidationError(f"{customer.customer_name} is disabled in Selling", field="customer_id")
    return customer


async def _fee(db: AsyncSession, fee_id: uuid.UUID, company_id: uuid.UUID) -> SecretarialFee:
    fee = await db.get(SecretarialFee, fee_id)
    if fee is None or fee.company_id != company_id:
        raise NotFoundError("Fee not found")
    await enforce_entity_access(db, fee.entity_id, company_id, "Fee")
    return fee


async def create_fee(db: AsyncSession, user: CurrentUser, *, entity_id: uuid.UUID, task_id: uuid.UUID | None = None,
                     description: str | None = None, amount: Decimal | None = None, item_id: uuid.UUID | None = None,
                     sac_code: str | None = None, customer_id: uuid.UUID | None = None, fy: str | None = None,
                     notes: str | None = None) -> SecretarialFee:
    """A fee for one client. From a task, it takes the task's title and the rate card's fee and item for that
    kind of task unless they are given. The customer defaults to the suggestion."""
    assert user.company_id is not None
    entity = await get_entity(db, entity_id, user.company_id)
    rate = None
    if task_id is not None:
        task = await _task(db, task_id, user.company_id)
        if task.entity_id not in (None, entity.id):
            raise ValidationError("The task is for another client", field="task_id")
        if task.status == "cancelled":
            raise ValidationError("The task is cancelled", field="task_id")
        live = await db.scalar(
            select(SecretarialFee.id).where(SecretarialFee.task_id == task.id, SecretarialFee.status != "cancelled")
        )
        if live:
            raise ValidationError("This task already has a fee", field="task_id")
        description = description or task.title
        if task.task_type:
            rate = await db.scalar(
                select(SecretarialFeeRate).where(
                    SecretarialFeeRate.company_id == user.company_id, SecretarialFeeRate.task_type == task.task_type
                )
            )
    amount = amount if amount is not None else (rate.amount if rate else None)
    if amount is None:
        raise ValidationError("There is no standard fee for this kind of work: enter the amount", field="amount")
    if amount <= 0:
        raise ValidationError("A fee is more than nothing", field="amount")
    if not (description or "").strip():
        raise ValidationError("Say what the fee is for", field="description")
    item_id = item_id or (rate.item_id if rate else None)
    await _item(db, item_id, user.company_id)
    if customer_id is None:
        customer_id = (await suggest_customer(db, user.company_id, entity.id))["customer_id"]
    await _customer(db, customer_id, user.company_id)
    fee = SecretarialFee(
        company_id=user.company_id, entity_id=entity.id, task_id=task_id, fy=fy, description=description.strip(),
        amount=amount, item_id=item_id, sac_code=sac_code, customer_id=customer_id, status="unbilled", notes=notes,
        owner=user.id, modified_by=user.id,
    )
    db.add(fee)
    await db.flush()
    await log_audit(db, doctype=_FEE_DOCTYPE, document_id=fee.id, action="INSERT", user_id=user.id,
                    company_id=user.company_id, data_after={"entity_id": str(entity.id), "amount": str(amount)})
    return fee


_EDITABLE = ("description", "amount", "item_id", "sac_code", "customer_id", "fy", "notes")


async def update_fee(db: AsyncSession, user: CurrentUser, fee_id: uuid.UUID, values: dict[str, Any]) -> SecretarialFee:
    assert user.company_id is not None
    fee = await _fee(db, fee_id, user.company_id)
    await _release_cancelled(db, user.company_id)
    if fee.status != "unbilled":
        raise ValidationError(f"The fee is {fee.status}: only an unbilled fee can be changed", field="status")
    if "amount" in values and (values["amount"] is None or values["amount"] <= 0):
        raise ValidationError("A fee is more than nothing", field="amount")
    if "description" in values and not (values["description"] or "").strip():
        raise ValidationError("Say what the fee is for", field="description")
    if "item_id" in values:
        await _item(db, values["item_id"], user.company_id)
    if "customer_id" in values:
        await _customer(db, values["customer_id"], user.company_id)
    for key in _EDITABLE:
        if key in values:
            setattr(fee, key, values[key])
    fee.modified_by = user.id
    await db.flush()
    return fee


async def cancel_fee(db: AsyncSession, user: CurrentUser, fee_id: uuid.UUID) -> SecretarialFee:
    assert user.company_id is not None
    fee = await _fee(db, fee_id, user.company_id)
    await _release_cancelled(db, user.company_id)
    if fee.status == "invoiced":
        raise ValidationError("The fee is on an invoice: cancel the invoice in Selling first", field="status")
    fee.status = "cancelled"
    fee.modified_by = user.id
    await db.flush()
    return fee


async def _release_cancelled(db: AsyncSession, company_id: uuid.UUID) -> int:
    """Fees whose invoice was cancelled, or deleted while a draft, go back to unbilled, keeping a line
    saying which invoice they were on."""
    rows = (
        await db.execute(
            select(SecretarialFee, SalesInvoice.name, SalesInvoice.docstatus)
            .outerjoin(SalesInvoice, SalesInvoice.id == SecretarialFee.sales_invoice_id)
            .where(SecretarialFee.company_id == company_id, SecretarialFee.status == "invoiced")
        )
    ).all()
    released = 0
    now = datetime.now(UTC)
    for fee, name, docstatus in rows:
        if fee.sales_invoice_id is not None and docstatus != 2:
            continue
        if fee.sales_invoice_id is None and fee.invoiced_at and now - fee.invoiced_at < _LINK_GRACE:
            continue
        line = (f"Was on {name}, cancelled" if name else "Its draft invoice was deleted") + f" (noted {now:%d %b %Y})."
        fee.invoice_history = f"{fee.invoice_history}\n{line}" if fee.invoice_history else line
        fee.status, fee.sales_invoice_id, fee.invoiced_at = "unbilled", None, None
        released += 1
    if released:
        await db.flush()
    return released


async def list_fees(db: AsyncSession, company_id: uuid.UUID, *, entity_id: uuid.UUID | None = None,
                    status: str | None = None) -> list[dict[str, Any]]:
    await _release_cancelled(db, company_id)
    stmt = (
        select(SecretarialFee, SecretarialEntity.entity_name, SecretarialTask.title, Customer.customer_name,
               SalesInvoice.name, SalesInvoice.status, Item.item_name)
        .join(SecretarialEntity, SecretarialEntity.id == SecretarialFee.entity_id)
        .outerjoin(SecretarialTask, SecretarialTask.id == SecretarialFee.task_id)
        .outerjoin(Customer, Customer.id == SecretarialFee.customer_id)
        .outerjoin(SalesInvoice, SalesInvoice.id == SecretarialFee.sales_invoice_id)
        .outerjoin(Item, Item.id == SecretarialFee.item_id)
        .where(SecretarialFee.company_id == company_id)
    )
    stmt = await scope_entities(db, stmt, SecretarialFee.entity_id, company_id)
    if entity_id:
        stmt = stmt.where(SecretarialFee.entity_id == entity_id)
    if status:
        stmt = stmt.where(SecretarialFee.status == status)
    rows = (await db.execute(stmt.order_by(SecretarialFee.creation.desc()))).all()
    minutes = await minutes_by_task(db, [r[0].task_id for r in rows if r[0].task_id])
    out = []
    for fee, entity_name, task_title, customer_name, invoice_name, invoice_status, item_name in rows:
        spent = minutes.get(fee.task_id, 0) if fee.task_id else 0
        out.append({
            "id": fee.id, "entity_id": fee.entity_id, "entity_name": entity_name, "task_id": fee.task_id,
            "task_title": task_title, "fy": fee.fy, "description": fee.description, "amount": fee.amount,
            "item_id": fee.item_id, "item_name": item_name, "sac_code": fee.sac_code, "customer_id": fee.customer_id,
            "customer_name": customer_name, "status": fee.status, "sales_invoice_id": fee.sales_invoice_id,
            "invoice_name": invoice_name, "invoice_status": invoice_status, "invoiced_at": fee.invoiced_at,
            "invoice_history": fee.invoice_history, "notes": fee.notes, "minutes": spent,
            "per_hour": (fee.amount * 60 / spent).quantize(Decimal("0.01")) if spent else None,
        })
    return out


async def unbilled_work(db: AsyncSession, company_id: uuid.UUID, *, entity_id: uuid.UUID | None = None) -> list[dict[str, Any]]:
    """Finished tasks for a client with no fee yet (a cancelled fee does not count), with the time on them
    and the rate card's fee for their kind."""
    live = select(SecretarialFee.task_id).where(SecretarialFee.task_id.is_not(None), SecretarialFee.status != "cancelled")
    stmt = (
        select(SecretarialTask, SecretarialEntity.entity_name)
        .join(SecretarialEntity, SecretarialEntity.id == SecretarialTask.entity_id)
        .where(SecretarialTask.company_id == company_id, SecretarialTask.status == "done", SecretarialTask.id.not_in(live))
    )
    stmt = await scope_entities(db, stmt, SecretarialTask.entity_id, company_id)
    if entity_id:
        stmt = stmt.where(SecretarialTask.entity_id == entity_id)
    rows = (await db.execute(stmt.order_by(SecretarialTask.completed_on.desc().nulls_last()))).all()
    rates = {r.task_type: r for r in (await db.execute(
        select(SecretarialFeeRate).where(SecretarialFeeRate.company_id == company_id))).scalars()}
    minutes = await minutes_by_task(db, [t.id for t, _ in rows])
    return [
        {"task_id": t.id, "title": t.title, "task_type": t.task_type, "entity_id": t.entity_id, "entity_name": name,
         "completed_on": t.completed_on, "minutes": minutes.get(t.id, 0),
         "standard_fee": rates[t.task_type].amount if t.task_type in rates else None}
        for t, name in rows
    ]


async def invoice_fees(db: AsyncSession, user: CurrentUser, *, fee_ids: list[uuid.UUID], posting_date: date,
                       due_date: date | None = None, tax_template_id: uuid.UUID | None = None) -> dict[str, Any]:
    """One draft Sales Invoice for unbilled fees of one customer, a line per fee. The draft is checked and
    submitted in Selling; GST comes from the item's SAC and rate, or the tax template given."""
    from app.schemas.accounts.common import InvoiceItemIn
    from app.schemas.accounts.invoicing import SalesInvoiceCreate
    from app.services.sales_invoice import create_sales_invoice

    assert user.company_id is not None
    if not fee_ids:
        raise ValidationError("Pick the fees to invoice", field="fee_ids")
    await _release_cancelled(db, user.company_id)
    fees = [await _fee(db, fid, user.company_id) for fid in dict.fromkeys(fee_ids)]
    not_ready = [f.description for f in fees if f.status != "unbilled"]
    if not_ready:
        raise ValidationError("Already invoiced or cancelled: " + "; ".join(not_ready), field="fee_ids")
    customers = {f.customer_id for f in fees}
    if None in customers:
        raise ValidationError("Each fee needs the customer to bill", field="customer_id")
    if len(customers) > 1:
        raise ValidationError("One invoice is for one customer: these fees are for more than one", field="fee_ids")
    customer = await _customer(db, customers.pop(), user.company_id)
    assert customer is not None

    # Claim the fees first: a second invoice for the same fees, raised at the same moment, waits on these
    # rows and then finds them no longer unbilled.
    claimed = (
        await db.execute(
            update(SecretarialFee)
            .where(SecretarialFee.id.in_([f.id for f in fees]), SecretarialFee.status == "unbilled")
            .values(status="invoiced", invoiced_at=datetime.now(UTC), modified_by=user.id)
            .returning(SecretarialFee.id)
        )
    ).scalars().all()
    if len(claimed) != len(fees):
        await db.rollback()
        raise ValidationError("Some of these fees were invoiced a moment ago; reload", field="fee_ids")

    items = {i.id: i for i in (await db.execute(select(Item).where(Item.id.in_([f.item_id for f in fees if f.item_id])))).scalars()}
    entity_names = dict((await db.execute(
        select(SecretarialEntity.id, SecretarialEntity.entity_name).where(SecretarialEntity.id.in_({f.entity_id for f in fees}))
    )).all())
    lines = []
    for f in fees:
        item = items.get(f.item_id) if f.item_id else None
        detail = f.description + (f" (FY {f.fy})" if f.fy else "")
        lines.append(InvoiceItemIn(
            item_id=item.id if item else None, item_code=item.item_code if item else None,
            item_name=(item.item_name if item else f.description)[:140], description=detail,
            qty=Decimal("1"), rate=f.amount, hsn_sac_code=f.sac_code,
        ))
    payload = SalesInvoiceCreate(
        customer_id=customer.id, posting_date=posting_date, due_date=due_date, tax_template_id=tax_template_id,
        items=lines, remarks="Professional fees: " + ", ".join(sorted(set(entity_names.values()))),
    )
    invoice = await create_sales_invoice(db, payload, user)  # commits, with the claim
    await db.execute(
        update(SecretarialFee).where(SecretarialFee.id.in_(claimed)).values(sales_invoice_id=invoice.id)
    )
    for f in fees:
        await log_audit(db, doctype=_FEE_DOCTYPE, document_id=f.id, action="UPDATE", user_id=user.id,
                        company_id=user.company_id, data_after={"sales_invoice": invoice.name})
    await db.commit()
    return {"sales_invoice_id": invoice.id, "name": invoice.name, "status": invoice.status,
            "grand_total": invoice.grand_total, "customer_name": customer.customer_name, "fees": len(fees)}
