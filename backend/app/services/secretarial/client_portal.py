"""The read-only client portal.

The gap the teardown names at §18.2: the competitor gives a practice's clients only
email, so "where do we stand on the AGM?" is a phone call, every time, to somebody
who has to go and look. This is the smallest honest answer to that — the client sees
their own calendar, their own documents and who their directors are, and nothing
else.

Three decisions, each one a deliberate refusal to build more:

**No account.** A client contact gets no ``users`` row, no password and no role, and
cannot switch company. Access is a tokenised magic link, scoped to one entity,
expiring — the same machinery and the same reasoning as the director portal (plan
§11): an account is a support and security burden, and a read-only surface needs
nothing an account provides.

**No writes.** There is no mutating path in this module at all. That is what makes
the portal safe to hand out: a client cannot alter a statutory register by accident,
and a firm never has to explain that they did.

**No cross-entity view.** The token carries one ``entity_id``. A client with three
companies gets three links, because a single link that spanned them would need a
notion of "this person's companies" that nothing else in the module has, and
getting it subtly wrong would show one client another's records.

What a portal visit does write is an event row, exactly as a director's does. A
firm asked "did you send it?" can answer "you opened it on the 14th".
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.exceptions import NotFoundError, ValidationError
from app.core.portal import default_expiry, generate_token, record_event
from app.core.security import CurrentUser
from app.models.secretarial import (
    SecretarialAppointment,
    SecretarialClientPortalUser,
    SecretarialComplianceItem,
    SecretarialDocument,
    SecretarialEntity,
    SecretarialFiling,
    SecretarialPerson,
    SecretarialPortalToken,
)
from app.models.secretarial.compliance import CLOSED_STATUSES
from app.services.audit import log_audit, serialize_document
from app.services.secretarial.common import get_entity

_DOCTYPE = "Secretarial Client Portal User"

TARGET_DOCTYPE = "Client Portal User"
PURPOSE = "client_view"

# Shorter than a director's 45 days. A consent link has one job and a deadline; a
# client portal link is a standing door into someone's statutory records, and a
# standing door should expire often enough that a forwarded email stops working.
LINK_TTL_DAYS = 30


async def invite(
    db: AsyncSession,
    user: CurrentUser,
    *,
    entity_id: uuid.UUID,
    email: str,
    full_name: str | None = None,
    role_label: str | None = None,
    notes: str | None = None,
) -> tuple[SecretarialClientPortalUser, str]:
    """Give someone at the client read-only sight of their own records.

    Returns the row and the **raw link**, which exists only here — only its hash is
    stored, so a lost link is re-issued rather than recovered.
    """
    assert user.company_id is not None
    entity = await get_entity(db, entity_id, user.company_id)
    address = (email or "").strip().lower()
    if "@" not in address:
        raise ValidationError("That does not look like an email address", field="email")

    existing = await db.scalar(
        select(SecretarialClientPortalUser).where(
            SecretarialClientPortalUser.entity_id == entity_id,
            SecretarialClientPortalUser.email == address,
        )
    )
    if existing is None:
        existing = SecretarialClientPortalUser(
            company_id=user.company_id,
            entity_id=entity_id,
            email=address,
            owner=user.id,
        )
        db.add(existing)
    existing.full_name = full_name or existing.full_name
    existing.role_label = role_label or existing.role_label
    existing.notes = notes or existing.notes
    existing.is_active = True
    existing.revoked_at = None
    existing.invited_at = datetime.now(UTC)
    existing.modified_by = user.id
    await db.flush()

    link = await issue_link(db, existing, entity=entity)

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
    return existing, link


async def issue_link(
    db: AsyncSession,
    portal_user: SecretarialClientPortalUser,
    *,
    entity: SecretarialEntity | None = None,
) -> str:
    """Mint a fresh link, revoking any earlier one.

    One live link per portal user, so "send me a new link" means the old one stops
    working — which is what somebody forwarding an email to the wrong address
    expects to be able to fix.
    """
    now = datetime.now(UTC)
    old = (
        (
            await db.execute(
                select(SecretarialPortalToken).where(
                    SecretarialPortalToken.purpose == PURPOSE,
                    SecretarialPortalToken.target_doctype == TARGET_DOCTYPE,
                    SecretarialPortalToken.target_id == portal_user.id,
                    SecretarialPortalToken.revoked_at.is_(None),
                )
            )
        )
        .scalars()
        .all()
    )
    for token in old:
        token.revoked_at = now
        token.revoked_reason = "Replaced by a newer link"

    raw, hashed = generate_token()
    db.add(
        SecretarialPortalToken(
            company_id=portal_user.company_id,
            purpose=PURPOSE,
            token_hash=hashed,
            entity_id=portal_user.entity_id,
            target_doctype=TARGET_DOCTYPE,
            target_id=portal_user.id,
            expires_at=default_expiry(LINK_TTL_DAYS),
        )
    )
    await db.flush()
    base = get_settings().public_base_url.rstrip("/")
    return f"{base}/p/v/{raw}"


async def revoke(
    db: AsyncSession, user: CurrentUser, portal_user_id: uuid.UUID
) -> SecretarialClientPortalUser:
    """Take the access back. Immediate: the link stops working on the next click."""
    assert user.company_id is not None
    row = await db.get(SecretarialClientPortalUser, portal_user_id)
    if row is None or row.company_id != user.company_id:
        raise NotFoundError("Portal user not found")
    # Reached through its entity, so entity-level scoping applies here too.
    await get_entity(db, row.entity_id, user.company_id)

    now = datetime.now(UTC)
    row.is_active = False
    row.revoked_at = now
    row.modified_by = user.id
    tokens = (
        (
            await db.execute(
                select(SecretarialPortalToken).where(
                    SecretarialPortalToken.purpose == PURPOSE,
                    SecretarialPortalToken.target_doctype == TARGET_DOCTYPE,
                    SecretarialPortalToken.target_id == row.id,
                    SecretarialPortalToken.revoked_at.is_(None),
                )
            )
        )
        .scalars()
        .all()
    )
    for token in tokens:
        token.revoked_at = now
        token.revoked_reason = "Portal access withdrawn"
    await db.flush()
    await log_audit(
        db,
        doctype=_DOCTYPE,
        document_id=row.id,
        action="CANCEL",
        user_id=user.id,
        company_id=user.company_id,
        data_after=serialize_document(row),
    )
    await db.commit()
    return row


async def list_portal_users(
    db: AsyncSession, company_id: uuid.UUID, *, entity_id: uuid.UUID | None = None
) -> list[SecretarialClientPortalUser]:
    stmt = select(SecretarialClientPortalUser).where(
        SecretarialClientPortalUser.company_id == company_id
    )
    if entity_id:
        stmt = stmt.where(SecretarialClientPortalUser.entity_id == entity_id)
    stmt = stmt.order_by(SecretarialClientPortalUser.email)
    return list((await db.execute(stmt)).scalars().all())


async def resolve_user(
    db: AsyncSession, token: SecretarialPortalToken
) -> SecretarialClientPortalUser:
    """The portal user behind a resolved token, refusing a revoked one.

    The token's own revocation is checked by ``core.portal``; this catches the case
    where the *person* was deactivated without their token being swept, so
    deactivating is sufficient on its own and nobody has to remember both.
    """
    row = await db.get(SecretarialClientPortalUser, token.target_id)
    if row is None or not row.is_active:
        raise NotFoundError("This link is no longer valid.")
    row.last_seen_at = datetime.now(UTC)
    await db.flush()
    return row


# --- What the client actually sees ---------------------------------------------------


async def overview(
    db: AsyncSession, token: SecretarialPortalToken, portal_user: SecretarialClientPortalUser
) -> dict[str, Any]:
    """The landing view: what is coming up, and who the company's officers are.

    Deliberately the same numbers the firm sees on its own calendar, not a softened
    version. A client portal that quietly omitted the overdue row would be worse
    than none — the firm would be trusting a screen that lies to their client.
    """
    entity = await db.get(SecretarialEntity, token.entity_id)
    if entity is None:
        raise NotFoundError("This link is no longer valid.")

    today = date.today()
    horizon = today + timedelta(days=120)

    upcoming = (
        (
            await db.execute(
                select(SecretarialComplianceItem)
                .where(
                    SecretarialComplianceItem.entity_id == entity.id,
                    SecretarialComplianceItem.status.notin_(CLOSED_STATUSES),
                    SecretarialComplianceItem.due_on <= horizon,
                )
                .order_by(SecretarialComplianceItem.due_on)
                .limit(25)
            )
        )
        .scalars()
        .all()
    )
    overdue = sum(1 for i in upcoming if i.due_on < today)

    recent = (
        (
            await db.execute(
                select(SecretarialFiling)
                .where(
                    SecretarialFiling.entity_id == entity.id,
                    SecretarialFiling.filed_on.is_not(None),
                )
                .order_by(SecretarialFiling.filed_on.desc())
                .limit(10)
            )
        )
        .scalars()
        .all()
    )

    officers = (
        await db.execute(
            select(
                SecretarialPerson.full_name,
                SecretarialPerson.din,
                SecretarialAppointment.designation,
                SecretarialAppointment.appointed_on,
            )
            .join(SecretarialAppointment, SecretarialAppointment.person_id == SecretarialPerson.id)
            .where(
                SecretarialAppointment.entity_id == entity.id,
                SecretarialAppointment.ceased_on.is_(None),
            )
            .order_by(SecretarialAppointment.appointed_on)
        )
    ).all()

    document_count = (
        await db.scalar(
            select(func.count())
            .select_from(SecretarialDocument)
            .where(
                SecretarialDocument.entity_id == entity.id,
                SecretarialDocument.status == "issued",
                SecretarialDocument.is_current.is_(True),
            )
        )
    ) or 0

    await record_event(db, token, "client_view", payload={"email": portal_user.email})

    return {
        "entity_name": entity.entity_name,
        "registration_no": entity.registration_no,
        "viewer_name": portal_user.full_name or portal_user.email,
        "upcoming": [
            {
                "title": i.title,
                "form_code": i.form_code,
                "fy": i.fy,
                "due_on": i.due_on,
                "status": i.status,
                "is_overdue": i.due_on < today,
            }
            for i in upcoming
        ],
        "overdue_count": overdue,
        "recent_filings": [
            {"form_code": f.form_code, "fy": f.fy, "srn": f.srn, "filed_on": f.filed_on}
            for f in recent
        ],
        "officers": [
            {
                "name": o.full_name,
                "din": o.din,
                "designation": o.designation,
                "appointed_on": o.appointed_on,
            }
            for o in officers
        ],
        "document_count": int(document_count),
    }


async def documents(
    db: AsyncSession, token: SecretarialPortalToken
) -> list[dict[str, Any]]:
    """Issued documents only.

    A draft on a client's screen is a document they will quote back at you. Only what
    has actually been issued is theirs to see, which is also the distinction the
    watermark exists to make on the page itself.
    """
    rows = (
        (
            await db.execute(
                select(SecretarialDocument)
                .where(
                    SecretarialDocument.entity_id == token.entity_id,
                    SecretarialDocument.status == "issued",
                    SecretarialDocument.is_current.is_(True),
                )
                .order_by(SecretarialDocument.document_date.desc().nullslast())
                .limit(200)
            )
        )
        .scalars()
        .all()
    )
    return [
        {
            "id": d.id,
            "title": d.title,
            "document_type": d.document_type,
            "document_date": d.document_date,
            "version": d.version,
        }
        for d in rows
    ]


async def document_for_download(
    db: AsyncSession, token: SecretarialPortalToken, document_id: uuid.UUID
) -> SecretarialDocument:
    """One document, allow-listed the same way the circulation portal allow-lists
    papers: it must belong to this entity and be issued, or it is simply not found."""
    doc = await db.get(SecretarialDocument, document_id)
    if (
        doc is None
        or doc.entity_id != token.entity_id
        or doc.status != "issued"
        or not doc.is_current
    ):
        raise NotFoundError("That document is not available.")
    await record_event(db, token, "client_document", payload={"document_id": str(document_id)})
    return doc
