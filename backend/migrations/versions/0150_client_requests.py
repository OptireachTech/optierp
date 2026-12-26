"""Client request lists and their upload link (workbench plan 2.5).

Two tables: the list the firm sends a client, and its items, each a document or a figure with the
client's reply and the firm's review. The client answers through a new portal token purpose,
``client_upload``, scoped to one list; the read-only ``client_view`` link is unchanged.

The tables are the firm's working papers, named in the hand-over's ``_NEVER_MOVE``, so they take no
move policy.

Revision ID: 0150_client_requests
Revises: 0149_aoc4_statements
Create Date: 2026-12-26
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0150_client_requests"
down_revision: Union[str, None] = "0149_aoc4_statements"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_COMPANY = "USING (company_id = NULLIF(current_setting('app.company_id', true), '')::uuid)"
_UUID = postgresql.UUID(as_uuid=True)
_TS = postgresql.TIMESTAMP(timezone=True)
_REQUESTS = "secretarial_client_requests"
_ITEMS = "secretarial_client_request_items"
_OLD_PURPOSES = "purpose IN ('circulation_view', 'consent_respond', 'client_view')"
_NEW_PURPOSES = "purpose IN ('circulation_view', 'consent_respond', 'client_view', 'client_upload')"


def _base() -> list[sa.Column]:
    return [
        sa.Column("id", _UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("creation", _TS, nullable=False, server_default=sa.func.now()),
        sa.Column("modified", _TS, nullable=False, server_default=sa.func.now()),
        sa.Column("docstatus", sa.SmallInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("owner", _UUID, sa.ForeignKey("users.id")),
        sa.Column("modified_by", _UUID, sa.ForeignKey("users.id")),
        sa.Column("company_id", _UUID, sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        _REQUESTS,
        *_base(),
        sa.Column("entity_id", _UUID, sa.ForeignKey("secretarial_entities.id", ondelete="CASCADE"), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("fy", sa.String(9)),
        sa.Column("template", sa.String(60)),
        sa.Column("message", sa.Text()),
        sa.Column("due_on", sa.Date()),
        sa.Column("status", sa.String(20), nullable=False, server_default=sa.text("'draft'")),
        sa.Column("recipient_email", sa.String(140)),
        sa.Column("recipient_name", sa.String(200)),
        sa.Column("sent_at", _TS),
        sa.Column("closed_at", _TS),
        sa.Column("notes", sa.Text()),
        sa.CheckConstraint(
            "status IN ('draft', 'sent', 'closed', 'cancelled')", name="ck_secretarial_client_request_status"
        ),
    )
    op.create_index("ix_secretarial_client_requests_entity", _REQUESTS, ["entity_id", "status"])
    op.create_index("ix_secretarial_client_requests_company_id", _REQUESTS, ["company_id"])
    # Written out per table, with the module constants, so tests/unit/test_rls_coverage's scan reads them.
    op.execute(f"ALTER TABLE {_REQUESTS} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {_REQUESTS} FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY company_isolation ON {_REQUESTS} {_COMPANY}")

    op.create_table(
        _ITEMS,
        *_base(),
        sa.Column(
            "request_id", _UUID, sa.ForeignKey(f"{_REQUESTS}.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("label", sa.String(300), nullable=False),
        sa.Column("help_text", sa.Text()),
        sa.Column("required", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("category", sa.String(60)),
        sa.Column("fact_field", sa.String(40)),
        sa.Column("fy", sa.String(9)),
        sa.Column("status", sa.String(20), nullable=False, server_default=sa.text("'pending'")),
        sa.Column("response_value", sa.Numeric(20, 2)),
        sa.Column("response_note", sa.Text()),
        sa.Column("attachment_id", _UUID, sa.ForeignKey("attachments.id", ondelete="SET NULL")),
        sa.Column("file_name", sa.String(255)),
        sa.Column("responded_at", _TS),
        sa.Column("reviewed_at", _TS),
        sa.Column("reviewed_by", _UUID, sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("review_note", sa.Text()),
        sa.Column("landed_in", sa.Text()),
        sa.UniqueConstraint("request_id", "seq", name="uq_secretarial_client_request_item_seq"),
        sa.CheckConstraint("kind IN ('document', 'figure')", name="ck_secretarial_client_request_item_kind"),
        sa.CheckConstraint(
            "status IN ('pending', 'received', 'accepted', 'returned', 'waived')",
            name="ck_secretarial_client_request_item_status",
        ),
        # A figure says which figure it fills; a document does not.
        sa.CheckConstraint(
            "(kind = 'figure') = (fact_field IS NOT NULL)", name="ck_secretarial_client_request_item_field"
        ),
    )
    op.create_index("ix_secretarial_client_request_items_request", _ITEMS, ["request_id", "status"])
    op.create_index("ix_secretarial_client_request_items_company_id", _ITEMS, ["company_id"])
    op.execute(f"ALTER TABLE {_ITEMS} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {_ITEMS} FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY company_isolation ON {_ITEMS} {_COMPANY}")

    op.drop_constraint("ck_secretarial_token_purpose", "secretarial_portal_tokens", type_="check")
    op.create_check_constraint("ck_secretarial_token_purpose", "secretarial_portal_tokens", _NEW_PURPOSES)


def downgrade() -> None:
    op.execute("DELETE FROM secretarial_portal_tokens WHERE purpose = 'client_upload'")
    op.drop_constraint("ck_secretarial_token_purpose", "secretarial_portal_tokens", type_="check")
    op.create_check_constraint("ck_secretarial_token_purpose", "secretarial_portal_tokens", _OLD_PURPOSES)
    for table in (_ITEMS, _REQUESTS):
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"DROP POLICY IF EXISTS company_isolation ON {table}")
        op.drop_table(table)
