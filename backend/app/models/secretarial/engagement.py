"""Cross-tenant delegation: a client grants a firm access to one entity — a Company
Secretary practice, a Chartered Accountant, or both (``scope``, Privacy Phase 5).

Plan §2.2. There is deliberately **no new auth path** here. ``user_roles.company_id``
already lets one user hold roles in several companies, and ``POST /auth/switch-company``
already refuses to issue a token for a company the user holds no role in. An engagement
is the governed record of *why* those role rows exist: activating one projects them into
the client's tenant, ending one deletes them.

Two tenancy notes worth reading before changing anything here:

* ``engagements`` (``secretarial_engagements`` before Phase 5 — migration ``0108``) is
  **bilateral** — both the granting client and the grantee firm must see it — so it does
  not use ``CompanyScopedMixin``. Its RLS policy matches either side (see migration
  ``0094``; carried across the Phase 5 rename automatically, same as any ``RENAME TO``).
* ``practice_client_index`` is owned by the **firm**, and denormalises the display
  fields on purpose: the entity itself may live in another tenant where RLS would hide
  it, so the roster must never need a join to render.
"""

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    Date,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, TIMESTAMP, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CompanyScopedMixin, DocumentMixin

# The CS ladder is read-only at every rung — a CS only ever needs to *read*
# financials to know which filings apply. "ledger_write" is a Privacy Phase 5
# addition, gated (by a DB CHECK constraint, migration 0108) to only be
# selectable on an accounting-scoped or both-scoped grant: a Chartered
# Accountant doing actual bookkeeping needs to write journal entries and
# invoices, which no CS-ladder rung permits or should.
FINANCIAL_ACCESS_LEVELS = ("none", "derived_only", "reports_read", "ledger_read", "ledger_write")

SECRETARIAL_ACCESS_LEVELS = ("read", "write")

# Privacy Phase 5: which professional relationship a grant represents — which
# half (or both) of secretarial_access/financial_access actually apply.
# "secretarial" is every pre-existing engagement (the column defaults to it).
ENGAGEMENT_SCOPES = ("secretarial", "accounting", "both")

ENGAGEMENT_STATUSES = ("pending", "active", "suspended", "ended")

RELATIONSHIPS = ("own", "managed", "delegated")

ONBOARDING_STATES = ("prospect", "onboarding", "active", "dormant", "exited")


