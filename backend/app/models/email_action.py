"""Single-purpose links and codes we email to people (migration 0122).

The first purpose is a business owner's consent to a practice's access
(docs/CA_CS_ADVISOR_CONSENT_PLAN.md §6.3). Later ones (email verification, password reset,
team invitations) reuse the same table, which is why it is generic.

The same shape as ``SecretarialPortalToken``, for the same reasons:

* only the SHA-256 of the secret is stored, so reading a row confers nothing;
* the row has to be found **before** anyone knows whose tenant is involved, so the lookup
  runs on an unscoped session (the RLS policy allows that, and a scoped session sees only
  its own company's rows);
* every open and every decision is appended to ``email_action_events``. That trail matters
  in a dispute ("the owner opened it twice and consented on the second visit").

Unlike a portal token, a token here grants nothing by itself. The decision also needs the
recipient's own signed-in session, so a forwarded email is useless to anyone else.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB, TIMESTAMP, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base

TOKEN_PURPOSES = (
    "advisor_consent", "practice_invite",
    # Phase 4 (migration 0125)
    "advisor_consent_otp", "verify_email", "reset_password", "team_invite",
)


class EmailActionToken(Base):
    __tablename__ = "email_action_tokens"
    __table_args__ = (
        Index("uq_email_action_token_hash", "token_hash", unique=True),
        Index("ix_email_action_tokens_subject", "subject_id", "purpose"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    creation: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), nullable=False, server_default=text("now()")
    )
    # The company that caused the email (the practice, for a consent request). Lets a
    # scoped session see its own tokens and nobody else's.
    company_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("companies.id", ondelete="CASCADE")
    )
    purpose: Mapped[str] = mapped_column(String(40), nullable=False)
    # What the link acts on: an engagement invitation, for a consent request.
    subject_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    recipient_email: Mapped[str] = mapped_column(String(255), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(TIMESTAMP(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    # Wrong tries of a one-time code (migration 0125). A link has no use for it.
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))


class EmailActionEvent(Base):
    """Append-only: every resolve, view, decision and refusal against a token."""

    __tablename__ = "email_action_events"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    creation: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), nullable=False, server_default=text("now()")
    )
    company_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("companies.id", ondelete="CASCADE")
    )
    token_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("email_action_tokens.id", ondelete="CASCADE"), nullable=False, index=True
    )
    event: Mapped[str] = mapped_column(String(40), nullable=False)
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    ip_address: Mapped[str | None] = mapped_column(String(64))
    user_agent: Mapped[str | None] = mapped_column(Text)
    payload: Mapped[dict | None] = mapped_column(JSONB)
