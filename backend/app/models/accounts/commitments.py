"""Module 02 (Accounts) — recurring commitments: the fixed payments a business knows it will make.

Salary, rent, loan instalments and the like are not invoices, so nothing in the ledger says they are
coming. Recording them here lets the 13-week cash forecast include them automatically.
"""

from datetime import date
from decimal import Decimal

from sqlalchemy import Boolean, Date, Numeric, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CompanyScopedMixin, DocumentMixin

COMMITMENT_KINDS = ("Salary", "Rent", "Loan Instalment", "Insurance", "Utilities", "Tax", "Other")
COMMITMENT_FREQUENCIES = ("Weekly", "Monthly", "Quarterly", "Half-yearly", "Yearly")


class RecurringCommitment(Base, DocumentMixin, CompanyScopedMixin):
    """A payment that repeats on a fixed schedule: ``amount`` every ``frequency`` from ``start_date``
    (the first due date; later ones fall on the same day of the month) until ``end_date``."""

    __tablename__ = "recurring_commitments"
    __table_args__ = (UniqueConstraint("company_id", "title", name="uq_recurring_commitment_title"),)

    title: Mapped[str] = mapped_column(String(140), nullable=False)
    kind: Mapped[str] = mapped_column(String(30), nullable=False, default="Other", server_default=text("'Other'"))
    amount: Mapped[Decimal] = mapped_column(Numeric(21, 6), nullable=False)
    frequency: Mapped[str] = mapped_column(
        String(20), nullable=False, default="Monthly", server_default=text("'Monthly'")
    )
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date | None] = mapped_column(Date)
    disabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    remarks: Mapped[str | None] = mapped_column(Text)
