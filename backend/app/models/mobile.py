"""Mobile app support: registered devices (push) and the in-app notification feed."""

import uuid
from datetime import date, datetime

from sqlalchemy import Date, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB, TIMESTAMP, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CompanyScopedMixin, DocumentMixin


class DeviceToken(Base):
    """A phone that can be pushed to. Belongs to a person, not a company (like a refresh token):
    which company a push is about is decided when it is sent, from the notification."""

    __tablename__ = "device_tokens"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    creation: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), nullable=False, server_default=text("now()")
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    token: Mapped[str] = mapped_column(String(500), nullable=False, unique=True)  # FCM / APNs token
    platform: Mapped[str] = mapped_column(String(10), nullable=False)  # android | ios
    device_id: Mapped[str | None] = mapped_column(String(100))
    app_version: Mapped[str | None] = mapped_column(String(40))
    last_seen_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), nullable=False, server_default=text("now()")
    )


class Notification(Base, DocumentMixin, CompanyScopedMixin):
    """One alert for one person in one company: the in-app list, and what a push repeats.

    Reminders keep **one live row per person, type and record** (``record_key``; the partial unique
    index ``uq_notifications_live``): a later stage rewrites the row, moves it to the top
    (``updated_at``) and makes it unread again instead of adding another
    (docs/REMINDERS_AND_NOTIFICATIONS_PLAN.md §8.2). Rows without a ``record_key`` are one-off alerts.
    """

    __tablename__ = "notifications"
    __table_args__ = (
        Index("ix_notifications_user_unread", "company_id", "user_id", "read_at"),
        Index("ix_notifications_user_updated", "user_id", "updated_at"),
        Index(
            "uq_notifications_live", "company_id", "user_id", "kind", "record_key", unique=True,
            postgresql_where=text("record_key IS NOT NULL"),
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(60), nullable=False)  # the reminder type key
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    body: Mapped[str | None] = mapped_column(Text)
    reference_doctype: Mapped[str | None] = mapped_column(String(100))
    reference_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    data: Mapped[dict | None] = mapped_column(JSONB)
    read_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    pushed_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    # Migration 0154 (reminders).
    category: Mapped[str | None] = mapped_column(String(20))
    priority: Mapped[str] = mapped_column(String(10), nullable=False, server_default=text("'normal'"))
    link: Mapped[dict | None] = mapped_column(JSONB)  # {screen, id, company_id, web_path}
    actions: Mapped[list | None] = mapped_column(JSONB)
    record_key: Mapped[str | None] = mapped_column(String(200))
    group_count: Mapped[int | None] = mapped_column(Integer)
    due_on: Mapped[date | None] = mapped_column(Date)
    stage: Mapped[str | None] = mapped_column(String(40))
    why: Mapped[str | None] = mapped_column(Text)
    resolved_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    resolved_reason: Mapped[str | None] = mapped_column(String(200))
    snoozed_until: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    # How this row reaches the person by email: instant (already sent), digest (goes in the daily
    # summary while still unread and open) or off.
    email_mode: Mapped[str | None] = mapped_column(String(10))
    updated_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), nullable=False, server_default=text("now()")
    )