class Engagement(Base, DocumentMixin):
    """A client tenant's grant of access over one entity to a practice tenant —
    a Company Secretary practice, a Chartered Accountant, or a firm doing both
    (``scope``).

    Scoped to a single entity, never to a whole tenant: engaging a firm for one
    subsidiary must not expose the rest of the group.
    """

    __tablename__ = "engagements"
    __table_args__ = (
        # One live engagement per (entity, firm). Ended ones stay for the record.
        Index(
            "uq_engagement_active",
            "entity_id",
            "firm_company_id",
            unique=True,
            postgresql_where=text("status IN ('pending', 'active', 'suspended')"),
        ),
        Index("ix_engagements_firm", "firm_company_id", "status"),
        Index("ix_engagements_client", "client_company_id", "status"),
    )

    # The owning tenant — the grantor. Only this side may revoke.
    client_company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("companies.id", ondelete="CASCADE"), nullable=False
    )
    # The practice — the grantee.
    firm_company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("companies.id", ondelete="CASCADE"), nullable=False
    )
    entity_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("secretarial_entities.id", ondelete="CASCADE"),
        nullable=False,
    )

    # Snapshot of the entity's identity, written by the client when the grant is
    # created. The firm cannot SELECT the entity row itself — RLS hides another
    # tenant's data — so without this the roster would have nothing to display.
    # Identity crosses the boundary; the record does not.
    entity_name: Mapped[str] = mapped_column(String(200), nullable=False)
    entity_kind: Mapped[str] = mapped_column(
        String(10), nullable=False, server_default=text("'company'")
    )
    entity_registration_no: Mapped[str | None] = mapped_column(String(21))
    client_name: Mapped[str | None] = mapped_column(String(200))
    firm_name: Mapped[str | None] = mapped_column(String(200))

    # Which professional relationship this is — which of the two access fields
    # below actually get projected as roles (app/services/secretarial/engagement.py
    # :: roles_for()). Defaults to "secretarial": every pre-Phase-5 row was one.
    scope: Mapped[str] = mapped_column(String(20), nullable=False, server_default=text("'secretarial'"))
    secretarial_access: Mapped[str] = mapped_column(
        String(10), nullable=False, server_default=text("'write'")
    )
    financial_access: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=text("'ledger_read'")
    )
    # Bank statements, payment-instrument detail and payroll sit outside the ladder
    # (§2.2.1) — a CS engagement does not imply consent to them.
    include_banking: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )

    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default=text("'pending'"))
    starts_on: Mapped[date | None] = mapped_column(Date)
    ends_on: Mapped[date | None] = mapped_column(Date)
    accepted_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    ended_reason: Mapped[str | None] = mapped_column(Text)
    # Suspension is the middle state the status enum always named but nothing could
    # reach until migration 0109. Cleared on resume, so a row carrying these has
    # either been suspended or is suspended now — never both readings at once.
    suspended_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    suspended_reason: Mapped[str | None] = mapped_column(Text)
    # Which side proposed the relationship. Access still only ever goes live through
    # a client action (see the service's invariant 1) — this records who asked, which
    # is the difference between a practice onboarding a client and a client hiring a
    # practice, and the two read very differently in an audit.
    initiated_by: Mapped[str] = mapped_column(
        String(10), nullable=False, server_default=text("'client'")
    )

    # Users in the firm this grant was projected onto, so revoke removes exactly
    # what activation added — no guessing, no orphaned role rows.
    granted_user_ids: Mapped[list[str] | None] = mapped_column(JSONB)
    # Role names written into the client's tenant on activation: the most this grant gives.
    projected_roles: Mapped[list[str] | None] = mapped_column(JSONB)
    # The firm's level for each granted user, ``{user_id: "view" | "prepare" | "full"}``
    # (docs/USER_AND_ACCESS_MANAGEMENT_PLAN.md §8, migration 0132). Set by the practice from its
    # client assignments; a user not listed is ``full``. Never more than the grant:
    # ``services.secretarial.engagement.roles_for_member``.
    member_levels: Mapped[dict[str, str]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    # The services the client consented to (books / gst / tds / itr / secretarial), and
    # the consent record that says so (docs/CA_CS_ADVISOR_CONSENT_PLAN.md §8.4). Null on
    # grants made before consent records existed, or through a connection code.
    services: Mapped[list[str] | None] = mapped_column(JSONB)
    consent_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    # The 30-day notice before ``ends_on`` goes out once (migration 0124); cleared when the
    # end date changes.
    renewal_notified_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))

    notes: Mapped[str | None] = mapped_column(Text)


INVITATION_SIDES = ("client", "firm")
# refused: the client said no on the consent page (0122). declined: the practice said no (0123).
INVITATION_STATUSES = ("pending", "redeemed", "withdrawn", "expired", "refused", "declined")
# How the invitation travels (docs/CA_CS_ADVISOR_CONSENT_PLAN.md):
#   code             a code passed out of band (the original handshake)
#   practice_request a practice's request emailed to the business owner, who consents
#                    through a link (§6.5); no code exists
#   business_request the business appoints a practice on OptiERP; the owner consents by
#                    link, then the practice accepts (§6.2-6.4, migration 0123)
#   email_invite     the same, for a practice not yet on OptiERP, invited by email (§6.6)
INVITATION_FLOWS = ("code", "practice_request", "business_request", "email_invite")
BUSINESS_FLOWS = ("business_request", "email_invite")
# A business-started request first waits for the owner's consent, then for the practice.
INVITATION_STAGES = ("awaiting_consent", "awaiting_firm")


