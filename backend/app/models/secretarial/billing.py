"""Time and fees for a practice (workbench plan 3.3).

Three tables. **Time entries** record who worked how long on a task, on which day. **Fees** are what the
firm charges a client for an assignment, usually one task, sometimes a piece of work with no task. **Fee
rates** are the firm's standard fee for each kind of task, offered when a fee is raised for one.

A fee is invoiced through the ERP's own selling module: raising an invoice makes a draft Sales Invoice for
the fee's customer, which the firm checks (GST, place of supply) and submits in Selling like any other.
The fee points at the invoice; if that invoice is cancelled, the fee can be invoiced again.

All three are the firm's own records about its work, so none moves when a client's records are handed
over (see ``ownership._NEVER_MOVE``).
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Boolean, CheckConstraint, Date, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import TIMESTAMP, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CompanyScopedMixin, DocumentMixin

FEE_STATUSES = ("unbilled", "invoiced", "cancelled")
MAX_MINUTES_A_DAY = 24 * 60


class SecretarialTimeEntry(Base, DocumentMixin, CompanyScopedMixin):
    __tablename__ = "secretarial_time_entries"
    __table_args__ = (
        Index("ix_secretarial_time_entries_task", "task_id", "worked_on"),
        Index("ix_secretarial_time_entries_user", "company_id", "user_id", "worked_on"),
        CheckConstraint(f"minutes > 0 AND minutes <= {MAX_MINUTES_A_DAY}", name="ck_secretarial_time_entry_minutes"),
    )

    task_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("secretarial_tasks.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    worked_on: Mapped[date] = mapped_column(Date, nullable=False)
    minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    note: Mapped[str | None] = mapped_column(Text)
    billable: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))


class SecretarialFeeRate(Base, DocumentMixin, CompanyScopedMixin):
    __tablename__ = "secretarial_fee_rates"
    __table_args__ = (
        UniqueConstraint("company_id", "task_type", name="uq_secretarial_fee_rate_type"),
        CheckConstraint("amount > 0", name="ck_secretarial_fee_rate_amount"),
    )

    task_type: Mapped[str] = mapped_column(String(60), nullable=False)
    description: Mapped[str] = mapped_column(String(300), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    item_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("items.id", ondelete="SET NULL"))


class SecretarialFee(Base, DocumentMixin, CompanyScopedMixin):
    __tablename__ = "secretarial_fees"
    __table_args__ = (
        Index("ix_secretarial_fees_entity", "entity_id", "status"),
        Index("ix_secretarial_fees_invoice", "sales_invoice_id"),
        # One live fee per task: billing a task twice is the mistake this guards against. A
        # cancelled fee frees the task for a new one.
        Index(
            "uq_secretarial_fee_task",
            "task_id",
            unique=True,
            postgresql_where=text("task_id IS NOT NULL AND status <> 'cancelled'"),
        ),
        CheckConstraint("status IN ('unbilled', 'invoiced', 'cancelled')", name="ck_secretarial_fee_status"),
        CheckConstraint("amount > 0", name="ck_secretarial_fee_amount"),
    )

    entity_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("secretarial_entities.id", ondelete="CASCADE"), nullable=False
    )
    task_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("secretarial_tasks.id", ondelete="SET NULL")
    )
    fy: Mapped[str | None] = mapped_column(String(9))
    description: Mapped[str] = mapped_column(String(300), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    # The ERP item the invoice line is for (a service item carries its SAC and GST rate); without one the
    # line is free text and its SAC, if any, is typed here.
    item_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("items.id", ondelete="SET NULL"))
    sac_code: Mapped[str | None] = mapped_column(String(8))
    customer_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("customers.id", ondelete="SET NULL")
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default=text("'unbilled'"))
    sales_invoice_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sales_invoices.id", ondelete="SET NULL")
    )
    invoiced_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    # Earlier invoices this fee was on that were later cancelled, one line each.
    invoice_history: Mapped[str | None] = mapped_column(Text)
    notes: Mapped[str | None] = mapped_column(Text)
