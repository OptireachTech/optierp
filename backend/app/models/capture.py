"""Document capture inbox and the business contacts it can save into.

docs/DOCUMENT_CAPTURE_AND_EXTRACTION_PLAN.md section 4.2, in the lighter shape the mobile app
needs: one ``document_captures`` row per upload, run by a background job, reviewed by a person,
and only then turned into a draft document or a contact. ``business_contacts`` holds the cards
that belong to no customer or supplier (a lead, or someone who is neither yet): ``contacts``
only exist under a party.
"""

import uuid
from datetime import date, datetime

from sqlalchemy import Date, ForeignKey, Index, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB, TIMESTAMP, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CompanyScopedMixin, DocumentMixin

CAPTURE_KINDS = ("card", "purchase_invoice", "sales_invoice")
CAPTURE_STATUSES = ("uploaded", "processing", "ready", "failed", "approved", "rejected")
CONTACT_KINDS = ("lead", "other")


class DocumentCapture(Base, DocumentMixin, CompanyScopedMixin):
    """``owner`` is who uploaded it and ``creation`` when. ``extracted`` is
    ``{"fields": {name: {value, confidence, ...}}, "lines": [...], "warnings": [...]}``; it holds
    the contents of the document, so it is never logged."""

    __tablename__ = "document_captures"
    __table_args__ = (
        Index("ix_document_captures_status", "company_id", "status", "creation"),
        Index("ix_document_captures_sha", "company_id", "file_sha256"),
    )

    attachment_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("attachments.id", ondelete="SET NULL")
    )
    # Further pages of the same document (the back of a card, page 2 of a bill), as attachment ids in order.
    extra_attachment_ids: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    kind: Mapped[str] = mapped_column(String(30), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default=text("'uploaded'"))
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(120), nullable=False)
    file_sha256: Mapped[str | None] = mapped_column(String(64))
    reference_date: Mapped[date] = mapped_column(Date, nullable=False)
    extracted: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    validation: Mapped[dict | None] = mapped_column(JSONB)
    provider: Mapped[str | None] = mapped_column(String(30))
    model: Mapped[str | None] = mapped_column(String(80))
    attempts: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    error: Mapped[str | None] = mapped_column(Text)
    # Invoice kinds: the customer / supplier the review chose.
    party_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    # What approval created (an invoice) or save-contact saved into.
    target_doctype: Mapped[str | None] = mapped_column(String(100))
    target_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    started_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    heartbeat_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    approved_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))


class BusinessContact(Base, DocumentMixin, CompanyScopedMixin):
    """A person who is not (yet) under a customer or supplier. ``*_key`` hold the normalised phone
    (last 10 digits) and lower-cased email, so duplicates are found with an index."""

    __tablename__ = "business_contacts"
    __table_args__ = (
        Index("ix_business_contacts_mobile", "company_id", "mobile_key"),
        Index("ix_business_contacts_phone", "company_id", "phone_key"),
        Index("ix_business_contacts_email", "company_id", "email_key"),
    )

    kind: Mapped[str] = mapped_column(String(10), nullable=False, server_default=text("'other'"))
    name: Mapped[str] = mapped_column(String(140), nullable=False)
    designation: Mapped[str | None] = mapped_column(String(140))
    company_name: Mapped[str | None] = mapped_column(String(140))
    mobile: Mapped[str | None] = mapped_column(String(40))
    phone: Mapped[str | None] = mapped_column(String(40))
    email: Mapped[str | None] = mapped_column(String(140))
    website: Mapped[str | None] = mapped_column(String(240))
    address: Mapped[str | None] = mapped_column(Text)
    notes: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(20), nullable=False, server_default=text("'manual'"))  # manual | card
    capture_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("document_captures.id", ondelete="SET NULL")
    )
    mobile_key: Mapped[str | None] = mapped_column(String(15))
    phone_key: Mapped[str | None] = mapped_column(String(15))
    email_key: Mapped[str | None] = mapped_column(String(140))


__all__ = ["BusinessContact", "DocumentCapture", "CAPTURE_KINDS", "CAPTURE_STATUSES", "CONTACT_KINDS"]
