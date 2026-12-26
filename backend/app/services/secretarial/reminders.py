"""Who hears about a deadline, and what they are sent.

The nightly job used to email one address: the company's own. A client with no address on file
got nothing, and the Company Secretary doing the work was never told at all. This decides the
recipients for each calendar row from what the module already records:

* **client**: the company's reminder address (Company details), one email per filing;
* **assignee**: the person the calendar row is assigned to;
* **task**: whoever holds the open task raised for the row;
* **reviewer**: the person responsible for the client on the practice roster;
* **extra**: addresses the account adds (a partner who wants every reminder, say).

Staff get one digest a day listing everything that needs them, not one email per row, and are
chased again while a row is overdue. The client is told only ahead of the due date: chasing a
client about a filing the practice has missed is the practice's call, not the system's.
Which of these are told is a per-account setting (``ReminderRecipients``).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.core import User
from app.models.secretarial import (
    PracticeClientIndex,
    SecretarialComplianceItem,
    SecretarialEntity,
    SecretarialSettings,
    SecretarialTask,
)
from app.models.secretarial.practice import TASK_CLOSED_STATUSES
from app.schemas.secretarial import ReminderRecipients

ROLE_LABELS = {
    "client": "company's reminder address",
    "assignee": "assigned to the row",
    "task": "holds the task",
    "reviewer": "responsible on the practice roster",
    "extra": "added in Reminders",
}


@dataclass
class Recipient:
    email: str
    name: str | None
    role: str

    def as_dict(self) -> dict:
        return {"email": self.email, "name": self.name, "role": self.role, "why": ROLE_LABELS[self.role]}


@dataclass
class DigestLine:
    item: SecretarialComplianceItem
    entity_name: str
    offset_days: int
    roles: set[str] = field(default_factory=set)


@dataclass
class Digest:
    email: str
    name: str | None
    lines: list[DigestLine] = field(default_factory=list)

    def add(self, item: SecretarialComplianceItem, entity_name: str, offset_days: int, role: str) -> None:
        for line in self.lines:
            if line.item.id == item.id:
                line.roles.add(role)
                return
        self.lines.append(DigestLine(item, entity_name, offset_days, {role}))


async def preferences(db: AsyncSession, company_id: uuid.UUID) -> ReminderRecipients:
    settings = await db.scalar(
        select(SecretarialSettings).where(SecretarialSettings.company_id == company_id)
    )
    return ReminderRecipients.model_validate(settings.reminder_recipients if settings else {})


async def _user(db: AsyncSession, user_id: uuid.UUID | None) -> User | None:
    if user_id is None:
        return None
    user = await db.get(User, user_id)
    return user if user is not None and user.is_active and user.email else None


def _name(user: User) -> str:
    return " ".join(filter(None, [user.first_name, user.last_name])) or user.email


async def recipients_for(
    db: AsyncSession,
    item: SecretarialComplianceItem,
    entity: SecretarialEntity | None,
    prefs: ReminderRecipients,
    *,
    overdue: bool = False,
) -> list[Recipient]:
    """Everyone to tell about ``item``, once each, in a stable order. ``overdue`` leaves out the client."""
    out: list[Recipient] = []
    seen: set[str] = set()

    def add(email: str | None, name: str | None, role: str) -> None:
        if not email:
            return
        key = email.strip().lower()
        if key and key not in seen:
            seen.add(key)
            out.append(Recipient(email.strip(), name, role))

    if prefs.client and not overdue and entity is not None and entity.email:
        add(entity.email, entity.entity_name, "client")
    if prefs.assignee:
        user = await _user(db, item.assigned_to_user_id)
        if user:
            add(user.email, _name(user), "assignee")
    if prefs.task_assignee:
        task_user_ids = (
            await db.execute(
                select(SecretarialTask.assigned_to_user_id).where(
                    SecretarialTask.company_id == item.company_id,
                    SecretarialTask.item_id == item.id,
                    SecretarialTask.status.notin_(tuple(TASK_CLOSED_STATUSES)),
                    SecretarialTask.assigned_to_user_id.is_not(None),
                )
            )
        ).scalars().all()
        for user_id in task_user_ids:
            user = await _user(db, user_id)
            if user:
                add(user.email, _name(user), "task")
    if prefs.reviewer:
        # The roster row lives in the firm's account; for a company managed in this account that is
        # this one. A delegated client's roster row is in the firm's account and is not read here:
        # the firm is told through the assignee and the task instead.
        reviewer_id = await db.scalar(
            select(PracticeClientIndex.assigned_to_user_id).where(
                PracticeClientIndex.company_id == item.company_id,
                PracticeClientIndex.entity_id == item.entity_id,
            )
        )
        user = await _user(db, reviewer_id)
        if user:
            add(user.email, _name(user), "reviewer")
    for email in prefs.extra_emails:
        add(email, None, "extra")
    return out


def digest_subject(digest: Digest, on: date) -> str:
    overdue = sum(1 for line in digest.lines if line.offset_days < 0)
    n = len(digest.lines)
    head = f"{n} filing{'s' if n != 1 else ''} need{'' if n != 1 else 's'} attention"
    if overdue:
        head += f" ({overdue} overdue)"
    return f"Secretarial: {head} - {on:%d %b %Y}"


def digest_body(digest: Digest, on: date) -> str:
    """Plain text: overdue first, then by due date; each line says why this person is told."""
    lines = [f"Hello {digest.name or ''},".replace(" ,", ","), ""]
    overdue = sorted((ln for ln in digest.lines if ln.offset_days < 0), key=lambda ln: ln.item.due_on)
    coming = sorted((ln for ln in digest.lines if ln.offset_days >= 0), key=lambda ln: ln.item.due_on)

    def row(line: DigestLine) -> list[str]:
        item = line.item
        if line.offset_days < 0:
            when = f"OVERDUE by {-line.offset_days} day{'s' if line.offset_days != -1 else ''} (was due {item.due_on:%d %b %Y})"
        elif line.offset_days == 0:
            when = f"due TODAY, {item.due_on:%d %b %Y}"
        else:
            when = f"due in {line.offset_days} day{'s' if line.offset_days != 1 else ''}, on {item.due_on:%d %b %Y}"
        form = f" ({item.form_code})" if item.form_code else ""
        why = ", ".join(ROLE_LABELS[r] for r in sorted(line.roles))
        return [f"- {line.entity_name}: {item.title}{form}, FY {item.fy}", f"  {when}. You are told because you are {why}."]

    if overdue:
        lines.append("Overdue")
        for line in overdue:
            lines += row(line)
        lines.append("")
    if coming:
        lines.append("Coming up")
        for line in coming:
            lines += row(line)
        lines.append("")
    lines += [
        "Open the compliance calendar to update a row once it is filed; a filed row is not reminded again.",
        "",
        "- OptiReach Secretarial",
    ]
    return "\n".join(lines)
