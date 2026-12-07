"""The business chooses its advisor (docs/CA_CS_ADVISOR_CONSENT_PLAN.md, Phase 2).

* ``practice_profiles``: a practice's identifiers (ICAI FRN and membership number, ICSI
  membership and COP number), city, the services it offers, whether it is accepting clients,
  and whether it may be listed. Only CA practices may opt in to the list (ICSI 2023 guidelines,
  para 6.4(v)), enforced by a check. A platform admin verifies the identifiers before a listed
  practice appears. The policy lets a practice see its own row, and an unscoped session look
  rows up, which is how the list and the exact lookup work. Nothing in the row is confidential:
  it is what a practice chooses to publish to businesses.
* ``engagement_invitations`` gains two business-started flows:
  ``business_request`` (to a practice on OptiERP, ``addressed_to_company_id``) and
  ``email_invite`` (to a practice not yet on it, ``invited_email``). They move through
  ``stage``: ``awaiting_consent`` (the owner's emailed consent) and then ``awaiting_firm``
  (the practice accepts or declines). New status ``declined`` (the practice said no). The
  lookup policy now also shows a request to the practice it is addressed to.
* ``advisor_consents``: ``firm_company_id`` may be empty until an invited practice signs up,
  ``invited_email`` records who was invited, and the immutability trigger also lets
  ``engagement_id`` and ``firm_company_id`` be filled in once, from empty.
* ``email_action_tokens``: purpose ``practice_invite`` (the link an invited practice signs up
  or signs in through).

Revision ID: 0123_advisor_appointments
Revises: 0122_advisor_consent
Create Date: 2026-12-03
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision: str = "0123_advisor_appointments"
down_revision: Union[str, None] = "0122_advisor_consent"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_CURRENT = "NULLIF(current_setting('app.company_id', true), '')::uuid"
_UNSCOPED = "NULLIF(current_setting('app.company_id', true), '') IS NULL"
_CLOSING = ("superseded_by", "withdrawn_at", "withdrawn_reason", "modified", "modified_by")


def _immutability(fill_once: tuple[str, ...]) -> str:
    closing = " - ".join(f"'{c}'" for c in _CLOSING)
    once = "".join(
        f"""
            IF OLD.{c} IS NOT NULL AND NEW.{c} IS DISTINCT FROM OLD.{c} THEN
                RAISE EXCEPTION 'advisor_consents is immutable: {c} is already set';
            END IF;"""
        for c in fill_once
    )
    ignore = "".join(f" - '{c}'" for c in fill_once)
    return f"""
        CREATE OR REPLACE FUNCTION advisor_consent_immutable() RETURNS trigger AS $$
        BEGIN{once}
            IF (to_jsonb(NEW) - {closing}{ignore}) IS DISTINCT FROM (to_jsonb(OLD) - {closing}{ignore}) THEN
                RAISE EXCEPTION 'advisor_consents is immutable: only superseded_by, withdrawn_at '
                                'and withdrawn_reason may change';
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql
    """


def upgrade() -> None:
    # --- practice profiles -----------------------------------------------------------------
    op.create_table(
        "practice_profiles",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("creation", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("modified", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("docstatus", sa.SmallInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("owner", UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("modified_by", UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("company_id", UUID(as_uuid=True), sa.ForeignKey("companies.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("display_name", sa.String(200), nullable=False),
        sa.Column("city", sa.String(100), nullable=True),
        sa.Column("state", sa.String(100), nullable=True),
        sa.Column("icai_frn", sa.String(20), nullable=True),
        sa.Column("icai_membership_no", sa.String(20), nullable=True),
        sa.Column("icsi_membership_no", sa.String(20), nullable=True),
        sa.Column("icsi_cop_no", sa.String(20), nullable=True),
        sa.Column("services_offered", JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("accepting_clients", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("listed", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("verified_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("verified_by", UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"),
                  nullable=True),
        sa.UniqueConstraint("company_id", name="uq_practice_profile_company"),
        sa.CheckConstraint("kind IN ('ca', 'cs', 'ca_cs')", name="ck_practice_profile_kind"),
        # ICSI 2023 guidelines, para 6.4(v): a CS firm may not be listed on an aggregator.
        sa.CheckConstraint("NOT listed OR kind IN ('ca', 'ca_cs')", name="ck_practice_profile_listing"),
    )
    for column in ("company_id", "icai_frn", "icai_membership_no", "icsi_membership_no", "icsi_cop_no"):
        op.create_index(f"ix_practice_profiles_{column}", "practice_profiles", [column])
    op.execute("ALTER TABLE practice_profiles ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE practice_profiles FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY practice_profile_access ON practice_profiles USING (company_id = {_CURRENT} OR {_UNSCOPED})"
    )
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON practice_profiles TO erp_app")

    # --- engagement invitations ----------------------------------------------------------
    op.add_column("engagement_invitations", sa.Column(
        "addressed_to_company_id", UUID(as_uuid=True), sa.ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=True))
    op.add_column("engagement_invitations", sa.Column("addressed_to_name", sa.String(200), nullable=True))
    op.add_column("engagement_invitations", sa.Column("addressed_to_kind", sa.String(10), nullable=True))
    op.add_column("engagement_invitations", sa.Column("invited_email", sa.String(255), nullable=True))
    op.add_column("engagement_invitations", sa.Column("invited_name", sa.String(200), nullable=True))
    op.add_column("engagement_invitations", sa.Column("stage", sa.String(20), nullable=True))
    op.add_column("engagement_invitations", sa.Column("requested_by_name", sa.String(300), nullable=True))
    op.create_index("ix_engagement_invitations_addressed_to", "engagement_invitations",
                    ["addressed_to_company_id", "status"])

    op.drop_constraint("ck_engagement_invitation_status", "engagement_invitations", type_="check")
    op.create_check_constraint(
        "ck_engagement_invitation_status", "engagement_invitations",
        "status IN ('pending', 'redeemed', 'withdrawn', 'expired', 'refused', 'declined')",
    )
    op.drop_constraint("ck_engagement_invitation_flow", "engagement_invitations", type_="check")
    op.create_check_constraint(
        "ck_engagement_invitation_flow", "engagement_invitations",
        "flow IN ('code', 'practice_request', 'business_request', 'email_invite')",
    )
    op.drop_constraint("ck_engagement_invitation_flow_fields", "engagement_invitations", type_="check")
    op.create_check_constraint(
        "ck_engagement_invitation_flow_fields", "engagement_invitations",
        "(flow = 'code' AND code_hash IS NOT NULL) OR "
        "(flow = 'practice_request' AND side = 'firm' AND recipient_email IS NOT NULL AND services IS NOT NULL) OR "
        "(flow = 'business_request' AND side = 'client' AND addressed_to_company_id IS NOT NULL "
        " AND services IS NOT NULL) OR "
        "(flow = 'email_invite' AND side = 'client' AND invited_email IS NOT NULL AND services IS NOT NULL)",
    )
    op.create_check_constraint(
        "ck_engagement_invitation_stage", "engagement_invitations",
        "stage IS NULL OR stage IN ('awaiting_consent', 'awaiting_firm')",
    )
    op.execute("DROP POLICY IF EXISTS engagement_invitation_lookup ON engagement_invitations")
    op.execute(
        "CREATE POLICY engagement_invitation_lookup ON engagement_invitations USING ("
        f"  issued_by_company_id = {_CURRENT}"
        f"  OR redeemed_by_company_id = {_CURRENT}"
        f"  OR addressed_to_company_id = {_CURRENT}"
        f"  OR {_UNSCOPED}"
        ")"
    )

    # --- advisor consents ------------------------------------------------------------------
    op.alter_column("advisor_consents", "firm_company_id", existing_type=UUID(as_uuid=True), nullable=True)
    op.add_column("advisor_consents", sa.Column("invited_email", sa.String(255), nullable=True))
    op.create_check_constraint(
        "ck_advisor_consent_firm", "advisor_consents", "firm_company_id IS NOT NULL OR invited_email IS NOT NULL"
    )
    op.execute(_immutability(("engagement_id", "firm_company_id")))

    # --- tokens ----------------------------------------------------------------------------
    op.drop_constraint("ck_email_action_token_purpose", "email_action_tokens", type_="check")
    op.create_check_constraint(
        "ck_email_action_token_purpose", "email_action_tokens", "purpose IN ('advisor_consent', 'practice_invite')"
    )


def downgrade() -> None:
    op.execute("DELETE FROM email_action_tokens WHERE purpose = 'practice_invite'")
    op.drop_constraint("ck_email_action_token_purpose", "email_action_tokens", type_="check")
    op.create_check_constraint(
        "ck_email_action_token_purpose", "email_action_tokens", "purpose IN ('advisor_consent')"
    )

    op.execute(_immutability(()))
    op.execute("DELETE FROM advisor_consents WHERE firm_company_id IS NULL")
    op.drop_constraint("ck_advisor_consent_firm", "advisor_consents", type_="check")
    op.drop_column("advisor_consents", "invited_email")
    op.alter_column("advisor_consents", "firm_company_id", existing_type=UUID(as_uuid=True), nullable=False)

    op.execute("DROP POLICY IF EXISTS engagement_invitation_lookup ON engagement_invitations")
    op.execute(
        "CREATE POLICY engagement_invitation_lookup ON engagement_invitations USING ("
        f"  issued_by_company_id = {_CURRENT}"
        f"  OR redeemed_by_company_id = {_CURRENT}"
        f"  OR {_UNSCOPED}"
        ")"
    )
    op.execute("DELETE FROM engagement_invitations WHERE flow IN ('business_request', 'email_invite') "
               "OR status = 'declined'")
    op.drop_constraint("ck_engagement_invitation_stage", "engagement_invitations", type_="check")
    op.drop_constraint("ck_engagement_invitation_flow_fields", "engagement_invitations", type_="check")
    op.create_check_constraint(
        "ck_engagement_invitation_flow_fields", "engagement_invitations",
        "(flow = 'code' AND code_hash IS NOT NULL) OR "
        "(flow = 'practice_request' AND side = 'firm' AND recipient_email IS NOT NULL AND services IS NOT NULL)",
    )
    op.drop_constraint("ck_engagement_invitation_flow", "engagement_invitations", type_="check")
    op.create_check_constraint(
        "ck_engagement_invitation_flow", "engagement_invitations", "flow IN ('code', 'practice_request')"
    )
    op.drop_constraint("ck_engagement_invitation_status", "engagement_invitations", type_="check")
    op.create_check_constraint(
        "ck_engagement_invitation_status", "engagement_invitations",
        "status IN ('pending', 'redeemed', 'withdrawn', 'expired', 'refused')",
    )
    op.drop_index("ix_engagement_invitations_addressed_to", table_name="engagement_invitations")
    for column in ("requested_by_name", "stage", "invited_name", "invited_email", "addressed_to_kind",
                   "addressed_to_name", "addressed_to_company_id"):
        op.drop_column("engagement_invitations", column)

    op.execute("DROP POLICY IF EXISTS practice_profile_access ON practice_profiles")
    op.drop_table("practice_profiles")
