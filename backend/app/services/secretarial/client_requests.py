"""Client request lists: ask a client for papers and figures, and land what comes back (workbench plan 2.5).

The firm builds a list (from a template, or item by item) and sends it. The client opens a link that
answers **that list only**: a file for a document item, a number for a figure item, or a note. The
link is a portal token of its own purpose, ``client_upload``, so the read-only client portal keeps
its promise that nothing behind it changes anything.

Nothing a client sends changes a record by itself. A reply sits on its item as ``received`` until
someone at the firm reviews it:

* **accept** lands it. A document's file is moved to the entity's records, under the item's
  category. A figure is written into the entity's financial figures for the year, which is where
  the applicability tests read it, so the calendar is re-run afterwards as when figures are typed
  in by hand.
* **return** sends it back with a reason the client sees, and the client can answer again.
* **waive** drops an item that is no longer needed, with a reason.

A company whose books are kept here takes its figures from the ledger, so a list for it cannot ask
for figures: the ledger would overwrite them, or they would overwrite the ledger.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from pathlib import Path
from typing import Any

from fastapi import Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.exceptions import NotFoundError, ValidationError
from app.core.portal import default_expiry, generate_token, record_event
from app.core.security import CurrentUser
from app.models.attachments import Attachment
from app.models.core import Company
from app.models.secretarial import (
    SecretarialClientRequest,
    SecretarialClientRequestItem,
    SecretarialEntity,
    SecretarialFinancialFacts,
    SecretarialPortalToken,
)
from app.models.secretarial.requests import ITEM_OPEN_STATUSES
from app.services import storage
from app.services.audit import log_audit
from app.services.secretarial.common import enforce_entity_access, get_entity, parse_fy, scope_entities
from app.services.secretarial.financial_facts import FACT_FIELDS

_DOCTYPE = "Secretarial Client Request"
ITEM_DOCTYPE = "Secretarial Client Request Item"
ENTITY_DOCTYPE = "Secretarial Entity"
PURPOSE = "client_upload"
TARGET_DOCTYPE = "Client Request"

LINK_TTL_DAYS = 30
# Past the due date, so a client a few days late can still answer.
LINK_GRACE_DAYS = 14
MAX_FILE_BYTES = 10 * 1024 * 1024

_TEMPLATES_PATH = Path(__file__).resolve().parents[3] / "data" / "seeds" / "secretarial_request_templates.json"

FACT_LABELS = {
    "turnover": "turnover",
    "net_profit": "net profit",
    "net_worth": "net worth",
    "paid_up_capital": "paid-up capital",
    "free_reserves": "free reserves",
    "securities_premium": "securities premium",
    "borrowings": "borrowings",
    "deposits": "deposits",
}
# A loss or a negative net worth is a real answer; a negative turnover is a typing mistake.
NON_NEGATIVE = frozenset({"turnover", "paid_up_capital", "securities_premium", "borrowings", "deposits"})

# What a client may upload, by content type: the file name endings it may carry, and how its first
# bytes must start. A public upload is checked against its own bytes, not only against what the
# browser says it is.
_ZIP = (b"PK\x03\x04",)
UPLOAD_TYPES: dict[str, tuple[tuple[str, ...], tuple[bytes, ...] | None]] = {
    "application/pdf": ((".pdf",), (b"%PDF-",)),
    "image/jpeg": ((".jpg", ".jpeg"), (b"\xff\xd8\xff",)),
    "image/png": ((".png",), (b"\x89PNG\r\n\x1a\n",)),
    "image/webp": ((".webp",), (b"RIFF",)),
    "image/tiff": ((".tif", ".tiff"), (b"II*\x00", b"MM\x00*")),
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ((".docx",), _ZIP),
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ((".xlsx",), _ZIP),
    "application/msword": ((".doc",), (b"\xd0\xcf\x11\xe0",)),
    "application/vnd.ms-excel": ((".xls",), (b"\xd0\xcf\x11\xe0",)),
    "text/csv": ((".csv",), None),
}


# --- Templates ----------------------------------------------------------------------------------


@lru_cache
def _templates() -> dict[str, dict[str, Any]]:
    if not _TEMPLATES_PATH.exists():
        return {}
    data = json.loads(_TEMPLATES_PATH.read_text(encoding="utf-8"))
    return {t["code"]: t for t in data.get("templates", [])}


def templates() -> list[dict[str, Any]]:
    return [
        {
            "code": t["code"],
            "title": t["title"],
            "message": t.get("message"),
            "needs_fy": bool(t.get("needs_fy")),
            "items": t["items"],
        }
        for t in _templates().values()
    ]


# --- Checks shared by both sides ----------------------------------------------------------------


def _check_item(kind: str, *, label: str, fact_field: str | None, entity: SecretarialEntity, fy: str | None) -> None:
    if kind not in ("document", "figure"):
        raise ValidationError("An item asks for a document or a figure", field="kind")
    if not (label or "").strip():
        raise ValidationError("Say what you are asking for", field="label")
    if kind == "figure":
        if fact_field not in FACT_FIELDS:
            raise ValidationError(
                f"A figure must be one of the entity's financial figures: {', '.join(FACT_FIELDS)}",
                field="fact_field",
            )
        if entity.linked_company_id:
            raise ValidationError(
                "This company's books are kept here, so its figures come from the ledger. "
                "Ask for the document instead, or correct the books.",
                field="kind",
            )
        if not fy:
            raise ValidationError("A figure is for a year: give the list a financial year", field="fy")
        parse_fy(fy)
    elif fact_field:
        raise ValidationError("Only a figure names a financial figure", field="fact_field")


def parse_figure(raw: Any, field: str) -> Decimal:
    """A client's number: digits with commas and an optional minus sign or brackets, in rupees."""
    text = str(raw if raw is not None else "").strip().replace(",", "").replace("₹", "").strip()
    negative = text.startswith("(") and text.endswith(")")
    if negative:
        text = text[1:-1].strip()
    try:
        value = Decimal(text)
    except InvalidOperation as exc:
        raise ValidationError("Enter the figure as a number, in rupees", field="value") from exc
    if not value.is_finite():
        raise ValidationError("Enter the figure as a number, in rupees", field="value")
    if negative:
        value = -value
    if abs(value) >= Decimal("1e17"):
        raise ValidationError("That figure is too large", field="value")
    if value < 0 and field in NON_NEGATIVE:
        raise ValidationError(f"{FACT_LABELS[field].capitalize()} cannot be negative", field="value")
    return value.quantize(Decimal("0.01"))