class EngagementInvitation(Base, DocumentMixin):
    """A proposal for an engagement, redeemable once by the other side.

    This is what makes delegation two-sided. A firm genuinely cannot see a
    prospective client's ``entity_id`` — RLS hides the whole tenant until a grant
    exists — so "the CS firm sets up the client" had no way to be expressed. A code
    passed out of band (email, a phone call) is the only thing that can cross that
    boundary, and it is the same shape the rest of this module already uses for
    directors (``SecretarialPortalToken``).

    Either side may issue:

    * **client-issued** — the client names the entity and the terms up front, so
      redeeming activates immediately. Issuing *is* the consent.
    * **firm-issued** — the firm proposes terms but cannot name an entity; the
      client picks one when redeeming, and redeeming is the consent.

    Both paths therefore keep the service's invariant 1 intact: access only ever
    goes live through an act of the client. What changes is who does the paperwork.

    Like a portal token, only the SHA-256 of the code is stored. Being able to read
    the row confers nothing; finding it requires already holding the secret.
    """

    __tablename__ = "engagement_invitations"
    __table_args__ = (
        Index("uq_engagement_invitation_code", "code_hash", unique=True),
        Index("ix_engagement_invitations_issuer", "issued_by_company_id", "status"),
    )

    issued_by_company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("companies.id", ondelete="CASCADE"), nullable=False
    )
    # Which side issued it, and therefore which side redeems.
    side: Mapped[str] = mapped_column(String(10), nullable=False)
    # Set only on a client-issued invitation; null on a firm's request, because the
    # firm cannot see the client's entities before a grant exists.
    entity_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("secretarial_entities.id", ondelete="CASCADE")
    )
    entity_name: Mapped[str | None] = mapped_column(String(200))
    issued_by_name: Mapped[str | None] = mapped_column(String(200))

    # Proposed terms — copied onto the Engagement on redemption, never re-derived,
    # so what the other side accepted is what they were shown.
    scope: Mapped[str] = mapped_column(String(20), nullable=False, server_default=text("'secretarial'"))
    secretarial_access: Mapped[str] = mapped_column(
        String(10), nullable=False, server_default=text("'write'")
    )
    financial_access: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=text("'ledger_read'")
    )
    include_banking: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )

    # Null for an emailed request (``flow = 'practice_request'``): the link token lives in
    # ``email_action_tokens``. A check constraint keeps it required for codes.
    code_hash: Mapped[str | None] = mapped_column(String(64))
    expires_at: Mapped[datetime] = mapped_column(TIMESTAMP(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default=text("'pending'"))
    redeemed_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    redeemed_by_company_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("companies.id", ondelete="SET NULL")
    )
    engagement_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("engagements.id", ondelete="SET NULL")
    )
    message: Mapped[str | None] = mapped_column(Text)

    # --- emailed requests (migration 0122, docs/CA_CS_ADVISOR_CONSENT_PLAN.md §6.5) ---
    flow: Mapped[str] = mapped_column(String(20), nullable=False, server_default=text("'code'"))
    # What the practice proposed. The client may narrow it; what they consented to is on
    # the consent record and the engagement, so this stays as the original proposal.
    services: Mapped[list[str] | None] = mapped_column(JSONB)
    recipient_email: Mapped[str | None] = mapped_column(String(255))
    # The practice's own name for the business, for its list; never shown to the business.
    client_label: Mapped[str | None] = mapped_column(String(200))
    # ca / cs / ca_cs at the time of issue, so the consent page can name the profession
    # without reading the practice's settings across the tenant boundary.
    issued_by_kind: Mapped[str | None] = mapped_column(String(10))
    consent_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    decided_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    decided_reason: Mapped[str | None] = mapped_column(Text)
    reminded_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))

    # --- business-started requests (migration 0123, plan §6.2-6.6) ---
    # The practice the business chose; its name and kind are copied so the business can show
    # them without reading the practice's tenant.
    addressed_to_company_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("companies.id", ondelete="SET NULL")
    )
    addressed_to_name: Mapped[str | None] = mapped_column(String(200))
    addressed_to_kind: Mapped[str | None] = mapped_column(String(10))
    # A practice not yet on OptiERP, invited by email; addressed_to_* is filled in when it claims.
    invited_email: Mapped[str | None] = mapped_column(String(255))
    invited_name: Mapped[str | None] = mapped_column(String(200))
    stage: Mapped[str | None] = mapped_column(String(20))
    requested_by_name: Mapped[str | None] = mapped_column(String(300))
    # Adds services to this live engagement instead of creating one (migration 0124, plan §6.7).
    amends_engagement_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("engagements.id", ondelete="SET NULL")
    )


TRANSFER_OFFER_STATUSES = ("pending", "accepted", "withdrawn", "expired")


class EntityTransferOffer(Base, DocumentMixin):
    """A firm's offer to hand an entity's records to whichever account accepts the code.

    The consent step that a handover has to have. An earlier design let the firm name a
    destination company and push the records (and an active engagement for its own users)
    straight into it, which meant any tenant could drop data into any other whose id it
    knew. Now nothing moves until the *receiving* account presents the code -- the same
    handshake, and the same storage of only a hash, as ``EngagementInvitation``.

    There is no ``company_id``: the row has two parties. The firm is ``from_company_id``
    until the offer is accepted, the accepting account is ``accepted_by_company_id``
    afterwards, and the table's policy (migration ``0115``) shows it to either -- or to an
    unscoped session, which is how a code is looked up before anyone's tenant is known.
    """

    __tablename__ = "entity_transfer_offers"
    __table_args__ = (
        Index("uq_entity_transfer_offer_code", "code_hash", unique=True),
        # One open offer per entity: two live codes for one set of records would let two
        # accounts each believe they were about to receive it.
        Index(
            "uq_entity_transfer_offer_open",
            "entity_id",
            unique=True,
            postgresql_where=text("status = 'pending'"),
        ),
        Index("ix_entity_transfer_offers_from", "from_company_id", "status"),
    )

    from_company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("companies.id", ondelete="CASCADE"), nullable=False
    )
    from_name: Mapped[str | None] = mapped_column(String(200))
    entity_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("secretarial_entities.id", ondelete="CASCADE"), nullable=False
    )
    entity_name: Mapped[str | None] = mapped_column(String(200))

    # What the firm keeps afterwards. "Nothing" is a legitimate answer -- a client
    # changing advisers is entitled to a clean hand-off.
    keep_access: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    financial_access: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=text("'none'")
    )
    grant_to_user_ids: Mapped[list[str] | None] = mapped_column(JSONB)

    code_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(TIMESTAMP(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default=text("'pending'"))
    accepted_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    accepted_by_company_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("companies.id", ondelete="SET NULL")
    )
    accepted_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    message: Mapped[str | None] = mapped_column(Text)
    # What actually moved, recorded on the offer so "what did we hand over?" has an answer
    # long after the rows have left the firm's tenant.
    result: Mapped[dict | None] = mapped_column(JSONB)


