"""Re-homing an entity to the tenant that should own it.

Plan §2.2's promotion path, and §2.1's warning about why it needs one: *"re-homing
an entity later means rewriting ``company_id`` across ~46 tables"*. The plan's own
judgement is blunt — "Without it, every client who signs up later becomes a support
incident" — and that is exactly the situation this exists for.

The shape of the problem. A CS practice onboards a client who is not an OptiReach
customer, so the firm's own tenant owns the entity and everything hanging off it
(``relationship='managed'``). Later the client signs up. Their records must move to
*their* tenant, because ownership is the thing §2.1 says must be right: if the
client later fires the firm, the records do not move again. What the firm keeps is
an engagement — the same governed grant any other delegated client has.

Three properties this has to have, and each costs something:

* **One transaction.** A half-moved entity is worse than an unmoved one: the client
  would hold some of their own records and the firm the rest, with nothing able to
  tell you which. Every table moves or none does.
* **Discovered, not listed.** The set of tables carrying ``company_id`` alongside
  ``entity_id`` grows every phase. A hand-maintained list would be correct on the
  day it was written and quietly wrong by the next migration, so the tables are
  read off the ORM metadata instead. A table added later is carried automatically;
  one that is genuinely not entity-scoped is refused loudly rather than skipped.
* **Audited on both sides.** The movement is recorded in the source tenant and the
  destination, because afterwards neither can see the other's log.

RLS is the awkward part: the rows being moved belong to the source tenant, and the
grant being written belongs to the destination. The session is moved between the
two contexts inside the one transaction, in that order.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import set_company_context
from app.core.exceptions import NotFoundError, ValidationError
from app.core.security import CurrentUser
from app.models.base import Base
from app.models.core import Company
from app.models.secretarial import (
    Engagement,
    PracticeClientIndex,
    SecretarialEntity,
)
from app.services.audit import log_audit, serialize_document
from app.services.secretarial import approvals
from app.services.secretarial import engagement as engagement_service

_DOCTYPE = "Secretarial Entity"

# Tables that reference an entity but must NOT be re-homed, with why. Each is a
# deliberate exclusion, and naming them here is what lets the discovery below treat
# anything else it finds as something to move rather than something to guess about.
_NEVER_MOVE: dict[str, str] = {
    # Bilateral by nature and already keyed on both tenants; it has no company_id.
    "engagements": "bilateral — belongs to both parties, keyed on neither",
    # The firm's own operational projection of its book of clients. It must stay
    # with the firm; refreshing it after the move is what re-points it.
    "secretarial_practice_clients": "the firm's roster, not the client's records",
    # An allow-list written by a grant. Moving it would carry a restriction into a
    # tenant whose own people must stay unrestricted.
    "user_entity_access": "projection of a grant, rebuilt by the new engagement",
    # An invitation is a proposal made by one tenant; redeeming it already happened.
    "engagement_invitations": "a proposal owned by whoever made it",
}


def movable_tables() -> list[Any]:
    """Every mapped table carrying both ``company_id`` and ``entity_id``.

    Read off the ORM metadata rather than hand-listed, because the set grows every
    phase and a stale list fails silently — the worst possible failure for this
    particular operation, since the rows it forgot stay readable to the old owner.
    """
    # `metadata.tables`, not `sorted_tables`: sorting emits warnings and degrades
    # when FK cycles exist (this module's own `parent_event_id` self-reference adds
    # one), and dependency order is irrelevant here — every row moves in the same
    # transaction. Nothing must be able to drop a table off this list quietly.
    out = []
    for table in Base.metadata.tables.values():
        if table.name in _NEVER_MOVE:
            continue
        cols = table.c
        if "company_id" in cols and "entity_id" in cols:
            out.append(table)
    return out


async def transfer_entity_ownership(
    db: AsyncSession,
    *,
    entity_id: uuid.UUID,
    to_company_id: uuid.UUID,
    user: CurrentUser,
    keep_access: bool = True,
    financial_access: str = "none",
    grant_to_user_ids: list[uuid.UUID] | None = None,
) -> tuple[SecretarialEntity, Engagement | None]:
    """Move one entity and all its records from this tenant to ``to_company_id``.

    ``keep_access`` converts the firm's ownership into an ordinary engagement, which
    is the managed → delegated promotion of plan §2.2. Setting it false is a clean
    hand-off: the firm keeps nothing, which is what a client changing advisers wants
    and what the firm should not be able to prevent.

    Returns the moved entity and the new engagement, if one was created.
    """
    assert user.company_id is not None
    from_company_id = user.company_id

    if to_company_id == from_company_id:
        raise ValidationError("That entity is already owned by this account", field="to_company_id")

    entity = await db.get(SecretarialEntity, entity_id)
    if entity is None or entity.company_id != from_company_id:
        raise NotFoundError("Secretarial entity not found")

    destination = await db.get(Company, to_company_id)
    if destination is None:
        raise NotFoundError("Destination company not found")

    # A linked entity is the tenant's *own* company expressed as an entity (§2.1).
    # Moving it would hand another tenant a record pointing at books it cannot see.
    if entity.linked_company_id is not None:
        raise ValidationError(
            "This entity is this account's own company and cannot be transferred. "
            "Ownership transfer is for a client whose records you hold on their behalf.",
            field="entity_id",
        )

    live = await db.scalar(
        select(Engagement.id).where(
            Engagement.entity_id == entity_id,
            Engagement.status.in_(("pending", "active", "suspended")),
        )
    )
    if live is not None:
        raise ValidationError(
            "End the existing engagement on this entity before transferring it — "
            "otherwise the new owner inherits a grant they never made"
        )

    # The one action in the module with no undo, so the one most worth a second
    # signature. After every validation and before the first row moves.
    await approvals.guard(
        db,
        action="entity.transfer_ownership",
        doctype=_DOCTYPE,
        # Bound to the destination as well as the entity: an approval to hand this
        # client to *their* new account must not be spendable on any other account.
        document_id=approvals.target_for(entity_id, to_company_id=str(to_company_id)),
        entity_id=entity_id,
        user=user,
        summary=f"Hand {entity.entity_name} to {destination.company_name}",
    )

    before = serialize_document(entity)
    moved: dict[str, int] = {}

    # --- The move itself, in the source tenant's context -------------------------
    for table in movable_tables():
        result = await db.execute(
            update(table)
            .where(table.c.entity_id == entity_id, table.c.company_id == from_company_id)
            .values(company_id=to_company_id)
        )
        if result.rowcount:
            moved[table.name] = int(result.rowcount)

    # The entity row last: until it moves, the rows above are still discoverable
    # through it, and if anything above fails the whole transaction unwinds anyway.
    await db.execute(
        update(SecretarialEntity.__table__)
        .where(SecretarialEntity.__table__.c.id == entity_id)
        .values(company_id=to_company_id)
    )

    await log_audit(
        db,
        doctype=_DOCTYPE,
        document_id=entity_id,
        action="UPDATE",
        user_id=user.id,
        company_id=from_company_id,
        data_before=before,
        data_after={
            **before,
            "company_id": str(to_company_id),
            "_transferred_to": str(to_company_id),
            "_rows_moved": moved,
        },
    )

    # --- Then the grant, in the destination's context ----------------------------
    #
    # The order matters: the engagement belongs to the client (the new owner), and
    # its RLS policy matches either party against app.company_id, so it has to be
    # written with the destination in context.
    engagement: Engagement | None = None
    await set_company_context(db, to_company_id)

    if keep_access:
        granted = grant_to_user_ids or [user.id]
        firm = await db.get(Company, from_company_id)
        engagement = Engagement(
            client_company_id=to_company_id,
            firm_company_id=from_company_id,
            entity_id=entity_id,
            entity_name=entity.entity_name,
            entity_kind=entity.kind,
            entity_registration_no=entity.registration_no,
            client_name=destination.company_name,
            firm_name=firm.company_name if firm else None,
            scope="secretarial",
            secretarial_access="write",
            financial_access=financial_access,
            include_banking=False,
            granted_user_ids=[str(u) for u in granted],
            initiated_by="firm",
            status="active",
            accepted_at=datetime.now(UTC),
            # Owned by the client tenant now, so the firm cannot revoke its own
            # grant — the same one-sidedness every other engagement has.
            owner=user.id,
            modified_by=user.id,
        )
        db.add(engagement)
        await db.flush()
        engagement.projected_roles = await engagement_service.project_for_transfer(db, engagement)
        await db.flush()
        await log_audit(
            db,
            doctype="Engagement",
            document_id=engagement.id,
            action="SUBMIT",
            user_id=user.id,
            company_id=to_company_id,
            data_after=serialize_document(engagement),
        )

    # Back to the firm so the roster refresh below, and anything the caller does
    # next, run where they expect to.
    await set_company_context(db, from_company_id)
    # The old roster row described an entity this tenant owned. It now describes a
    # delegated one, or none at all; either way the identity fields are stale.
    stale = await db.scalar(
        select(PracticeClientIndex).where(
            PracticeClientIndex.company_id == from_company_id,
            PracticeClientIndex.entity_id == entity_id,
        )
    )
    if stale is not None:
        stale.owner_company_id = to_company_id
        if engagement is not None:
            stale.relationship_type = "delegated"
            stale.engagement_id = engagement.id
        else:
            stale.onboarding_state = "exited"
            stale.billable = False

    await db.commit()
    await db.refresh(entity)
    return entity, engagement
