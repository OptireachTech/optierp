"""Uploaded evidence — Privacy Phase 2 (docs/DATA_PRIVACY_ARCHITECTURE.md §5).

Generalized off ``SecretarialFile`` (module renamed from ``secretarial_files``
via migration ``0107_attachments`` — a plain ``ALTER TABLE ... RENAME``, which
carries its ``company_isolation`` RLS policy and ``FORCE ROW LEVEL SECURITY``
across automatically per ``0102``'s own precedent, so neither is re-declared
here). Named ``Attachment``, not ``Document``, to stay unambiguous next to the
unrelated existing "Secretarial Document" concept
(``app/services/secretarial/documents.py`` — rendered HTML/PDF board minutes,
which stores nothing as bytes).

``entity_id`` (a secretarial-specific FK on the old model) is gone — a
generalized, any-module attachment model can't carry one module's FK. Every
caller links back to whatever record an attachment belongs to purely through
the already-generic ``reference_doctype``/``reference_id`` pair (existing
``SecretarialEntity`` links now read ``reference_doctype="Secretarial
Entity"``).

``storage_backend`` discriminates between legacy rows (``"db"`` — bytes still
sit in ``content``, from before this phase) and new ones (``"s3"`` — bytes
live in object storage, ``storage_ref`` is the bucket key, ``content`` is
NULL). Both are read correctly going forward; nothing bulk-migrates existing
``db`` rows to S3 as part of this phase (see migration ``0107``'s docstring).
"""

import uuid

from sqlalchemy import Index, Integer, LargeBinary, String, Text, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CompanyScopedMixin, DocumentMixin


class Attachment(Base, DocumentMixin, CompanyScopedMixin):
    __tablename__ = "attachments"
    __table_args__ = (Index("ix_attachments_ref", "reference_doctype", "reference_id"),)

    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(
        String(120), nullable=False, server_default=text("'application/octet-stream'")
    )
    file_size: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    sha256: Mapped[str | None] = mapped_column(String(64))
    storage_backend: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=text("'db'")
    )
    storage_ref: Mapped[str | None] = mapped_column(String(500))
    content: Mapped[bytes | None] = mapped_column(LargeBinary)

    reference_doctype: Mapped[str | None] = mapped_column(String(100))
    reference_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    category: Mapped[str | None] = mapped_column(String(60))
    description: Mapped[str | None] = mapped_column(Text)


__all__ = ["Attachment"]
