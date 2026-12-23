"""Document capture inbox and business contacts.

Revision ID: 0137_document_captures
Revises: 0136_idempotency_keys
Create Date: 2026-12-23
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0137_document_captures"
down_revision: Union[str, None] = "0136_idempotency_keys"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_COMPANY = "USING (company_id = NULLIF(current_setting('app.company_id', true), '')::uuid)"
_UUID = postgresql.UUID(as_uuid=True)
_TS = postgresql.TIMESTAMP(timezone=True)

# Who may use capture and the contacts list. Built-in roles only; new databases get the same from
# scripts/seed.py DEFAULT_PERMISSIONS.
_ROLES = ("Sales Manager", "Sales User", "Accounts Manager", "Accounts User", "Purchase Manager", "Purchase User")
_DOCTYPES = ("Document Capture", "Business Contact")


def _meta() -> list[sa.Column]:
    return [
        sa.Column("id", _UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("creation", _TS, nullable=False, server_default=sa.func.now()),
        sa.Column("modified", _TS, nullable=False, server_default=sa.func.now()),
        sa.Column("docstatus", sa.SmallInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("owner", _UUID, sa.ForeignKey("users.id")),
        sa.Column("modified_by", _UUID, sa.ForeignKey("users.id")),
        sa.Column("company_id", _UUID, sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
    ]


def _rls(table: str) -> None:
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY company_isolation ON {table} {_COMPANY}")


def upgrade() -> None:
    op.create_table(
        "document_captures",
        *_meta(),
        sa.Column("attachment_id", _UUID, sa.ForeignKey("attachments.id", ondelete="SET NULL")),
        sa.Column("kind", sa.String(30), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default=sa.text("'uploaded'")),
        sa.Column("file_name", sa.String(255), nullable=False),
        sa.Column("content_type", sa.String(120), nullable=False),
        sa.Column("file_sha256", sa.String(64)),
        sa.Column("reference_date", sa.Date(), nullable=False),
        sa.Column("extracted", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("validation", postgresql.JSONB()),
        sa.Column("provider", sa.String(30)),
        sa.Column("model", sa.String(80)),
        sa.Column("attempts", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("error", sa.Text()),
        sa.Column("party_id", _UUID),
        sa.Column("target_doctype", sa.String(100)),
        sa.Column("target_id", _UUID),
        sa.Column("started_at", _TS),
        sa.Column("heartbeat_at", _TS),
        sa.Column("finished_at", _TS),
        sa.Column("approved_at", _TS),
    )
    op.create_index("ix_document_captures_company_id", "document_captures", ["company_id"])
    op.create_index("ix_document_captures_status", "document_captures", ["company_id", "status", "creation"])
    op.create_index("ix_document_captures_sha", "document_captures", ["company_id", "file_sha256"])
    _rls("document_captures")

    op.create_table(
        "business_contacts",
        *_meta(),
        sa.Column("kind", sa.String(10), nullable=False, server_default=sa.text("'other'")),
        sa.Column("name", sa.String(140), nullable=False),
        sa.Column("designation", sa.String(140)),
        sa.Column("company_name", sa.String(140)),
        sa.Column("mobile", sa.String(40)),
        sa.Column("phone", sa.String(40)),
        sa.Column("email", sa.String(140)),
        sa.Column("website", sa.String(240)),
        sa.Column("address", sa.Text()),
        sa.Column("notes", sa.Text()),
        sa.Column("source", sa.String(20), nullable=False, server_default=sa.text("'manual'")),
        sa.Column("capture_id", _UUID, sa.ForeignKey("document_captures.id", ondelete="SET NULL")),
        sa.Column("mobile_key", sa.String(15)),
        sa.Column("phone_key", sa.String(15)),
        sa.Column("email_key", sa.String(140)),
        sa.CheckConstraint("kind IN ('lead','other')", name="ck_business_contacts_kind"),
    )
    op.create_index("ix_business_contacts_company_id", "business_contacts", ["company_id"])
    op.create_index("ix_business_contacts_mobile", "business_contacts", ["company_id", "mobile_key"])
    op.create_index("ix_business_contacts_phone", "business_contacts", ["company_id", "phone_key"])
    op.create_index("ix_business_contacts_email", "business_contacts", ["company_id", "email_key"])
    _rls("business_contacts")

    for role in _ROLES:
        for doctype in _DOCTYPES:
            params = {"role": role, "doctype": doctype, "can_delete": role.endswith("Manager")}  # users do not delete
            op.execute(sa.text(
                "INSERT INTO role_permissions (id, role, doctype, company_id, can_read, can_write, can_create, can_delete) "
                "SELECT gen_random_uuid(), :role, :doctype, NULL, true, true, true, :can_delete "
                # Fresh databases seed roles after migrating; scripts/seed.py grants these there.
                "WHERE EXISTS (SELECT 1 FROM roles WHERE name = :role) "
                "AND NOT EXISTS (SELECT 1 FROM role_permissions WHERE role = :role "
                "AND doctype = :doctype AND company_id IS NULL)"
            ).bindparams(**params))


def downgrade() -> None:
    for doctype in _DOCTYPES:
        op.execute(sa.text("DELETE FROM role_permissions WHERE doctype = :d AND company_id IS NULL").bindparams(d=doctype))
    for table in ("business_contacts", "document_captures"):
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"DROP POLICY IF EXISTS company_isolation ON {table}")
        op.drop_table(table)
