"""Engagement invitations — the handshake that makes delegation two-sided.

Read ``services.secretarial.engagement``'s module docstring first; its four
invariants still hold here, and invariant 1 in particular is the reason this
module exists in the shape it does.

**The problem.** A grant is created by the client, over an entity in the client's
tenant. That is correct, and it is also why a CS practice could not start a
relationship: RLS hides the prospective client's tenant completely, so the firm
has no ``entity_id`` to name and no way to discover one. "The CS onboards the
client" — the ordinary case in this market — had no expression in the product.

**The fix.** A code, passed out of band, that the other side redeems. Exactly the
mechanism ``core.portal`` already uses to reach directors who have no login, for
exactly the same reason: it is the only thing that can cross a tenant boundary
before a relationship exists.

Either side may issue one:

* **client-issued** — the client names the entity and the access ladder, hands the
  code to the firm; redeeming activates the grant. Issuing *was* the consent.
* **firm-issued** — the firm proposes terms and sends the code to the client, who
  chooses which entity it applies to. Redeeming *is* the consent.

So access still only ever goes live through an act of the client, unchanged. What
moved is who does the paperwork.

**Why redemption runs unscoped.** The redeemer is authenticated, but in *their own*
tenant — neither side of a pending invitation matches their ``app.company_id``, so
an RLS-scoped session cannot see the row at all. Migration ``0109`` gives the table
the same policy ``0097`` gave portal tokens (scoped session sees its own rows; an
unscoped one may look a row up), and the redeem path deliberately uses an unscoped
session for the lookup, then sets tenant context before writing anything. What
makes that safe is the same thing that makes it safe for portal tokens: only the
SHA-256 of the code is stored, so reading the row confers nothing and finding it
requires already holding the secret.
"""

from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import set_company_context
from app.core.exceptions import NotFoundError, PermissionDeniedError, ValidationError
from app.core.security import CurrentUser
from app.models.core import Company
from app.models.secretarial import Engagement, EngagementInvitation, SecretarialEntity
from app.schemas.secretarial import EngagementInvitationCreate, EngagementRedeemIn
from app.services.audit import log_audit, serialize_document
from app.services.pagination import paginate
from app.services.secretarial import engagement as engagement_service
from app.services.secretarial.common import get_entity

_DOCTYPE = "Engagement Invitation"

DEFAULT_TTL_DAYS = 14

# Unambiguous alphabet: no I/O/0/1, because these codes get read down a phone line
# and typed by someone who did not generate them. 12 characters over 32 symbols is
# 60 bits — with single use, a 14-day expiry and the rate limit on redeem, guessing
# is not a realistic attack, and a code a human can actually relay is worth more
# here than the extra entropy of a URL-safe token nobody can dictate.
_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
_GROUPS = 3
_GROUP_LEN = 4


def generate_code() -> tuple[str, str]:
    """Returns (code to hand over, sha256 to store)."""
    raw = "-".join(
        "".join(secrets.choice(_ALPHABET) for _ in range(_GROUP_LEN)) for _ in range(_GROUPS)
    )
    return raw, hash_code(raw)


def hash_code(raw: str) -> str:
    """Normalised before hashing, so case and stray spaces in a retyped code do not
    turn a correct code into an invalid one."""
    return hashlib.sha256(_normalise(raw).encode("utf-8")).hexdigest()


def _normalise(raw: str) -> str:
    return raw.strip().upper().replace(" ", "")


