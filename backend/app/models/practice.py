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
from datetime import date

from sqlalchemy import Date, ForeignKey, String, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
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


class PracticeClientMember(Base, DocumentMixin, CompanyScopedMixin):
    """A practice staff member assigned to work on a client (section 12.3)."""

    __tablename__ = "practice_client_members"
    __table_args__ = (UniqueConstraint("practice_client_id", "user_id", name="uq_practice_client_member"),)

    practice_client_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("practice_clients.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )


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
