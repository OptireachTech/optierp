"""Entity hand-over: the offer table, and the one policy pair that lets rows change tenant.

Two things, both required by ``services/secretarial/ownership.py``:

**1. ``entity_transfer_offers``.** The firm's offer to hand an entity's records to whichever
account presents the code. Modelled exactly on ``engagement_invitations`` (0109): only the
SHA-256 of the code is stored; the policy shows a row to the firm that made it, the account
that accepted it, or an unscoped session -- which is how a code is looked up before anyone's
tenant is known.

**2. A move policy on every table in the entity's graph.** Found by running the old
``transfer_entity_ownership`` against a database with real row-level security: it failed
outright, because ``UPDATE ... SET company_id = <other tenant>`` is rejected by the ordinary
``company_isolation`` policy. Widening that policy would have been the wrong repair --
"any session may write any tenant's id" is precisely what it exists to prevent -- so this adds
two narrow ones, on each table:

* ``entity_transfer_in`` (``FOR SELECT``) -- a row is readable if it belongs to the tenant
  named by the transaction-local ``app.transfer_to``.
* ``entity_transfer_out`` (``FOR UPDATE``) -- a row of the *current* tenant may be updated,
  provided the new row belongs to ``app.transfer_to``.

Both are needed, and the second alone is not enough: PostgreSQL also checks the *new* row
against the SELECT side whenever an UPDATE reads a column, so without ``entity_transfer_in``
the move is refused (probed directly in SQL before writing this). With neither GUC set the
policies match nothing, so ordinary sessions are unaffected. ``app.transfer_to`` is set only
by ``rehome_entity``, with ``set_config(..., true)`` so it dies with the transaction.

``REHOME_TABLES`` is a literal on purpose: a migration must not import application code that
will change after it ships. A test (``test_ownership_closure``) compares it with the tables
the ORM says belong to an entity, so adding a table to the graph without a decision about how
it moves fails CI instead of failing a production transfer.

Revision ID: 0115_entity_transfer_offers
Revises: 0114_approval_used_status
Create Date: 2026-09-24
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision: str = "0115_entity_transfer_offers"
down_revision: Union[str, None] = "0114_approval_used_status"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_UNSCOPED = "NULLIF(current_setting('app.company_id', true), '') IS NULL"
_CURRENT = "NULLIF(current_setting('app.company_id', true), '')::uuid"
_DEST = "NULLIF(current_setting('app.transfer_to', true), '')::uuid"

REHOME_TABLES = [
    "attachments",
    "secretarial_agenda_items",
    "secretarial_appointments",
    "secretarial_attendance",
    "secretarial_auditors",
    "secretarial_beneficial_owners",
    "secretarial_capital_events",
    "secretarial_charges",
    "secretarial_circulars",
    "secretarial_circulation_recipients",
    "secretarial_circulations",
    "secretarial_client_portal_users",
    "secretarial_committee_members",
    "secretarial_committees",
    "secretarial_compliance_items",
    "secretarial_compliance_reminders",
    "secretarial_consent_responses",
    "secretarial_ctcs",
    "secretarial_distinctive_seq",
    "secretarial_documents",
    "secretarial_dscs",
    "secretarial_entities",
    "secretarial_filings",
    "secretarial_financial_facts",
    "secretarial_group_links",
    "secretarial_mca_snapshots",
    "secretarial_meetings",
    "secretarial_members",
    "secretarial_minutes_book_seq",
    "secretarial_portal_events",
    "secretarial_portal_tokens",
    "secretarial_related_parties",
    "secretarial_s186_entries",
    "secretarial_s186_limits",
    "secretarial_share_certificates",
    "secretarial_share_transfer_details",
    "secretarial_status_history",
]

# Persons are tenant-scoped too, but a person is *copied* to the receiving tenant (an
# INSERT under that tenant's own context) and only ever deleted from the source, so it
# needs no move policy.


def _document_columns() -> list[sa.Column]:
    return [
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("creation", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("modified", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("docstatus", sa.SmallInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("owner", UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("modified_by", UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
    ]


def upgrade() -> None:
    op.create_table(
        "entity_transfer_offers",
        *_document_columns(),
        sa.Column(
            "from_company_id",
            UUID(as_uuid=True),
            sa.ForeignKey("companies.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("from_name", sa.String(200), nullable=True),
        sa.Column(
            "entity_id",
            UUID(as_uuid=True),
            sa.ForeignKey("secretarial_entities.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("entity_name", sa.String(200), nullable=True),
        sa.Column("keep_access", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("financial_access", sa.String(20), nullable=False, server_default=sa.text("'none'")),
        sa.Column("grant_to_user_ids", JSONB(), nullable=True),
        sa.Column("code_hash", sa.String(64), nullable=False),
        sa.Column("expires_at", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default=sa.text("'pending'")),
        sa.Column("accepted_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column(
            "accepted_by_company_id",
            UUID(as_uuid=True),
            sa.ForeignKey("companies.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("accepted_by", UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("message", sa.Text(), nullable=True),
        sa.Column("result", JSONB(), nullable=True),
        sa.CheckConstraint(
            "status IN ('pending', 'accepted', 'withdrawn', 'expired')",
            name="ck_entity_transfer_offer_status",
        ),
        # A handover can never leave write access to the client's books behind; the
        # service refuses it, and this keeps it refused for any other writer.
        sa.CheckConstraint(
            "financial_access IN ('none', 'derived_only', 'reports_read', 'ledger_read')",
            name="ck_entity_transfer_offer_financial",
        ),
        sa.CheckConstraint(
            "status <> 'accepted' OR (accepted_at IS NOT NULL AND accepted_by_company_id IS NOT NULL)",
            name="ck_entity_transfer_offer_accepted",
        ),
    )
    op.create_index("uq_entity_transfer_offer_code", "entity_transfer_offers", ["code_hash"], unique=True)
    op.create_index(
        "uq_entity_transfer_offer_open",
        "entity_transfer_offers",
        ["entity_id"],
        unique=True,
        postgresql_where=sa.text("status = 'pending'"),
    )
    op.create_index(
        "ix_entity_transfer_offers_from", "entity_transfer_offers", ["from_company_id", "status"]
    )
    op.execute("ALTER TABLE entity_transfer_offers ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE entity_transfer_offers FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY entity_transfer_offer_lookup ON entity_transfer_offers USING ("
        f"  from_company_id = {_CURRENT}"
        f"  OR accepted_by_company_id = {_CURRENT}"
        f"  OR {_UNSCOPED}"
        ")"
    )

    for table in REHOME_TABLES:
        op.execute(
            f"CREATE POLICY entity_transfer_in ON {table} FOR SELECT USING (company_id = {_DEST})"
        )
        op.execute(
            f"CREATE POLICY entity_transfer_out ON {table} FOR UPDATE "
            f"USING (company_id = {_CURRENT}) WITH CHECK (company_id = {_DEST})"
        )


def downgrade() -> None:
    for table in REHOME_TABLES:
        op.execute(f"DROP POLICY IF EXISTS entity_transfer_out ON {table}")
        op.execute(f"DROP POLICY IF EXISTS entity_transfer_in ON {table}")
    op.execute("DROP POLICY IF EXISTS entity_transfer_offer_lookup ON entity_transfer_offers")
    op.drop_table("entity_transfer_offers")
