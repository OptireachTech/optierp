"""Advisor consent by emailed link (docs/CA_CS_ADVISOR_CONSENT_PLAN.md, Phase 1).

* ``email_action_tokens`` / ``email_action_events``: single-purpose links we email, stored
  as SHA-256 only, with an append-only trail of every open and decision. The policy lets an
  unscoped session look a token up (it has to be found before anyone knows whose tenant is
  involved) and a scoped session see only its own company's rows: the ``portal_tokens``
  pattern from 0097.
* ``advisor_consents``: the record of what a business owner agreed to. Visible to both
  parties. A trigger refuses any UPDATE except the closing fields, so the record can be
  stamped as superseded or withdrawn but never rewritten.
* ``engagement_invitations``: ``flow`` (``code`` | ``practice_request``), the proposed
  ``services``, the recipient's email, the decision, and a new ``refused`` status.
  ``code_hash`` becomes optional; a check keeps it required for codes.
* ``engagements``: the consented ``services`` and the ``consent_id``.
* ``users.email_verified_at``.

Revision ID: 0122_advisor_consent
Revises: 0121_user_must_change_password
Create Date: 2026-12-03
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision: str = "0122_advisor_consent"
down_revision: Union[str, None] = "0121_user_must_change_password"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_CURRENT = "NULLIF(current_setting('app.company_id', true), '')::uuid"
_UNSCOPED = "NULLIF(current_setting('app.company_id', true), '') IS NULL"

# Columns of advisor_consents that may change after insert. Everything else is the record.
_CLOSING = ("superseded_by", "withdrawn_at", "withdrawn_reason", "modified", "modified_by")


def _document_columns() -> list[sa.Column]:
    return [
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("creation", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("modified", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("docstatus", sa.SmallInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("owner", UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("modified_by", UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
    ]


def upgrade() -> None:
    # --- users -------------------------------------------------------------------------
    op.add_column("users", sa.Column("email_verified_at", sa.TIMESTAMP(timezone=True), nullable=True))

    # --- email action tokens -----------------------------------------------------------
    op.create_table(
        "email_action_tokens",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("creation", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("company_id", UUID(as_uuid=True), sa.ForeignKey("companies.id", ondelete="CASCADE"),
                  nullable=True),
        sa.Column("purpose", sa.String(40), nullable=False),
        sa.Column("subject_id", UUID(as_uuid=True), nullable=False),
        sa.Column("recipient_email", sa.String(255), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("expires_at", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.Column("used_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("created_by", UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"),
                  nullable=True),
        sa.CheckConstraint("purpose IN ('advisor_consent')", name="ck_email_action_token_purpose"),
    )
    op.create_index("uq_email_action_token_hash", "email_action_tokens", ["token_hash"], unique=True)
    op.create_index("ix_email_action_tokens_subject", "email_action_tokens", ["subject_id", "purpose"])

    op.create_table(
        "email_action_events",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("creation", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("company_id", UUID(as_uuid=True), sa.ForeignKey("companies.id", ondelete="CASCADE"),
                  nullable=True),
        sa.Column("token_id", UUID(as_uuid=True), sa.ForeignKey("email_action_tokens.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("event", sa.String(40), nullable=False),
        sa.Column("user_id", UUID(as_uuid=True), nullable=True),
        sa.Column("ip_address", sa.String(64), nullable=True),
        sa.Column("user_agent", sa.Text(), nullable=True),
        sa.Column("payload", JSONB(), nullable=True),
    )
    op.create_index("ix_email_action_events_token_id", "email_action_events", ["token_id"])

    for table in ("email_action_tokens", "email_action_events"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY email_action_lookup ON {table} USING ("
            f"  company_id = {_CURRENT} OR {_UNSCOPED}"
            ")"
        )
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO erp_app")

    # --- advisor consents --------------------------------------------------------------
    op.create_table(
        "advisor_consents",
        *_document_columns(),
        sa.Column("reference", sa.String(30), nullable=False),
        sa.Column("client_company_id", UUID(as_uuid=True), sa.ForeignKey("companies.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("firm_company_id", UUID(as_uuid=True), sa.ForeignKey("companies.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("entity_id", UUID(as_uuid=True), nullable=True),
        sa.Column("client_name", sa.String(200), nullable=False),
        sa.Column("firm_name", sa.String(200), nullable=False),
        sa.Column("consented_by", UUID(as_uuid=True), nullable=False),
        sa.Column("consented_by_name", sa.String(300), nullable=False),
        sa.Column("consented_by_email", sa.String(255), nullable=False),
        sa.Column("declared_authority", sa.Boolean(), nullable=False),
        sa.Column("agreed_terms", sa.Boolean(), nullable=False),
        sa.Column("services", JSONB(), nullable=False),
        sa.Column("scope", sa.String(20), nullable=False),
        sa.Column("secretarial_access", sa.String(10), nullable=False),
        sa.Column("financial_access", sa.String(20), nullable=False),
        sa.Column("include_banking", sa.Boolean(), nullable=False),
        sa.Column("starts_on", sa.Date(), nullable=True),
        sa.Column("ends_on", sa.Date(), nullable=True),
        sa.Column("terms_version", sa.String(20), nullable=False),
        sa.Column("terms_sha256", sa.String(64), nullable=False),
        sa.Column("rendered_text", sa.Text(), nullable=False),
        sa.Column("rendered_sha256", sa.String(64), nullable=False),
        sa.Column("method", sa.String(20), nullable=False),
        sa.Column("consented_at", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.Column("ip_address", sa.String(64), nullable=True),
        sa.Column("user_agent", sa.Text(), nullable=True),
        sa.Column("invitation_id", UUID(as_uuid=True), nullable=True),
        sa.Column("engagement_id", UUID(as_uuid=True), nullable=True),
        sa.Column("superseded_by", UUID(as_uuid=True), nullable=True),
        sa.Column("withdrawn_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("withdrawn_reason", sa.Text(), nullable=True),
        sa.UniqueConstraint("reference", name="uq_advisor_consent_reference"),
        # Both declarations are the consent; a row without them is not one.
        sa.CheckConstraint("declared_authority AND agreed_terms", name="ck_advisor_consent_declarations"),
        sa.CheckConstraint("method IN ('email_link', 'email_otp')", name="ck_advisor_consent_method"),
    )
    op.create_index("ix_advisor_consents_client_company_id", "advisor_consents", ["client_company_id"])
    op.create_index("ix_advisor_consents_firm_company_id", "advisor_consents", ["firm_company_id"])
    op.create_index("ix_advisor_consents_engagement_id", "advisor_consents", ["engagement_id"])

    op.execute("ALTER TABLE advisor_consents ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE advisor_consents FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY advisor_consent_parties ON advisor_consents USING ("
        f"  client_company_id = {_CURRENT} OR firm_company_id = {_CURRENT}"
        ")"
    )
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON advisor_consents TO erp_app")

    closing = " - ".join(f"'{c}'" for c in _CLOSING)
    op.execute(
        f"""
        CREATE OR REPLACE FUNCTION advisor_consent_immutable() RETURNS trigger AS $$
        BEGIN
            IF (to_jsonb(NEW) - {closing}) IS DISTINCT FROM (to_jsonb(OLD) - {closing}) THEN
                RAISE EXCEPTION 'advisor_consents is immutable: only superseded_by, withdrawn_at '
                                'and withdrawn_reason may change';
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        "CREATE TRIGGER trg_advisor_consent_immutable BEFORE UPDATE ON advisor_consents "
        "FOR EACH ROW EXECUTE FUNCTION advisor_consent_immutable()"
    )

    # --- engagement invitations ----------------------------------------------------------
    op.alter_column("engagement_invitations", "code_hash", existing_type=sa.String(64), nullable=True)
    op.add_column("engagement_invitations",
                  sa.Column("flow", sa.String(20), nullable=False, server_default=sa.text("'code'")))
    op.add_column("engagement_invitations", sa.Column("services", JSONB(), nullable=True))
    op.add_column("engagement_invitations", sa.Column("recipient_email", sa.String(255), nullable=True))
    op.add_column("engagement_invitations", sa.Column("client_label", sa.String(200), nullable=True))
    op.add_column("engagement_invitations", sa.Column("issued_by_kind", sa.String(10), nullable=True))
    op.add_column("engagement_invitations", sa.Column("consent_id", UUID(as_uuid=True), nullable=True))
    op.add_column("engagement_invitations",
                  sa.Column("decided_at", sa.TIMESTAMP(timezone=True), nullable=True))
    op.add_column("engagement_invitations", sa.Column("decided_reason", sa.Text(), nullable=True))
    op.add_column("engagement_invitations",
                  sa.Column("reminded_at", sa.TIMESTAMP(timezone=True), nullable=True))
    op.drop_constraint("ck_engagement_invitation_status", "engagement_invitations", type_="check")
    op.create_check_constraint(
        "ck_engagement_invitation_status", "engagement_invitations",
        "status IN ('pending', 'redeemed', 'withdrawn', 'expired', 'refused')",
    )
    op.create_check_constraint(
        "ck_engagement_invitation_flow", "engagement_invitations", "flow IN ('code', 'practice_request')"
    )
    # A code must have its hash; an emailed request must have a recipient and the services.
    op.create_check_constraint(
        "ck_engagement_invitation_flow_fields", "engagement_invitations",
        "(flow = 'code' AND code_hash IS NOT NULL) OR "
        "(flow = 'practice_request' AND side = 'firm' AND recipient_email IS NOT NULL AND services IS NOT NULL)",
    )
    op.create_index("ix_engagement_invitations_recipient", "engagement_invitations",
                    [sa.text("lower(recipient_email)"), "status"])

    # --- engagements ---------------------------------------------------------------------
    op.add_column("engagements", sa.Column("services", JSONB(), nullable=True))
    op.add_column("engagements", sa.Column("consent_id", UUID(as_uuid=True), nullable=True))


