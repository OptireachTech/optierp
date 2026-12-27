"""Maker–checker on the actions where a mistake leaves the building.

Plan §8 gates four things on their own permission atoms — CTC issue, compliance
waive, share-transfer revert, filing record — precisely because each of them either
produces a document a third party relies on, or closes a statutory obligation on
the record. A permission atom answers "may this person do it at all". This module
answers the separate question of whether *one* person doing it alone is enough.

Three rules, and the middle one is the whole feature:

1. It is **off by default.** ``secretarial_settings.require_approval_for`` is an
   empty list until a firm opts in. Forcing a second signature on a sole
   practitioner would mean they could never issue a CTC, and a control that has to
   be worked around is worse than no control.
2. **The checker is never the maker.** Enforced here regardless of permissions,
   because a partner who holds every atom in the system would otherwise satisfy
   the control by approving their own request, which is not a control.
3. **An approval is bound to what was asked.** Approving does *not* replay the
   action — the maker repeats it, and the repeat is let through once. (An earlier
   version of this docstring claimed replay; it was never implemented, and
   replaying arbitrary actions would need a per-action executor that has to stay
   in step with every service it calls.) What the approval *is* bound to is the
   request: for an action on an existing row that is the row; for one that creates
   something (a CTC, a filing) it is a fingerprint of the content, via
   ``target_for``. Approving "certify this resolution for Mango" therefore cannot
   be spent on certifying a different resolution for Mango.

What this deliberately does not do is model a chain of approvers or thresholds.
One checker, one decision; a rejected request is not reopened, the maker asks
again, which keeps "approved" and "approved on the third attempt" distinguishable.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError, PermissionDeniedError, ValidationError
from app.core.security import CurrentUser
from app.models.secretarial import SecretarialApproval, SecretarialSettings
from app.models.secretarial.practice import APPROVAL_ACTIONS
from app.services.audit import log_audit, serialize_document
from app.services.pagination import paginate

_DOCTYPE = "Secretarial Approval"


# Fixed, arbitrary namespace so the same request always fingerprints to the same id.
_TARGET_NS = uuid.UUID("6f0d1c2e-3b4a-4c5d-8e9f-0a1b2c3d4e5f")


def target_for(entity_id: uuid.UUID, **fields: Any) -> uuid.UUID:
    """A stable id for an action that has no row yet.

    A CTC or a filing is *created* by the action being approved, so there is no
    document to key the approval on. Keying it on the entity alone would let one
    approval be spent on any CTC for that entity; keying on a fingerprint of the
    content binds it to the request that was actually reviewed.

    Deterministic (uuid5), so the maker's retry after approval computes the same
    id and finds the approval; different content computes a different id and is a
    new request — which also means two different pending requests for one entity
    no longer collide on the one-live-request-per-target index.
    """
    canonical = json.dumps(fields, sort_keys=True, default=str)
    return uuid.uuid5(_TARGET_NS, f"{entity_id}:{canonical}")


class ApprovalRequired(Exception):
    """Raised by a guarded action when a second signature is needed and absent.

    Carries the created request so the caller can hand its id straight back to the
    user — "submitted for approval", not "denied", which is the difference between
    a control and an obstacle.
    """

    def __init__(self, approval: SecretarialApproval) -> None:
        self.approval = approval
        super().__init__(f"{approval.action} needs a second approver")


async def required_actions(db: AsyncSession, company_id: uuid.UUID) -> set[str]:
    settings = await db.scalar(
        select(SecretarialSettings).where(SecretarialSettings.company_id == company_id)
    )
    configured = (settings.require_approval_for if settings else None) or []
    # Ignore anything unrecognised rather than failing: a stale action name left in
    # settings by a downgrade should not break every guarded action in the module.
    return {a for a in configured if a in APPROVAL_ACTIONS}


async def find_approved(
    db: AsyncSession,
    *,
    action: str,
    doctype: str,
    document_id: uuid.UUID,
    company_id: uuid.UUID,
) -> SecretarialApproval | None:
    """An approval that has been granted and not yet spent."""
    return await db.scalar(
        select(SecretarialApproval).where(
            SecretarialApproval.company_id == company_id,
            SecretarialApproval.doctype == doctype,
            SecretarialApproval.document_id == document_id,
            SecretarialApproval.action == action,
            SecretarialApproval.status == "approved",
        )
    )


async def guard(
    db: AsyncSession,
    *,
    action: str,
    doctype: str,
    document_id: uuid.UUID,
    user: CurrentUser,
    entity_id: uuid.UUID | None = None,
    summary: str | None = None,
    payload: dict[str, Any] | None = None,
) -> None:
    """Let a guarded action proceed, or raise ``ApprovalRequired`` having filed one.

    Call at the top of the action, before any side effect. Returning ``None`` means
    "go ahead" — either the firm has not switched this gate on, or a checker has
    already signed off.
    """
    assert user.company_id is not None
    if action not in await required_actions(db, user.company_id):
        return
    approved = await find_approved(
        db, action=action, doctype=doctype, document_id=document_id, company_id=user.company_id
    )
    if approved is not None:
        # Spend it, so one approval authorises one act. Leaving it standing would
        # turn a second signature into a standing permission. `used` rather than
        # `withdrawn` (and the checker's note left alone): who approved what is the
        # audit trail, and a trail that erases itself the moment it is relied on is
        # not one.
        approved.status = "used"
        approved.modified_by = user.id
        await db.flush()
        return

    existing = await db.scalar(
        select(SecretarialApproval).where(
            SecretarialApproval.company_id == user.company_id,
            SecretarialApproval.doctype == doctype,
            SecretarialApproval.document_id == document_id,
            SecretarialApproval.action == action,
            SecretarialApproval.status == "pending",
        )
    )
    if existing is None:
        existing = SecretarialApproval(
            company_id=user.company_id,
            action=action,
            doctype=doctype,
            document_id=document_id,
            entity_id=entity_id,
            status="pending",
            requested_by=user.id,
            summary=summary,
            payload=payload,
            owner=user.id,
            modified_by=user.id,
        )
        db.add(existing)
        await db.flush()
        await log_audit(
            db,
            doctype=_DOCTYPE,
            document_id=existing.id,
            action="INSERT",
            user_id=user.id,
            company_id=user.company_id,
            data_after=serialize_document(existing),
        )
        await db.commit()
        from app.services.reminders import alerts  # noqa: PLC0415

        await alerts.approval_requested(user.company_id, existing.id)
    raise ApprovalRequired(existing)


async def get_approval(
    db: AsyncSession, approval_id: uuid.UUID, company_id: uuid.UUID
) -> SecretarialApproval:
    row = await db.get(SecretarialApproval, approval_id)
    if row is None or row.company_id != company_id:
        raise NotFoundError("Approval request not found")
    return row


async def decide(
    db: AsyncSession,
    approval_id: uuid.UUID,
    *,
    approve: bool,
    note: str | None,
    user: CurrentUser,
) -> SecretarialApproval:
    """Approve or reject. The one rule that holds whatever permissions say: the
    checker cannot be the maker."""
    assert user.company_id is not None
    approval = await get_approval(db, approval_id, user.company_id)
    if approval.status != "pending":
        raise ValidationError(f"This request has already been {approval.status}")
    if approval.requested_by == user.id:
        raise PermissionDeniedError(
            "Someone else has to approve this. An approval you give yourself is not a "
            "second pair of eyes."
        )
    if not approve and not note:
        raise ValidationError(
            "Say why it was rejected — the maker has to know what to change",
            field="decision_note",
        )

    before = serialize_document(approval)
    approval.status = "approved" if approve else "rejected"
    approval.decided_by = user.id
    approval.decided_at = datetime.now(UTC)
    approval.decision_note = note
    approval.modified_by = user.id
    await db.flush()
    await log_audit(
        db,
        doctype=_DOCTYPE,
        document_id=approval.id,
        action="SUBMIT" if approve else "CANCEL",
        user_id=user.id,
        company_id=user.company_id,
        data_before=before,
        data_after=serialize_document(approval),
    )
    await db.commit()
    from app.services.reminders import alerts  # noqa: PLC0415

    await alerts.approval_decided(user.company_id, approval.id)
    return approval


async def withdraw(
    db: AsyncSession, approval_id: uuid.UUID, user: CurrentUser
) -> SecretarialApproval:
    """The maker changing their mind. Only theirs to withdraw."""
    assert user.company_id is not None
    approval = await get_approval(db, approval_id, user.company_id)
    if approval.status != "pending":
        raise ValidationError(f"This request has already been {approval.status}")
    if approval.requested_by != user.id:
        raise PermissionDeniedError("Only whoever asked for this approval can withdraw it")
    approval.status = "withdrawn"
    approval.modified_by = user.id
    await db.flush()
    await db.commit()
    from app.services.reminders import alerts  # noqa: PLC0415

    await alerts.resolve(user.company_id, f"Secretarial Approval:{approval.id}", "Withdrawn",
                         kinds=["cosec.approval_waiting"])
    return approval


async def list_approvals(
    db: AsyncSession,
    company_id: uuid.UUID,
    *,
    status: str | None = "pending",
    action: str | None = None,
    mine: uuid.UUID | None = None,
    page: int = 1,
    page_size: int = 50,
) -> tuple[list[SecretarialApproval], int]:
    stmt = select(SecretarialApproval).where(SecretarialApproval.company_id == company_id)
    if status:
        stmt = stmt.where(SecretarialApproval.status == status)
    if action:
        stmt = stmt.where(SecretarialApproval.action == action)
    if mine:
        stmt = stmt.where(SecretarialApproval.requested_by == mine)
    return await paginate(
        db, stmt.order_by(SecretarialApproval.creation.desc()), page, page_size
    )