class UserEntityAccess(Base, DocumentMixin, CompanyScopedMixin):
    """Which entities a user may touch *inside one tenant* (plan §8.1).

    Roles are company-scoped, so without this table a grant over one subsidiary
    hands the firm every entity in the client's group — the opposite of what
    ``Engagement`` says it does ("scoped to a single entity, never to a whole
    tenant"). This is the row that makes the scope real.

    The enforcement rule lives in ``services.secretarial.common``: **a user with no
    rows here is unrestricted; a user with any row is confined to those entities.**
    That asymmetry is deliberate — it means every in-house user and every firm
    working its own book behaves exactly as before, and the restriction only exists
    where someone actually created it. An empty allow-list can therefore never
    accidentally lock a tenant out of its own records.

    ``source`` separates the two ways a row appears: ``engagement`` rows are a
    projection of a grant and share its lifecycle exactly (written by
    ``_project_roles``, deleted by ``_clear_roles``); ``manual`` rows are a practice
    assigning its own associates to particular clients, which nothing else
    manages.
    """

    __tablename__ = "user_entity_access"
    __table_args__ = (
        # One row per (user, entity). Re-granting updates rather than duplicating,
        # which is what keeps revocation's DELETE exact.
        Index("uq_user_entity_access", "user_id", "entity_id", unique=True),
        Index("ix_user_entity_access_lookup", "user_id", "company_id"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    entity_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("secretarial_entities.id", ondelete="CASCADE"), nullable=False
    )
    engagement_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("engagements.id", ondelete="CASCADE")
    )
    source: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=text("'engagement'")
    )


ACCESS_SOURCES = ("engagement", "manual")


class PracticeClientIndex(Base, DocumentMixin, CompanyScopedMixin):
    """The practice's operational spine — one row per client the firm works on.

    Plan §2.3. This is not a cache that can be rebuilt from nothing: ``onboarding_state``,
    ``active_from`` and ``active_to`` are *history*, and history cannot be reconstructed
    after the fact. That is why the lifecycle columns ship in Phase 0 rather than
    whenever metering gets built.

    ``company_id`` is the **firm's** tenant. ``owner_company_id`` is whoever owns the
    entity — equal to ``company_id`` for own/managed clients, different for delegated.
    """

    __tablename__ = "secretarial_practice_clients"
    __table_args__ = (
        Index("uq_practice_client_entity", "company_id", "entity_id", unique=True),
        Index("ix_practice_clients_state", "company_id", "onboarding_state"),
        Index("ix_practice_clients_due", "company_id", "next_due_on"),
    )

    entity_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    owner_company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("companies.id", ondelete="CASCADE"), nullable=False
    )
    engagement_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("engagements.id", ondelete="SET NULL")
    )
    relationship_type: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=text("'managed'")
    )

    # Denormalised so the roster renders without touching another tenant's rows.
    entity_name: Mapped[str] = mapped_column(String(200), nullable=False)
    entity_kind: Mapped[str] = mapped_column(String(10), nullable=False, server_default=text("'company'"))
    registration_no: Mapped[str | None] = mapped_column(String(21))

    onboarding_state: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=text("'active'")
    )
    billable: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    active_from: Mapped[date | None] = mapped_column(Date)
    active_to: Mapped[date | None] = mapped_column(Date)
    assigned_to_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )

    # Refreshed by the nightly compliance job and on write (Phase 1).
    next_due_on: Mapped[date | None] = mapped_column(Date)
    overdue_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    open_item_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    last_activity_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    refreshed_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))

    metrics: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
