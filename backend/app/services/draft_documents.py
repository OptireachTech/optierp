"""Deleting a draft transaction (docstatus 0).

Only a draft can be removed: a submitted document has posted to the books and is cancelled,
never deleted. Permission is the doctype's ``delete`` action (an ``if_owner`` grant covers the
person's own drafts), and "own documents only" members cannot even see anyone else's rows
(Postgres row-level security), so a draft that is not theirs is simply "not found".
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import DocstatusError, NotFoundError, PermissionDeniedError, ValidationError
from app.core.permissions import has_permission
from app.core.security import CurrentUser
from app.models.attachments import Attachment
from app.services import storage
from app.services.audit import log_audit

# doctype -> (API collection prefix); the model comes from the pending-approvals table so the
# two lists of "documents a person drafts" cannot drift apart.


def draftable() -> dict[str, tuple[str, type]]:
    from app.services.pending_approvals import _specs  # noqa: PLC0415

    return {s.doctype: (s.path, s.model) for s in _specs()}


async def load_editable_draft(db: AsyncSession, model: type, doctype: str, doc_id: uuid.UUID, user: CurrentUser):
    """The draft to rewrite: same rules as delete_draft but for the ``write`` action. Not found
    (also what RLS gives for someone else's draft under "own documents only"), no ``write``
    permission (an ``if_owner`` grant covers only their own), or not a draft (409)."""
    if user.company_id is None:
        raise ValidationError("An active company is required")
    doc = await db.scalar(select(model).where(model.id == doc_id, model.company_id == user.company_id))
    if doc is None:
        raise NotFoundError(f"{doctype} not found")
    if not await has_permission(db, user, doctype, "write", doc_owner=doc.owner):
        raise PermissionDeniedError(f"Insufficient permissions: requires 'write' on {doctype}")
    if doc.docstatus != 0:
        raise DocstatusError(
            f"Only a draft can be edited. {doc.name} is "
            f"{'submitted: cancel it instead' if doc.docstatus == 1 else 'cancelled'}."
        )
    return doc


async def delete_draft(db: AsyncSession, doctype: str, doc_id: uuid.UUID, user: CurrentUser) -> None:
    if user.company_id is None:
        raise ValidationError("An active company is required")
    _path, model = draftable()[doctype]
    doc = await db.scalar(select(model).where(model.id == doc_id, model.company_id == user.company_id))
    if doc is None:
        raise NotFoundError(f"{doctype} not found")
    if not await has_permission(db, user, doctype, "delete", doc_owner=doc.owner):
        raise PermissionDeniedError(f"Insufficient permissions: requires 'delete' on {doctype}")
    if doc.docstatus != 0:
        raise DocstatusError(
            f"Only a draft can be deleted. {doc.name} is "
            f"{'submitted: cancel it instead' if doc.docstatus == 1 else 'cancelled'}."
        )

    number = doc.name
    await log_audit(
        db, doctype=doctype, document_id=doc.id, action="DELETE", user_id=user.id,
        company_id=user.company_id, data_before={"name": number, "docstatus": 0},
    )
    try:
        await db.delete(doc)
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise ValidationError(
            f"{doctype} {number} is used by another document and cannot be deleted. "
            "Delete or change that document first."
        ) from exc

    for att in (await db.scalars(select(Attachment).where(
        Attachment.company_id == user.company_id,
        Attachment.reference_doctype == doctype, Attachment.reference_id == doc_id,
    ))).all():
        if att.storage_backend == "s3" and att.storage_ref:
            await storage.delete_object(att.storage_ref)
        await db.delete(att)
    await db.commit()
