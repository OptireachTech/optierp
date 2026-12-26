"""Financial statements for AOC-4: the Schedule III figures of one entity for one year.

The figures come from the ledger when the entity's books are kept here, and from an upload when
they are not. The ledger side stores only what a person decided: the Schedule III head chosen for
an account the module could not place, or placed wrongly. The figures themselves are worked out
from the ledger each time, so a late entry in the books shows at once. The upload side stores the
figures as uploaded, with the file name, because nothing else holds them.
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, TIMESTAMP, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CompanyScopedMixin, DocumentMixin


class SecretarialAoc4Statement(Base, DocumentMixin, CompanyScopedMixin):
    __tablename__ = "secretarial_aoc4_statements"
    __table_args__ = (UniqueConstraint("entity_id", "fy", name="uq_secretarial_aoc4_statement_period"),)

    entity_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("secretarial_entities.id", ondelete="CASCADE"), nullable=False
    )
    fy: Mapped[str] = mapped_column(String(9), nullable=False)
    # {account id: head code or "exclude"}: the CS's choices, carried forward to later years.
    account_heads: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    # Uploaded figures: {head code: amount} for the year and for the preceding year.
    figures: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    figures_previous: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    file_name: Mapped[str | None] = mapped_column(String(255))
    uploaded_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    notes: Mapped[str | None] = mapped_column(Text)
