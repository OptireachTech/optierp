"""Reminders and notifications (docs/REMINDERS_AND_NOTIFICATIONS_PLAN.md §8.5, migration 0154).

The notification rows themselves live in ``app.models.mobile.Notification`` (one live row per
person, type and record). These tables hold what decides and records the sending:

* ``reminder_preferences`` and ``reminder_user_settings`` belong to a **person**, like phone
  registrations: no row-level security, every read filters by the user. A preference row with no
  company is the person's choice for all their companies; with a company it overrides that one.
* ``reminder_company_settings``, ``reminder_deliveries``, ``statutory_filing_marks`` and
  ``reminder_channel_usage`` belong to a **company** (company isolation, forced).
* ``reminder_mutes`` is personal but names the company it applies in.
* ``whatsapp_consents`` holds who agreed to WhatsApp messages and who said STOP. WhatsApp is switched
  off during development; the table is ready so switching it on is setup, not a redesign (§8.10).
"""

from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import Boolean, Date, ForeignKey, Index, Integer, String, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB, TIMESTAMP, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CompanyScopedMixin, DocumentMixin


class _Plain:
    """id + timestamps for the personal tables (no owner / docstatus: nobody but the person edits them)."""

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    creation: Mapped[datetime] = mapped_column(TIMESTAMP(timezone=True), nullable=False, server_default=text("now()"))
    modified: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), nullable=False, server_default=text("now()"), onupdate=text("now()")
    )


class ReminderPreference(Base, _Plain):
    """One person's choice for one reminder type. Every value may be null, meaning "as the level
    below": this company → all my companies → the role default."""

    __tablename__ = "reminder_preferences"
    __table_args__ = (
        Index("uq_reminder_pref_all", "user_id", "type_key", unique=True, postgresql_where=text("company_id IS NULL")),
        Index(
            "uq_reminder_pref_company", "user_id", "company_id", "type_key", unique=True,
            postgresql_where=text("company_id IS NOT NULL"),
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    company_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("companies.id", ondelete="CASCADE")
    )
    type_key: Mapped[str] = mapped_column(String(60), nullable=False)
    enabled: Mapped[bool | None] = mapped_column(Boolean)
    channels: Mapped[dict | None] = mapped_column(JSONB)  # {"email": "digest", "whatsapp": "off"}
    scope: Mapped[str | None] = mapped_column(String(10))  # mine | all
    before_days: Mapped[list | None] = mapped_column(JSONB)
    after_days: Mapped[list | None] = mapped_column(JSONB)
    repeat_every_days: Mapped[int | None] = mapped_column(Integer)


class ReminderUserSettings(Base, _Plain):
    """One person's general settings, and the WhatsApp number waiting to be confirmed."""

    __tablename__ = "reminder_user_settings"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    paused_until: Mapped[date | None] = mapped_column(Date)
    digest_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    digest_time: Mapped[str] = mapped_column(String(5), nullable=False, server_default=text("'09:00'"))
    quiet_from: Mapped[str] = mapped_column(String(5), nullable=False, server_default=text("'21:00'"))
    quiet_to: Mapped[str] = mapped_column(String(5), nullable=False, server_default=text("'08:00'"))
    lock_screen_details: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    last_digest_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    whatsapp_opt_in: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    pending_mobile: Mapped[str | None] = mapped_column(String(20))
    mobile_code_hash: Mapped[str | None] = mapped_column(String(128))
    mobile_code_expires_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    mobile_code_attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))


class ReminderCompanySettings(Base, DocumentMixin, CompanyScopedMixin):
    """Company rules (§7.5): compulsory types per role, the client document-request schedule, and
    (phase 2) customer payment reminders."""

    __tablename__ = "reminder_company_settings"
    __table_args__ = (UniqueConstraint("company_id", name="uq_reminder_company_settings"),)

    compulsory: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    request_schedule: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    customer_reminders: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))


