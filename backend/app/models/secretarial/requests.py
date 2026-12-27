"""Client request lists: what the firm asks a client for, and what came back (workbench plan 2.5).

A request list is the firm asking one client for papers and figures: "for this year's annual filing,
send us the signed accounts, the auditor's report and these six figures". The client gets a link
that lets them answer **this list only**. It is a different link from the read-only client portal,
so the portal keeps its promise that nothing behind it can change anything.

Nothing a client sends changes a record by itself. A reply waits on its item until someone at the
firm accepts it. Accepting a document moves the file to the entity's records; accepting a figure
writes it into the entity's financial figures for the year, where the applicability tests read it.
The firm can instead send an item back with a reason, which the client sees, or waive it.

Both tables are the firm's working papers about the client, like its tasks. They stay with the firm
when the entity is handed over; what was accepted has already landed in the entity's own records and
moves with them.
"""

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Boolean, CheckConstraint, Date, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import TIMESTAMP, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CompanyScopedMixin, DocumentMixin

REQUEST_STATUSES = ("draft", "sent", "closed", "cancelled")
ITEM_KINDS = ("document", "figure")
# pending: asked, nothing back. received: the client answered, the firm has not reviewed it.
# accepted: landed in the records. returned: sent back with a reason. waived: no longer needed.
ITEM_STATUSES = ("pending", "received", "accepted", "returned", "waived")
ITEM_OPEN_STATUSES = frozenset({"pending", "received", "returned"})


class SecretarialClientRequest(Base, DocumentMixin, CompanyScopedMixin):
    __tablename__ = "secretarial_client_requests"
    __table_args__ = (Index("ix_secretarial_client_requests_entity", "entity_id", "status"),)

    entity_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("secretarial_entities.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    # The year the figures are for, when the list asks for any.
    fy: Mapped[str | None] = mapped_column(String(9))
    template: Mapped[str | None] = mapped_column(String(60))
    # Shown to the client at the top of the page.
    message: Mapped[str | None] = mapped_column(Text)
    due_on: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default=text("'draft'"))
    recipient_email: Mapped[str | None] = mapped_column(String(140))
    recipient_name: Mapped[str | None] = mapped_column(String(200))
    # For WhatsApp chasers once switched on (migration 0154); email is the channel today.
    recipient_mobile: Mapped[str | None] = mapped_column(String(20))
    sent_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    closed_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    notes: Mapped[str | None] = mapped_column(Text)


class SecretarialClientRequestItem(Base, DocumentMixin, CompanyScopedMixin):
    __tablename__ = "secretarial_client_request_items"
    __table_args__ = (
        UniqueConstraint("request_id", "seq", name="uq_secretarial_client_request_item_seq"),
        Index("ix_secretarial_client_request_items_request", "request_id", "status"),
        # A figure says which figure it fills; a document does not.
        CheckConstraint("(kind = 'figure') = (fact_field IS NOT NULL)", name="ck_secretarial_client_request_item_field"),
    )

    request_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("secretarial_client_requests.id", ondelete="CASCADE"), nullable=False
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    label: Mapped[str] = mapped_column(String(300), nullable=False)
    help_text: Mapped[str | None] = mapped_column(Text)
    required: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    # A document: the category it is filed under in the entity's records.
    category: Mapped[str | None] = mapped_column(String(60))
    # A figure: which of the entity's financial figures it fills, and for which year.
    fact_field: Mapped[str | None] = mapped_column(String(40))
    fy: Mapped[str | None] = mapped_column(String(9))

    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default=text("'pending'"))
    response_value: Mapped[Decimal | None] = mapped_column(Numeric(20, 2))
    response_note: Mapped[str | None] = mapped_column(Text)
    attachment_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("attachments.id", ondelete="SET NULL")
    )
    file_name: Mapped[str | None] = mapped_column(String(255))
    responded_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    reviewed_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    # Why it was sent back or waived. The client sees a return reason.
    review_note: Mapped[str | None] = mapped_column(Text)
    # Where an accepted reply went, in words: "Financial figures 2025-26: turnover (was 4,10,00,000)".
    landed_in: Mapped[str | None] = mapped_column(Text)