def check_upload(file_name: str, content_type: str, raw: bytes) -> None:
    """Refuse a file whose type, name or first bytes do not agree."""
    allowed = UPLOAD_TYPES.get(content_type)
    if allowed is None:
        raise ValidationError(
            "Send a PDF, an image (JPEG, PNG, WebP or TIFF), a Word or Excel file, or a CSV",
            field="content_type",
        )
    endings, magic = allowed
    name = (file_name or "").strip().lower()
    if not name.endswith(endings):
        raise ValidationError(f"A {content_type} file should end in {' or '.join(endings)}", field="file_name")
    if not raw:
        raise ValidationError("The file is empty", field="content_base64")
    if len(raw) > MAX_FILE_BYTES:
        raise ValidationError(f"Files can be up to {MAX_FILE_BYTES // (1024 * 1024)} MB", field="content_base64")
    if magic is not None and not raw.startswith(magic):
        raise ValidationError("The file's contents do not match its type", field="content_base64")
    if content_type == "image/webp" and raw[8:12] != b"WEBP":
        raise ValidationError("The file's contents do not match its type", field="content_base64")


def _decode(content_base64: str) -> bytes:
    if len(content_base64) > MAX_FILE_BYTES * 4 // 3 + 1024:
        raise ValidationError(f"Files can be up to {MAX_FILE_BYTES // (1024 * 1024)} MB", field="content_base64")
    try:
        return base64.b64decode(content_base64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValidationError("The file did not arrive whole; please try again", field="content_base64") from exc


# --- The firm's side ----------------------------------------------------------------------------


async def _request(db: AsyncSession, request_id: uuid.UUID, company_id: uuid.UUID) -> SecretarialClientRequest:
    row = await db.get(SecretarialClientRequest, request_id)
    if row is None or row.company_id != company_id:
        raise NotFoundError("Request list not found")
    await enforce_entity_access(db, row.entity_id, company_id, "Request list")
    return row


async def _items(db: AsyncSession, request_id: uuid.UUID) -> list[SecretarialClientRequestItem]:
    return list(
        (
            await db.execute(
                select(SecretarialClientRequestItem)
                .where(SecretarialClientRequestItem.request_id == request_id)
                .order_by(SecretarialClientRequestItem.seq)
            )
        )
        .scalars()
        .all()
    )


async def _item(db: AsyncSession, request: SecretarialClientRequest, item_id: uuid.UUID) -> SecretarialClientRequestItem:
    item = await db.get(SecretarialClientRequestItem, item_id)
    if item is None or item.request_id != request.id:
        raise NotFoundError("Item not found")
    return item


def _new_item(request: SecretarialClientRequest, seq: int, spec: dict[str, Any], user: CurrentUser | None) -> SecretarialClientRequestItem:
    kind = spec.get("kind") or "document"
    return SecretarialClientRequestItem(
        company_id=request.company_id,
        request_id=request.id,
        seq=seq,
        kind=kind,
        label=spec["label"].strip(),
        help_text=spec.get("help_text"),
        required=spec.get("required", True),
        category=spec.get("category") if kind == "document" else None,
        fact_field=spec.get("fact_field") if kind == "figure" else None,
        fy=(spec.get("fy") or request.fy) if kind == "figure" else None,
        owner=user.id if user else None,
        modified_by=user.id if user else None,
    )


async def create(
    db: AsyncSession,
    user: CurrentUser,
    *,
    entity_id: uuid.UUID,
    title: str | None = None,
    fy: str | None = None,
    template: str | None = None,
    message: str | None = None,
    due_on: date | None = None,
    items: list[dict[str, Any]] | None = None,
    notes: str | None = None,
) -> SecretarialClientRequest:
    assert user.company_id is not None
    entity = await get_entity(db, entity_id, user.company_id)
    spec = None
    if template:
        spec = _templates().get(template)
        if spec is None:
            raise ValidationError("No such template", field="template")
    if fy:
        parse_fy(fy)
    specs = list(items or [])
    if spec:
        template_items = [dict(i) for i in spec["items"]]
        # A ledger company's figures come from its books, so a template's figure items are left out
        # rather than refusing the whole list.
        if entity.linked_company_id:
            template_items = [i for i in template_items if i.get("kind") != "figure"]
        specs = template_items + specs
    if not specs:
        raise ValidationError("A request list needs at least one item", field="items")
    title = (title or (spec["title"] if spec else "")).strip()
    if not title:
        raise ValidationError("Give the list a title", field="title")
    if any(s.get("kind") == "figure" for s in specs) and not fy:
        raise ValidationError("This list asks for figures: give it a financial year", field="fy")
    for s in specs:
        _check_item(
            s.get("kind") or "document",
            label=s.get("label") or "",
            fact_field=s.get("fact_field"),
            entity=entity,
            fy=s.get("fy") or fy,
        )

    request = SecretarialClientRequest(
        company_id=user.company_id,
        entity_id=entity.id,
        title=title[:200],
        fy=fy,
        template=template,
        message=message if message is not None else (spec.get("message") if spec else None),
        due_on=due_on,
        status="draft",
        notes=notes,
        owner=user.id,
        modified_by=user.id,
    )
    db.add(request)
    await db.flush()
    for seq, s in enumerate(specs, start=1):
        db.add(_new_item(request, seq, s, user))
    await db.flush()
    await log_audit(
        db,
        doctype=_DOCTYPE,
        document_id=request.id,
        action="INSERT",
        user_id=user.id,
        company_id=user.company_id,
        data_after={"title": request.title, "entity_id": str(entity.id), "items": len(specs), "template": template},
    )
    return request


async def add_item(
    db: AsyncSession, user: CurrentUser, request_id: uuid.UUID, spec: dict[str, Any]
) -> SecretarialClientRequestItem:
    assert user.company_id is not None
    request = await _request(db, request_id, user.company_id)
    if request.status not in ("draft", "sent"):
        raise ValidationError("This list is closed", field="status")
    entity = await get_entity(db, request.entity_id, user.company_id)
    _check_item(
        spec.get("kind") or "document",
        label=spec.get("label") or "",
        fact_field=spec.get("fact_field"),
        entity=entity,
        fy=spec.get("fy") or request.fy,
    )
    last = await db.scalar(
        select(func.max(SecretarialClientRequestItem.seq)).where(SecretarialClientRequestItem.request_id == request.id)
    )
    item = _new_item(request, (last or 0) + 1, spec, user)
    db.add(item)
    await db.flush()
    return item


async def remove_item(db: AsyncSession, user: CurrentUser, request_id: uuid.UUID, item_id: uuid.UUID) -> None:
    assert user.company_id is not None
    request = await _request(db, request_id, user.company_id)
    item = await _item(db, request, item_id)
    if item.status != "pending" or item.responded_at is not None:
        raise ValidationError("The client has answered this item; waive it instead", field="status")
    await db.delete(item)
    await db.flush()


async def update(
    db: AsyncSession, user: CurrentUser, request_id: uuid.UUID, values: dict[str, Any]
) -> SecretarialClientRequest:
    assert user.company_id is not None
    request = await _request(db, request_id, user.company_id)
    if request.status not in ("draft", "sent"):
        raise ValidationError("This list is closed", field="status")
    for key in ("title", "message", "due_on", "notes"):
        if key in values:
            setattr(request, key, values[key])
    request.modified_by = user.id
    await db.flush()
    return request


def _link_expiry(due_on: date | None) -> datetime:
    standard = default_expiry(LINK_TTL_DAYS)
    if due_on is None:
        return standard
    after_due = datetime(due_on.year, due_on.month, due_on.day, tzinfo=UTC) + timedelta(days=LINK_GRACE_DAYS + 1)
    return max(standard, after_due)


async def _revoke_links(db: AsyncSession, request: SecretarialClientRequest, reason: str) -> None:
    now = datetime.now(UTC)
    tokens = (
        (
            await db.execute(
                select(SecretarialPortalToken).where(
                    SecretarialPortalToken.purpose == PURPOSE,
                    SecretarialPortalToken.target_doctype == TARGET_DOCTYPE,
                    SecretarialPortalToken.target_id == request.id,
                    SecretarialPortalToken.revoked_at.is_(None),
                )
            )
        )
        .scalars()
        .all()
    )
    for token in tokens:
        token.revoked_at = now
        token.revoked_reason = reason


async def send(
    db: AsyncSession,
    user: CurrentUser,
    request_id: uuid.UUID,
    *,
    recipient_email: str,
    recipient_name: str | None = None,
    send_email: bool = True,
) -> tuple[SecretarialClientRequest, str, str | None]:
    """Send (or send again) the list. Returns the row, the **raw link** and the email outcome.

    One live link per list: sending again revokes the earlier link, so a link sent to the wrong
    address stops working. Only the hash is stored, so this is the one chance to copy the link.
    """
    assert user.company_id is not None
    request = await _request(db, request_id, user.company_id)
    if request.status not in ("draft", "sent"):
        raise ValidationError("This list is closed", field="status")
    if not await _items(db, request.id):
        raise ValidationError("A request list needs at least one item", field="items")
    address = (recipient_email or "").strip().lower()
    if "@" not in address:
        raise ValidationError("That does not look like an email address", field="recipient_email")
    entity = await get_entity(db, request.entity_id, user.company_id)

    await _revoke_links(db, request, "Replaced by a newer link")
    raw, hashed = generate_token()
    db.add(
        SecretarialPortalToken(
            company_id=request.company_id,
            purpose=PURPOSE,
            token_hash=hashed,
            entity_id=request.entity_id,
            target_doctype=TARGET_DOCTYPE,
            target_id=request.id,
            expires_at=_link_expiry(request.due_on),
        )
    )
    request.status = "sent"
    request.recipient_email = address
    request.recipient_name = recipient_name or request.recipient_name
    request.sent_at = datetime.now(UTC)
    request.modified_by = user.id
    await db.flush()
    link = f"{get_settings().public_base_url.rstrip('/')}/p/u/{raw}"

    email_status: str | None = None
    if send_email:
        from app.services.email import send_document_email

        firm = await db.get(Company, user.company_id)
        due = f"\nPlease answer by {request.due_on:%d %B %Y}.\n" if request.due_on else ""
        body = (
            f"Dear {request.recipient_name or 'Sir or Madam'},\n\n"
            f"{request.title}\n\n"
            f"{request.message or ''}\n{due}\n"
            f"You can send the papers and figures here, item by item:\n{link}\n\n"
            f"The link needs no login and works for this list only.\n\n"
            f"— {firm.company_name if firm else ''}, for {entity.entity_name}"
        )
        log = await send_document_email(
            db,
            company_id=user.company_id,
            to=[address],
            subject=f"{entity.entity_name}: {request.title}",
            body=body,
            reference_doctype=_DOCTYPE,
            reference_id=request.id,
            user_id=user.id,
        )
        email_status = log.status

    await log_audit(
        db,
        doctype=_DOCTYPE,
        document_id=request.id,
        action="SUBMIT",
        user_id=user.id,
        company_id=user.company_id,
        data_after={"status": "sent", "recipient": address},
    )
    return request, link, email_status


async def open_items(db: AsyncSession, request_id: uuid.UUID) -> tuple[int, int]:
    """(items still to send — pending or returned, all items)."""
    items = await _items(db, request_id)
    return sum(1 for i in items if i.status in ("pending", "returned")), len(items)


async def remind(
    db: AsyncSession,
    company_id: uuid.UUID,
    request_id: uuid.UUID,
    *,
    actor_id: uuid.UUID | None,
    reminder_no: int,
) -> tuple[str, str | None]:
    """Chase the client for what is still to send (reminders plan §5.6, ``ext.client_documents``).

    Like sending again, it replaces the link (one live link per list), so the email says earlier
    links no longer work. Returns the email status (Sent / Failed) and the error, if any. The caller
    commits and records the delivery."""
    from app.services.email import send_document_email  # noqa: PLC0415

    request = await _request(db, request_id, company_id)
    if request.status != "sent" or not request.recipient_email:
        raise ValidationError("Only a sent list with a recipient can be chased", field="status")
    still, total = await open_items(db, request.id)
    if not still:
        raise ValidationError("Nothing is left to send on this list", field="items")
    entity = await get_entity(db, request.entity_id, company_id)

    await _revoke_links(db, request, "Replaced by a reminder")
    raw, hashed = generate_token()
    db.add(
        SecretarialPortalToken(
            company_id=request.company_id,
            purpose=PURPOSE,
            token_hash=hashed,
            entity_id=request.entity_id,
            target_doctype=TARGET_DOCTYPE,
            target_id=request.id,
            expires_at=_link_expiry(request.due_on),
        )
    )
    await db.flush()
    link = f"{get_settings().public_base_url.rstrip('/')}/p/u/{raw}"
    firm = await db.get(Company, company_id)
    today = date.today()
    if request.due_on is None:
        when = ""
    elif request.due_on > today:
        when = f"It is due on {request.due_on:%d %B %Y}.\n"
    elif request.due_on == today:
        when = "It is due today.\n"
    else:
        when = f"It was due on {request.due_on:%d %B %Y}.\n"
    body = (
        f"Dear {request.recipient_name or 'Sir or Madam'},\n\n"
        f"A reminder about \"{request.title}\": {still} of {total} item{'s' if total != 1 else ''} "
        f"{'are' if still != 1 else 'is'} still to send.\n{when}\n"
        f"Please use this link (earlier links no longer work):\n{link}\n\n"
        f"The link needs no login and works for this list only.\n\n"
        f"— {firm.company_name if firm else ''}, for {entity.entity_name}"
    )
    log = await send_document_email(
        db,
        company_id=company_id,
        to=[request.recipient_email],
        subject=f"Reminder {reminder_no}: {entity.entity_name}: {request.title}",
        body=body,
        reference_doctype=_DOCTYPE,
        reference_id=request.id,
        user_id=actor_id,
    )
    await log_audit(
        db,
        doctype=_DOCTYPE,
        document_id=request.id,
        action="UPDATE",
        user_id=actor_id,
        company_id=company_id,
        data_after={"reminder": reminder_no, "to": request.recipient_email, "email": log.status},
    )
    return log.status, log.error_message


async def close(
    db: AsyncSession, user: CurrentUser, request_id: uuid.UUID, *, cancel: bool = False
) -> SecretarialClientRequest:
    """Close the list (or cancel it). The link stops working at once."""
    assert user.company_id is not None
    request = await _request(db, request_id, user.company_id)
    if request.status in ("closed", "cancelled"):
        return request
    await _revoke_links(db, request, "Request list cancelled" if cancel else "Request list closed")
    request.status = "cancelled" if cancel else "closed"
    request.closed_at = datetime.now(UTC)
    request.modified_by = user.id
    await db.flush()
    await log_audit(
        db,
        doctype=_DOCTYPE,
        document_id=request.id,
        action="CANCEL" if cancel else "UPDATE",
        user_id=user.id,
        company_id=user.company_id,
        data_after={"status": request.status},
    )
    return request


def _rupees(value: Decimal | None) -> str:
    if value is None:
        return "nil"
    sign = "-" if value < 0 else ""
    whole, _, paise = f"{abs(value):.2f}".partition(".")
    # Indian grouping: the last three digits, then pairs.
    head, tail = whole[:-3], whole[-3:]
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    grouped = ",".join(groups + [tail]) if groups else tail
    return f"{sign}{grouped}" + ("" if paise == "00" else f".{paise}")


async def accept_item(
    db: AsyncSession, user: CurrentUser, request_id: uuid.UUID, item_id: uuid.UUID, *, note: str | None = None
) -> SecretarialClientRequestItem:
    """Land a reply in the records. A figure needs the right to change the financial figures."""
    assert user.company_id is not None
    request = await _request(db, request_id, user.company_id)
    item = await _item(db, request, item_id)
    if item.status != "received":
        raise ValidationError("Only a reply that has come in and is not yet reviewed can be accepted", field="status")
    entity = await get_entity(db, request.entity_id, user.company_id)
    now = datetime.now(UTC)

    if item.kind == "document":
        attachment = await db.get(Attachment, item.attachment_id) if item.attachment_id else None
        if attachment is None or attachment.company_id != user.company_id:
            raise ValidationError("The file for this item is missing", field="attachment_id")
        attachment.reference_doctype = ENTITY_DOCTYPE
        attachment.reference_id = entity.id
        attachment.category = item.category or "client_request"
        attachment.description = (
            f"{item.label}. From the client request \"{request.title}\", accepted {now:%d %b %Y}."
        )
        attachment.modified_by = user.id
        item.landed_in = f"{entity.entity_name}'s records, under {attachment.category.replace('_', ' ')}"
    else:
        if entity.linked_company_id:
            raise ValidationError(
                "This company's books are kept here, so its figures come from the ledger. Waive this item.",
                field="kind",
            )
        fy = item.fy or request.fy
        assert fy is not None and item.fact_field is not None
        stored = await db.scalar(
            select(SecretarialFinancialFacts).where(
                SecretarialFinancialFacts.entity_id == entity.id,
                SecretarialFinancialFacts.fy == fy,
            )
        )
        if stored is None:
            stored = SecretarialFinancialFacts(company_id=user.company_id, entity_id=entity.id, fy=fy)
            db.add(stored)
        before = getattr(stored, item.fact_field, None)
        setattr(stored, item.fact_field, item.response_value)
        stored.source = "manual"
        stored.computed_at = now
        stored.modified_by = user.id
        line = f"{FACT_LABELS[item.fact_field].capitalize()} from the client request \"{request.title}\", accepted {now:%d %b %Y}."
        stored.notes = f"{stored.notes}\n{line}" if stored.notes else line
        was = "" if before is None or Decimal(before) == item.response_value else f" (was {_rupees(Decimal(before))})"
        item.landed_in = f"Financial figures {fy}: {FACT_LABELS[item.fact_field]} {_rupees(item.response_value)}{was}"

    item.status = "accepted"
    item.reviewed_at = now
    item.reviewed_by = user.id
    item.review_note = note
    item.modified_by = user.id
    await db.flush()
    await log_audit(
        db,
        doctype=ITEM_DOCTYPE,
        document_id=item.id,
        action="UPDATE",
        user_id=user.id,
        company_id=user.company_id,
        data_after={"status": "accepted", "landed_in": item.landed_in},
    )
    return item


async def return_item(
    db: AsyncSession, user: CurrentUser, request_id: uuid.UUID, item_id: uuid.UUID, *, reason: str
) -> SecretarialClientRequestItem:
    """Send a reply back. The client sees the reason and can answer again."""
    assert user.company_id is not None
    request = await _request(db, request_id, user.company_id)
    item = await _item(db, request, item_id)
    if item.status != "received":
        raise ValidationError("Only a reply that has come in and is not yet reviewed can be sent back", field="status")
    if not (reason or "").strip():
        raise ValidationError("Tell the client what is wrong", field="reason")
    item.status = "returned"
    item.review_note = reason.strip()
    item.reviewed_at = datetime.now(UTC)
    item.reviewed_by = user.id
    item.modified_by = user.id
    await db.flush()
    return item


async def waive_item(
    db: AsyncSession, user: CurrentUser, request_id: uuid.UUID, item_id: uuid.UUID, *, reason: str
) -> SecretarialClientRequestItem:
    assert user.company_id is not None
    request = await _request(db, request_id, user.company_id)
    item = await _item(db, request, item_id)
    if item.status not in ITEM_OPEN_STATUSES:
        raise ValidationError("This item is already settled", field="status")
    if not (reason or "").strip():
        raise ValidationError("Say why the item is no longer needed", field="reason")
    item.status = "waived"
    item.review_note = reason.strip()
    item.reviewed_at = datetime.now(UTC)
    item.reviewed_by = user.id
    item.modified_by = user.id
    await db.flush()
    return item


def _item_out(item: SecretarialClientRequestItem, *, for_client: bool = False) -> dict[str, Any]:
    out = {
        "id": item.id,
        "seq": item.seq,
        "kind": item.kind,
        "label": item.label,
        "help_text": item.help_text,
        "required": item.required,
        "category": item.category,
        "fact_field": item.fact_field,
        "fy": item.fy,
        "status": item.status,
        "response_value": item.response_value,
        "response_note": item.response_note,
        "file_name": item.file_name,
        "responded_at": item.responded_at,
        "review_note": item.review_note,
    }
    if for_client:
        # The client sees why something came back, not the firm's internal notes on an accepted
        # or waived item.
        if item.status not in ("returned", "waived"):
            out["review_note"] = None
        return out
    out.update(
        {
            "attachment_id": item.attachment_id,
            "reviewed_at": item.reviewed_at,
            "reviewed_by": item.reviewed_by,
            "landed_in": item.landed_in,
        }
    )
    return out


def _progress(items: list[SecretarialClientRequestItem]) -> dict[str, int]:
    counts = {s: 0 for s in ("pending", "received", "accepted", "returned", "waived")}
    for i in items:
        counts[i.status] = counts.get(i.status, 0) + 1
    counts["total"] = len(items)
    counts["outstanding"] = sum(1 for i in items if i.status in ITEM_OPEN_STATUSES and i.required)
    return counts


def _summary(request: SecretarialClientRequest, entity_name: str | None, items: list[SecretarialClientRequestItem]) -> dict[str, Any]:
    progress = _progress(items)
    today = date.today()
    return {
        "id": request.id,
        "entity_id": request.entity_id,
        "entity_name": entity_name,
        "title": request.title,
        "fy": request.fy,
        "template": request.template,
        "message": request.message,
        "due_on": request.due_on,
        "status": request.status,
        "recipient_email": request.recipient_email,
        "recipient_name": request.recipient_name,
        "sent_at": request.sent_at,
        "closed_at": request.closed_at,
        "notes": request.notes,
        "progress": progress,
        "is_overdue": bool(
            request.status == "sent" and request.due_on and request.due_on < today and progress["outstanding"]
        ),
        "awaiting_review": progress["received"],
    }


async def detail(db: AsyncSession, company_id: uuid.UUID, request_id: uuid.UUID) -> dict[str, Any]:
    request = await _request(db, request_id, company_id)
    entity = await db.get(SecretarialEntity, request.entity_id)
    items = await _items(db, request.id)
    token = await db.scalar(
        select(SecretarialPortalToken).where(
            SecretarialPortalToken.purpose == PURPOSE,
            SecretarialPortalToken.target_id == request.id,
            SecretarialPortalToken.revoked_at.is_(None),
        )
    )
    return {
        **_summary(request, entity.entity_name if entity else None, items),
        "items": [_item_out(i) for i in items],
        "link": {
            "expires_at": token.expires_at if token else None,
            "last_used_at": token.last_used_at if token else None,
            "use_count": token.use_count if token else 0,
        },
    }


async def list_requests(
    db: AsyncSession,
    company_id: uuid.UUID,
    *,
    entity_id: uuid.UUID | None = None,
    status: str | None = None,
) -> list[dict[str, Any]]:
    stmt = (
        select(SecretarialClientRequest, SecretarialEntity.entity_name)
        .join(SecretarialEntity, SecretarialEntity.id == SecretarialClientRequest.entity_id)
        .where(SecretarialClientRequest.company_id == company_id)
    )
    stmt = await scope_entities(db, stmt, SecretarialClientRequest.entity_id, company_id)
    if entity_id is not None:
        stmt = stmt.where(SecretarialClientRequest.entity_id == entity_id)
    if status:
        stmt = stmt.where(SecretarialClientRequest.status == status)
    rows = (await db.execute(stmt.order_by(SecretarialClientRequest.creation.desc()).limit(500))).all()
    ids = [r[0].id for r in rows]
    by_request: dict[uuid.UUID, list[SecretarialClientRequestItem]] = {i: [] for i in ids}
    if ids:
        for item in (
            await db.execute(select(SecretarialClientRequestItem).where(SecretarialClientRequestItem.request_id.in_(ids)))
        ).scalars():
            by_request[item.request_id].append(item)
    return [_summary(r, name, by_request[r.id]) for r, name in rows]


async def entity_files(db: AsyncSession, company_id: uuid.UUID, entity_id: uuid.UUID) -> list[dict[str, Any]]:
    """What client requests have landed in an entity's records."""
    await get_entity(db, entity_id, company_id)
    rows = (
        (
            await db.execute(
                select(Attachment)
                .where(
                    Attachment.company_id == company_id,
                    Attachment.reference_doctype == ENTITY_DOCTYPE,
                    Attachment.reference_id == entity_id,
                )
                .order_by(Attachment.creation.desc())
                .limit(500)
            )
        )
        .scalars()
        .all()
    )
    return [
        {
            "id": a.id,
            "file_name": a.file_name,
            "category": a.category,
            "description": a.description,
            "file_size": a.file_size,
            "creation": a.creation,
        }
        for a in rows
    ]


# --- The client's side (no account; a client_upload token) ---------------------------------------


async def portal_request(db: AsyncSession, token: SecretarialPortalToken) -> SecretarialClientRequest:
    """The list behind a token. A closed or cancelled list reads as a dead link."""
    request = await db.get(SecretarialClientRequest, token.target_id)
    if request is None or token.target_doctype != TARGET_DOCTYPE or request.status != "sent":
        raise NotFoundError("This request is closed. Please contact the firm if you still need to send anything.")
    return request


async def portal_view(db: AsyncSession, token: SecretarialPortalToken, http_request: Request | None = None) -> dict[str, Any]:
    request = await portal_request(db, token)
    entity = await db.get(SecretarialEntity, request.entity_id)
    firm = await db.get(Company, request.company_id)
    items = await _items(db, request.id)
    await record_event(db, token, "client_request_view", http_request)
    return {
        "entity_name": entity.entity_name if entity else "",
        "firm_name": firm.company_name if firm else "",
        "title": request.title,
        "message": request.message,
        "due_on": request.due_on,
        "fy": request.fy,
        "items": [_item_out(i, for_client=True) for i in items],
        "progress": _progress(items),
    }


async def _answerable(db: AsyncSession, token: SecretarialPortalToken, item_id: uuid.UUID, kind: str | None) -> tuple[SecretarialClientRequest, SecretarialClientRequestItem]:
    request = await portal_request(db, token)
    item = await db.get(SecretarialClientRequestItem, item_id)
    if item is None or item.request_id != request.id:
        raise NotFoundError("That item is not on this request.")
    if item.status in ("accepted", "waived"):
        raise ValidationError("The firm has already settled this item.", field="status")
    if kind and item.kind != kind:
        raise ValidationError(
            "This item asks for a file." if item.kind == "document" else "This item asks for a figure.",
            field="kind",
        )
    return request, item


async def portal_file(
    db: AsyncSession,
    token: SecretarialPortalToken,
    item_id: uuid.UUID,
    *,
    file_name: str,
    content_type: str,
    content_base64: str,
    note: str | None = None,
    http_request: Request | None = None,
) -> dict[str, Any]:
    request, item = await _answerable(db, token, item_id, "document")
    raw = _decode(content_base64)
    check_upload(file_name, content_type, raw)

    attachment_id = uuid.uuid4()
    safe_name = Path(file_name.replace("\\", "/")).name[:255] or "upload"
    key = storage.attachment_key(request.company_id, attachment_id, safe_name)
    await storage.put_object(key, raw, content_type)
    db.add(
        Attachment(
            id=attachment_id,
            company_id=request.company_id,
            file_name=safe_name,
            content_type=content_type,
            file_size=len(raw),
            sha256=hashlib.sha256(raw).hexdigest(),
            storage_backend="s3",
            storage_ref=key,
            reference_doctype=ITEM_DOCTYPE,
            reference_id=item.id,
            category="client_request",
            description=f"Sent by the client for \"{item.label}\"",
        )
    )
    await db.flush()
    # An earlier file on the same item stays where it is, referenced to the item, so what the client
    # sent first is not lost when they send again.
    item.attachment_id = attachment_id
    item.file_name = safe_name
    return await _received(db, token, item, note, http_request, {"file_name": safe_name, "size": len(raw)})


async def portal_figure(
    db: AsyncSession,
    token: SecretarialPortalToken,
    item_id: uuid.UUID,
    *,
    value: Any,
    note: str | None = None,
    http_request: Request | None = None,
) -> dict[str, Any]:
    _, item = await _answerable(db, token, item_id, "figure")
    assert item.fact_field is not None
    item.response_value = parse_figure(value, item.fact_field)
    return await _received(db, token, item, note, http_request, {"value": str(item.response_value)})


async def portal_note(
    db: AsyncSession,
    token: SecretarialPortalToken,
    item_id: uuid.UUID,
    *,
    note: str,
    http_request: Request | None = None,
) -> dict[str, Any]:
    """A note without an answer ("we do not have this"): the firm sees it, the item stays open."""
    _, item = await _answerable(db, token, item_id, None)
    if not (note or "").strip():
        raise ValidationError("Write a note", field="note")
    item.response_note = note.strip()[:2000]
    item.responded_at = datetime.now(UTC)
    await db.flush()
    await record_event(db, token, "client_request_note", http_request, {"item_id": str(item.id)})
    return _item_out(item, for_client=True)


async def _received(
    db: AsyncSession,
    token: SecretarialPortalToken,
    item: SecretarialClientRequestItem,
    note: str | None,
    http_request: Request | None,
    payload: dict[str, Any],
) -> dict[str, Any]:
    item.status = "received"
    item.response_note = (note or "").strip()[:2000] or None
    item.responded_at = datetime.now(UTC)
    item.reviewed_at = None
    item.reviewed_by = None
    item.review_note = None
    await db.flush()
    await record_event(db, token, "client_request_answer", http_request, {"item_id": str(item.id), **payload})
    await log_audit(
        db,
        doctype=ITEM_DOCTYPE,
        document_id=item.id,
        action="UPDATE",
        user_id=None,
        company_id=item.company_id,
        data_after={"status": "received", "by": "client", **payload},
    )
    return _item_out(item, for_client=True)