class ReminderDelivery(Base, CompanyScopedMixin):
    """Every send attempt, and the guard that one stage never goes twice to one person on one channel."""

    __tablename__ = "reminder_deliveries"
    __table_args__ = (
        UniqueConstraint(
            "company_id", "type_key", "record_key", "stage", "recipient", "channel", name="uq_reminder_delivery"
        ),
        Index("ix_reminder_deliveries_company_created", "company_id", "creation"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    creation: Mapped[datetime] = mapped_column(TIMESTAMP(timezone=True), nullable=False, server_default=text("now()"))
    sent_on: Mapped[date] = mapped_column(Date, nullable=False)
    type_key: Mapped[str] = mapped_column(String(60), nullable=False)
    record_key: Mapped[str] = mapped_column(String(200), nullable=False)
    stage: Mapped[str] = mapped_column(String(40), nullable=False)
    # "user:<uuid>" for a person, "email:<address>" for an outsider, "nobody" when no one could be told.
    recipient: Mapped[str] = mapped_column(String(200), nullable=False)
    recipient_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    channel: Mapped[str] = mapped_column(String(20), nullable=False)  # in_app | email | whatsapp | push
    # sent | failed | skipped | digest (waits for the daily summary) | nobody
    status: Mapped[str] = mapped_column(String(12), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text)
    notification_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    email_log_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    # WhatsApp-ready (§8.5): filled by the provider adapter and its status webhook once switched on.
    provider_message_id: Mapped[str | None] = mapped_column(String(120))
    delivered_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    read_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    cost_category: Mapped[str | None] = mapped_column(String(20))


class ReminderMute(Base, _Plain):
    """"Stop reminding me about this record" (mute) or "remind me later" (snooze)."""

    __tablename__ = "reminder_mutes"
    __table_args__ = (Index("ix_reminder_mutes_user", "user_id", "company_id"),)

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("companies.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(10), nullable=False)  # mute | snooze
    type_key: Mapped[str | None] = mapped_column(String(60))  # null: every type about this record
    record_key: Mapped[str] = mapped_column(String(200), nullable=False)
    until: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))  # null: for good
    label: Mapped[str | None] = mapped_column(String(200))
    notification_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))


class StatutoryFilingMark(Base, DocumentMixin, CompanyScopedMixin):
    """"This return is filed" for a GST or TDS return filed on a government portal (§8.8)."""

    __tablename__ = "statutory_filing_marks"
    __table_args__ = (UniqueConstraint("company_id", "obligation_key", name="uq_statutory_filing_mark"),)

    obligation_key: Mapped[str] = mapped_column(String(40), nullable=False)  # e.g. GSTR3B:2026-11
    filed_on: Mapped[date] = mapped_column(Date, nullable=False)
    reference: Mapped[str | None] = mapped_column(String(80))  # ARN / acknowledgement


class ReminderChannelUsage(Base, CompanyScopedMixin):
    """Paid messages per company, channel and month, against the company's cap (WhatsApp)."""

    __tablename__ = "reminder_channel_usage"
    __table_args__ = (UniqueConstraint("company_id", "channel", "month", name="uq_reminder_channel_usage"),)

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    channel: Mapped[str] = mapped_column(String(20), nullable=False)
    month: Mapped[str] = mapped_column(String(7), nullable=False)  # YYYY-MM
    sent: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    cap: Mapped[int | None] = mapped_column(Integer)
    warned_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))


class WhatsappConsent(Base, _Plain):
    """Who agreed to WhatsApp messages, how, and who said STOP. ``company_id`` is empty for a
    team member's own number (it follows the person), set for a customer or client contact."""

    __tablename__ = "whatsapp_consents"
    __table_args__ = (Index("ix_whatsapp_consents_number", "number"),)

    company_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("companies.id", ondelete="CASCADE")
    )
    number: Mapped[str] = mapped_column(String(20), nullable=False)  # E.164, e.g. +919812345678
    subject_kind: Mapped[str] = mapped_column(String(20), nullable=False)  # user | customer | client_contact
    subject_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    opted_in_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    how: Mapped[str | None] = mapped_column(String(40))  # app | form | signed_letter | reply
    opted_out_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