def downgrade() -> None:
    op.drop_column("engagements", "consent_id")
    op.drop_column("engagements", "services")

    op.drop_index("ix_engagement_invitations_recipient", table_name="engagement_invitations")
    op.drop_constraint("ck_engagement_invitation_flow_fields", "engagement_invitations", type_="check")
    op.drop_constraint("ck_engagement_invitation_flow", "engagement_invitations", type_="check")
    op.drop_constraint("ck_engagement_invitation_status", "engagement_invitations", type_="check")
    op.execute("DELETE FROM engagement_invitations WHERE flow <> 'code' OR status = 'refused'")
    op.create_check_constraint(
        "ck_engagement_invitation_status", "engagement_invitations",
        "status IN ('pending', 'redeemed', 'withdrawn', 'expired')",
    )
    for column in ("reminded_at", "decided_reason", "decided_at", "consent_id", "issued_by_kind",
                   "client_label", "recipient_email", "services", "flow"):
        op.drop_column("engagement_invitations", column)
    op.alter_column("engagement_invitations", "code_hash", existing_type=sa.String(64), nullable=False)

    op.execute("DROP TRIGGER IF EXISTS trg_advisor_consent_immutable ON advisor_consents")
    op.execute("DROP FUNCTION IF EXISTS advisor_consent_immutable()")
    op.execute("DROP POLICY IF EXISTS advisor_consent_parties ON advisor_consents")
    op.drop_table("advisor_consents")

    for table in ("email_action_events", "email_action_tokens"):
        op.execute(f"DROP POLICY IF EXISTS email_action_lookup ON {table}")
    op.drop_table("email_action_events")
    op.drop_table("email_action_tokens")

    op.drop_column("users", "email_verified_at")
