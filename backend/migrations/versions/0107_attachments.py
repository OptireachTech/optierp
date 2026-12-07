"""Privacy Phase 2 — generalize SecretarialFile into Attachment.

Three independent changes, one migration:

1. ``ALTER TABLE secretarial_files RENAME TO attachments`` — a plain rename
   carries its ``company_isolation`` RLS policy and ``FORCE ROW LEVEL
   SECURITY`` across automatically (established in ``0102``'s own docstring),
   so neither is re-declared here. ``tests/unit/test_rls_coverage.py``'s
   ``RENAMED_TABLES`` maps the old name so the guard test doesn't read the
   rename as a coverage regression.
2. Drop ``entity_id`` — a secretarial-specific FK with no place on a model any
   module can use. Existing entity-linked rows are folded into the
   already-generic ``reference_doctype``/``reference_id`` pair first
   (``reference_doctype='Secretarial Entity'``), so no existing link is lost,
   it just moves onto the general-purpose columns every other reference
   already uses.
3. ``role_permissions.can_download``, ``can_export`` — the field-level-style
   gates the attachment routes now check in addition to ``can_read``: viewing
   metadata stays ``read``; fetching the actual bytes (a presigned URL) is the
   new ``download`` action; the bulk multi-file endpoint is ``export`` — the
   architecture doc's own rate-limiting table flags export as "the realistic
   bulk-exfiltration path", so it gets its own action separate from a single
   download, not just a stricter cap under the same flag.

Not done here, deliberately: existing ``storage_backend='db'`` rows are not
migrated to object storage. Moving bytes over the network isn't something an
Alembic migration should do, and it would make ``alembic upgrade head``
depend on MinIO/S3 being reachable at migration time — a fragile ordering
requirement this phase doesn't take on. The application layer reads both
backends correctly going forward (``storage_backend`` stays a real
discriminator); a one-off backfill to move legacy rows to object storage is
follow-up work, not silently dropped.

Revision ID: 0107_attachments
Revises: 0106_field_sensitivity_rbac
Create Date: 2026-09-18
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision: str = "0107_attachments"
down_revision: Union[str, None] = "0106_field_sensitivity_rbac"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.rename_table("secretarial_files", "attachments")
    op.execute(
        "UPDATE attachments SET reference_doctype = 'Secretarial Entity', reference_id = entity_id "
        "WHERE entity_id IS NOT NULL AND reference_doctype IS NULL"
    )
    op.drop_index("ix_secretarial_files_entity", table_name="attachments")
    op.drop_column("attachments", "entity_id")
    op.execute(sa.text("ALTER INDEX ix_secretarial_files_company_id RENAME TO ix_attachments_company_id"))
    op.execute(sa.text("ALTER INDEX ix_secretarial_files_ref RENAME TO ix_attachments_ref"))

    op.add_column(
        "role_permissions",
        sa.Column("can_download", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.add_column(
        "role_permissions",
        sa.Column("can_export", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )


def downgrade() -> None:
    op.drop_column("role_permissions", "can_export")
    op.drop_column("role_permissions", "can_download")

    op.execute(sa.text("ALTER INDEX ix_attachments_ref RENAME TO ix_secretarial_files_ref"))
    op.execute(sa.text("ALTER INDEX ix_attachments_company_id RENAME TO ix_secretarial_files_company_id"))
    op.add_column(
        "attachments",
        sa.Column(
            "entity_id",
            UUID(as_uuid=True),
            sa.ForeignKey("secretarial_entities.id", ondelete="CASCADE"),
        ),
    )
    op.create_index("ix_secretarial_files_entity", "attachments", ["entity_id"])
    op.execute(
        "UPDATE attachments SET entity_id = reference_id, reference_doctype = NULL, reference_id = NULL "
        "WHERE reference_doctype = 'Secretarial Entity'"
    )
    op.rename_table("attachments", "secretarial_files")