async def issue(
    db: AsyncSession, payload: EngagementInvitationCreate, user: CurrentUser
) -> tuple[EngagementInvitation, str]:
    """Create an invitation and return it with its one-time code.

    The code is returned **here and nowhere else** — only its hash is stored, so a
    caller that loses it must issue a fresh invitation rather than recover this one.
    """
    assert user.company_id is not None
    if payload.side == "client" and payload.entity_id is None:
        raise ValidationError(
            "Name the entity this invitation covers — a grant is always scoped to one",
            field="entity_id",
        )
    if payload.side == "firm" and payload.entity_id is not None:
        raise ValidationError(
            "A firm cannot name the client's entity; the client chooses it when redeeming",
            field="entity_id",
        )
    engagement_service.check_ledger_write_needs_accounting_scope(
        payload.scope, payload.financial_access
    )

    entity_name = None
    if payload.entity_id is not None:
        entity = await get_entity(db, payload.entity_id, user.company_id)
        entity_name = entity.entity_name

    issuer = await db.get(Company, user.company_id)
    raw, hashed = generate_code()
    invitation = EngagementInvitation(
        issued_by_company_id=user.company_id,
        issued_by_name=issuer.company_name if issuer else None,
        side=payload.side,
        entity_id=payload.entity_id,
        entity_name=entity_name,
        scope=payload.scope,
        secretarial_access=payload.secretarial_access,
        financial_access=payload.financial_access,
        include_banking=payload.include_banking,
        code_hash=hashed,
        expires_at=datetime.now(UTC) + timedelta(days=payload.expires_in_days or DEFAULT_TTL_DAYS),
        status="pending",
        message=payload.message,
        owner=user.id,
        modified_by=user.id,
    )
    db.add(invitation)
    await db.flush()
    await log_audit(
        db,
        doctype=_DOCTYPE,
        document_id=invitation.id,
        action="INSERT",
        user_id=user.id,
        company_id=user.company_id,
        data_after=serialize_document(invitation),
    )
    await db.commit()
    return invitation, raw


async def resolve(db: AsyncSession, code: str) -> EngagementInvitation:
    """Find a live invitation by its code. Runs before tenant context is set.

    Every failure reads the same way on purpose — whether a code never existed, was
    already used, or merely expired is not something a guesser should learn.
    """
    if not code or len(code) > 64:
        raise NotFoundError("That invitation code is not valid.")
    invitation = await db.scalar(
        select(EngagementInvitation).where(EngagementInvitation.code_hash == hash_code(code))
    )
    if invitation is None or invitation.status != "pending":
        raise NotFoundError("That invitation code is not valid.")
    if invitation.expires_at <= datetime.now(UTC):
        raise NotFoundError("That invitation code is not valid.")
    return invitation


async def redeem(
    db: AsyncSession, payload: EngagementRedeemIn, user: CurrentUser
) -> Engagement:
    """Accept an invitation, creating the engagement and activating it in one step.

    ``db`` must be an **unscoped** session (``get_db``, not ``get_tenant_db``) — see
    the module docstring. Tenant context is set here, once the row is in hand and
    the redeemer's side is known.
    """
    assert user.company_id is not None
    invitation = await resolve(db, payload.code)
    return await redeem_invitation(
        db, invitation, entity_id=payload.entity_id, grant_to_user_ids=list(payload.grant_to_user_ids), user=user
    )


