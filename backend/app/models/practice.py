"""Practice workspace (CA/CS client onboarding POC — docs/CA_CS_CLIENT_ONBOARDING_PLAN.md §11).

All three tables live in the **firm's** tenant. A practice client is the one record that
ties together what a firm holds for a client, wherever it lives:

* ``books_company_id`` — the client's own Company (a separate tenant) for books, GST, TDS
  and income tax. The firm user who created it holds System Manager there.
* ``secretarial_entity_id`` — a *managed* secretarial entity, which lives in the firm's
  tenant (the secretarial module's existing practice model).

Checklist definitions are code (``services/practice/checklist.py``); only the manual
answers are stored. Tie-out results are stored whole, so the checklist and the screen show
exactly what was compared.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import CheckConstraint, Date, ForeignKey, String, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB, TIMESTAMP, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CompanyScopedMixin, DocumentMixin

CONSTITUTIONS = ("individual", "huf", "proprietorship", "partnership", "llp", "company", "trust", "other")
SERVICES = ("books", "gst", "tds", "itr", "secretarial")
CLIENT_STATUSES = ("onboarding", "live", "archived")
# managed: the practice holds the records · connected: an OptiERP business granted the
# practice access (engagement_id) · self: a business's own row (its Getting started list).
RELATIONSHIPS = ("managed", "connected", "self")
CHECK_STATUSES = ("pass", "fail", "na")


class PracticeClient(Base, DocumentMixin, CompanyScopedMixin):
    __tablename__ = "practice_clients"
    __table_args__ = (UniqueConstraint("company_id", "client_name", name="uq_practice_client_name"),)

    client_name: Mapped[str] = mapped_column(String(200), nullable=False)
    constitution: Mapped[str] = mapped_column(String(30), nullable=False, server_default=text("'company'"))
    pan: Mapped[str | None] = mapped_column(String(10))
    gstin: Mapped[str | None] = mapped_column(String(15))
    cin: Mapped[str | None] = mapped_column(String(21))
    services: Mapped[list[str]] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    books_company_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("companies.id", ondelete="SET NULL")
    )
    secretarial_entity_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("secretarial_entities.id", ondelete="SET NULL")
    )
    source_system: Mapped[str | None] = mapped_column(String(40))
    cut_off_date: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default=text("'onboarding'"))
    notes: Mapped[str | None] = mapped_column(Text)
    relationship: Mapped[str] = mapped_column(String(20), nullable=False, server_default=text("'managed'"))
    engagement_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("engagements.id", ondelete="SET NULL"), index=True
    )
    # Snapshot from the last checklist read, so the client list needs no cross-tenant probes.
    progress_done: Mapped[int] = mapped_column(nullable=False, server_default=text("0"))
    progress_total: Mapped[int] = mapped_column(nullable=False, server_default=text("0"))


ACCESS_LEVELS = ("view", "prepare", "full")


class PracticeClientMember(Base, DocumentMixin, CompanyScopedMixin):
    """A practice staff member assigned to work on a client (section 12.3), at a level
    (docs/USER_AND_ACCESS_MANAGEMENT_PLAN.md §8, migration 0132): ``view``, ``prepare`` or
    ``full``. What each level projects is in ``services/practice/assignments.py``."""

    __tablename__ = "practice_client_members"
    __table_args__ = (
        UniqueConstraint("practice_client_id", "user_id", name="uq_practice_client_member"),
        CheckConstraint("access_level IN ('view', 'prepare', 'full')", name="ck_practice_client_member_level"),
    )

    practice_client_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("practice_clients.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    access_level: Mapped[str] = mapped_column(String(10), nullable=False, server_default=text("'full'"))


class PracticeChecklistResult(Base, DocumentMixin, CompanyScopedMixin):
    """A manual answer to one checklist item. Probe-backed items are never stored."""

    __tablename__ = "practice_checklist_results"
    __table_args__ = (
        UniqueConstraint("practice_client_id", "item_key", name="uq_practice_checklist_item"),
    )

    practice_client_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("practice_clients.id", ondelete="CASCADE"), nullable=False, index=True
    )
    item_key: Mapped[str] = mapped_column(String(80), nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False)
    note: Mapped[str | None] = mapped_column(Text)


class AdvisorConsent(Base, DocumentMixin):
    """A business owner's consent to a practice's access: the record of what was agreed.

    docs/CA_CS_ADVISOR_CONSENT_PLAN.md §8.4. One row says exactly what was agreed, by whom,
    when and how: the terms version and the SHA-256 of the exact text on the screen.

    **Immutable.** A trigger (migration 0122) refuses any UPDATE except the three closing
    fields: ``superseded_by``, ``withdrawn_at`` and ``withdrawn_reason``. A change of terms
    is a new consent, never an edit of the old one.

    It belongs to both parties: the client (who gave it) and the practice (who relies on
    it). Like ``Engagement`` it has no single ``company_id``. The RLS policy shows it to
    either side.
    """

    __tablename__ = "advisor_consents"
    __table_args__ = (UniqueConstraint("reference", name="uq_advisor_consent_reference"),)

    reference: Mapped[str] = mapped_column(String(30), nullable=False)
    client_company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # Empty only while an invited practice has not yet signed up (``invited_email``); filled in
    # once when it claims the invitation (the trigger allows that one change).
    firm_company_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("companies.id", ondelete="CASCADE"), index=True
    )
    invited_email: Mapped[str | None] = mapped_column(String(255))
    entity_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    client_name: Mapped[str] = mapped_column(String(200), nullable=False)
    firm_name: Mapped[str] = mapped_column(String(200), nullable=False)

    consented_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    consented_by_name: Mapped[str] = mapped_column(String(300), nullable=False)
    consented_by_email: Mapped[str] = mapped_column(String(255), nullable=False)
    declared_authority: Mapped[bool] = mapped_column(nullable=False)
    agreed_terms: Mapped[bool] = mapped_column(nullable=False)

    services: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    scope: Mapped[str] = mapped_column(String(20), nullable=False)
    secretarial_access: Mapped[str] = mapped_column(String(10), nullable=False)
    financial_access: Mapped[str] = mapped_column(String(20), nullable=False)
    include_banking: Mapped[bool] = mapped_column(nullable=False)
    starts_on: Mapped[date | None] = mapped_column(Date)
    ends_on: Mapped[date | None] = mapped_column(Date)

    terms_version: Mapped[str] = mapped_column(String(20), nullable=False)
    terms_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    rendered_text: Mapped[str] = mapped_column(Text, nullable=False)
    rendered_sha256: Mapped[str] = mapped_column(String(64), nullable=False)

    method: Mapped[str] = mapped_column(String(20), nullable=False)
    consented_at: Mapped[datetime] = mapped_column(TIMESTAMP(timezone=True), nullable=False)
    ip_address: Mapped[str | None] = mapped_column(String(64))
    user_agent: Mapped[str | None] = mapped_column(Text)

    invitation_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    engagement_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), index=True)

    superseded_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    withdrawn_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    withdrawn_reason: Mapped[str | None] = mapped_column(Text)


PRACTICE_KINDS = ("ca", "cs", "ca_cs")


class PracticeProfile(Base, DocumentMixin, CompanyScopedMixin):
    """What a practice publishes to businesses on OptiERP (docs/CA_CS_ADVISOR_CONSENT_PLAN.md §6.1).

    Factual fields only. ICAI does not allow ratings, reviews, testimonials or fees on a
    listing, and ICSI does not allow a CS firm to be listed at all (2023 guidelines, para
    6.4(v)); the ``listed`` check in migration 0123 enforces the second. A listed practice
    appears in a business's list only after a platform admin has checked its identifiers
    (``verified_at``); changing an identifier clears the verification.
    """

    __tablename__ = "practice_profiles"
    __table_args__ = (UniqueConstraint("company_id", name="uq_practice_profile_company"),)

    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    display_name: Mapped[str] = mapped_column(String(200), nullable=False)
    city: Mapped[str | None] = mapped_column(String(100))
    state: Mapped[str | None] = mapped_column(String(100))
    icai_frn: Mapped[str | None] = mapped_column(String(20), index=True)
    icai_membership_no: Mapped[str | None] = mapped_column(String(20), index=True)
    icsi_membership_no: Mapped[str | None] = mapped_column(String(20), index=True)
    icsi_cop_no: Mapped[str | None] = mapped_column(String(20), index=True)
    services_offered: Mapped[list[str]] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    accepting_clients: Mapped[bool] = mapped_column(nullable=False, server_default=text("true"))
    listed: Mapped[bool] = mapped_column(nullable=False, server_default=text("false"))
    verified_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    verified_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    # Paused by a platform admin after abuse reports (migration 0125): not listed, not found,
    # and no new requests until lifted.
    suspended_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    suspended_reason: Mapped[str | None] = mapped_column(Text)
    suspended_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )


class AdvisorAbuseReport(Base):
    """"I was not expecting this request", sent from a consent link (migration 0125).

    Global and read only on an unscoped session: by the public report route and by the
    platform admin. The reported practice never learns who reported it.
    """

    __tablename__ = "advisor_abuse_reports"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    creation: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), nullable=False, server_default=text("now()")
    )
    invitation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("engagement_invitations.id", ondelete="SET NULL")
    )
    token_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("email_action_tokens.id", ondelete="SET NULL")
    )
    firm_company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("companies.id", ondelete="CASCADE"), nullable=False
    )
    firm_name: Mapped[str] = mapped_column(String(200), nullable=False)
    reporter_email: Mapped[str] = mapped_column(String(255), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text)
    ip_address: Mapped[str | None] = mapped_column(String(64))
    user_agent: Mapped[str | None] = mapped_column(Text)
    resolved_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    resolved_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    resolution: Mapped[str | None] = mapped_column(String(20))
    resolution_note: Mapped[str | None] = mapped_column(Text)


class PracticeTieOut(Base, DocumentMixin, CompanyScopedMixin):
    """One comparison of a source trial balance against the client's books."""

    __tablename__ = "practice_tie_outs"

    practice_client_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("practice_clients.id", ondelete="CASCADE"), nullable=False, index=True
    )
    as_of_date: Mapped[date] = mapped_column(Date, nullable=False)
    file_name: Mapped[str | None] = mapped_column(String(255))
    summary: Mapped[dict] = mapped_column(JSONB, nullable=False)
    rows: Mapped[list[dict]] = mapped_column(JSONB, nullable=False)