async def redeem_invitation(
    db: AsyncSession,
    invitation: EngagementInvitation,
    *,
    entity_id: uuid.UUID | None,
    grant_to_user_ids: list[uuid.UUID],
    user: CurrentUser,
    terms: dict | None = None,
    services: list[str] | None = None,
    commit: bool = True,
) -> Engagement:
    """Activate a live invitation the caller already holds: the shared core of redeeming a
    code and of a business owner consenting through an emailed link
    (``services.practice.access_requests``).

    ``terms`` narrows what goes live (the owner may untick services on the consent page);
    without it the invitation's own terms apply. ``commit=False`` leaves the transaction
    open, still scoped to the client, so the caller can write the consent record in the
    same unit of work.
    """
    assert user.company_id is not None
    if invitation.issued_by_company_id == user.company_id:
        raise ValidationError("You cannot redeem your own invitation")

    if invitation.side == "client":
        # The client issued it, so the redeemer is the firm and the grant already
        # names everything it needs.
        client_company_id = invitation.issued_by_company_id
        firm_company_id = user.company_id
        entity_id = invitation.entity_id
    else:
        # The firm asked; the redeemer is the client and picks the entity now.
        client_company_id = user.company_id
        firm_company_id = invitation.issued_by_company_id
        if entity_id is None:
            raise ValidationError(
                "Choose which entity this firm should have access to", field="entity_id"
            )

    assert entity_id is not None

    # Claim the invitation while the session is still unscoped, BEFORE switching to the
    # client's tenant. The order matters and is invisible without RLS: the invitation's
    # policy shows a row to its issuer, its redeemer, or an unscoped session. A
    # firm-issued invitation has no redeemer until this line, so once the session is
    # scoped to the client it cannot see -- and therefore cannot update -- the very row
    # being redeemed (StaleDataError: 0 rows matched). Setting the redeemer first makes
    # it visible to the side that is about to work on it.
    invitation.status = "redeemed"
    invitation.redeemed_at = datetime.now(UTC)
    invitation.redeemed_by_company_id = user.company_id
    invitation.modified_by = user.id
    await db.flush()

    # From here on everything is written in the *client's* tenant, because that is
    # who owns both the entity and the grant over it (plan §2.1).
    await set_company_context(db, client_company_id)
    # Confirms the entity exists and belongs to the client tenant. On a firm-issued
    # invitation this is the first time anyone has checked the id the client just
    # supplied; on a client-issued one it re-checks an id that could have been
    # deleted between issuing and redeeming.
    #
    # Deliberately NOT ``get_entity``: that applies the *redeemer's* entity confinement, and a
    # firm that already holds a grant on one of this client's entities is confined to exactly
    # that one -- so a second grant from the same client (another subsidiary, say) could never
    # be accepted, and read as "entity not found". This is an existence-and-ownership check on
    # an id the client vetted, not the redeemer asking to open the record.
    entity = await db.get(SecretarialEntity, entity_id)
    if entity is None or entity.company_id != client_company_id:
        raise NotFoundError("Secretarial entity not found")

    existing = await db.scalar(
        select(Engagement.id).where(
            Engagement.entity_id == entity_id,
            Engagement.firm_company_id == firm_company_id,
            Engagement.status.in_(("pending", "active", "suspended")),
        )
    )
    if existing:
        raise ValidationError("This firm already has a live engagement for this entity")

    # Who at the firm gets in. Nobody is asked to know a user id: when none are named, access
    # goes to the person the relationship is actually between -- the firm user redeeming a
    # client's invitation, or the firm user who issued the request the client is accepting. (A
    # business owner accepting a firm's request cannot be expected to name the firm's staff.)
    grantees = list(grant_to_user_ids)
    if not grantees:
        if invitation.side == "client":
            grantees = [user.id]
        elif invitation.owner is not None:
            grantees = [invitation.owner]

    engagement = await engagement_service.create_from_invitation(
        db,
        invitation=invitation,
        entity=entity,
        client_company_id=client_company_id,
        firm_company_id=firm_company_id,
        grant_to_user_ids=grantees,
        user=user,
        terms=terms,
        services=services,
    )

    invitation.engagement_id = engagement.id
    await db.flush()
    await log_audit(
        db,
        doctype=_DOCTYPE,
        document_id=invitation.id,
        action="SUBMIT",
        user_id=user.id,
        company_id=user.company_id,
        data_after=serialize_document(invitation),
    )
    if commit:
        await db.commit()
    return engagement


async def withdraw(
    db: AsyncSession, invitation_id: uuid.UUID, user: CurrentUser
) -> EngagementInvitation:
    """Cancel an invitation that has not been redeemed. Issuer only."""
    assert user.company_id is not None
    invitation = await db.get(EngagementInvitation, invitation_id)
    if invitation is None:
        raise NotFoundError("Invitation not found")
    if invitation.issued_by_company_id != user.company_id:
        raise PermissionDeniedError("Only the company that issued this invitation can withdraw it")
    if invitation.status != "pending":
        raise ValidationError(f"This invitation is already {invitation.status}")

    before = serialize_document(invitation)
    invitation.status = "withdrawn"
    invitation.modified_by = user.id
    await db.flush()
    await log_audit(
        db,
        doctype=_DOCTYPE,
        document_id=invitation.id,
        action="CANCEL",
        user_id=user.id,
        company_id=user.company_id,
        data_before=before,
        data_after=serialize_document(invitation),
    )
    await db.commit()
    return invitation


async def list_invitations(
    db: AsyncSession,
    company_id: uuid.UUID,
    *,
    status: str | None = None,
    page: int = 1,
    page_size: int = 50,
) -> tuple[list[EngagementInvitation], int]:
    """Invitations this tenant issued, or redeemed. Never anyone else's pending codes."""
    stmt = select(EngagementInvitation).where(
        or_(
            EngagementInvitation.issued_by_company_id == company_id,
            EngagementInvitation.redeemed_by_company_id == company_id,
        )
    )
    if status:
        stmt = stmt.where(EngagementInvitation.status == status)
    return await paginate(db, stmt.order_by(EngagementInvitation.creation.desc()), page, page_size)
