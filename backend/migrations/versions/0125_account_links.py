"""Hardening (docs/CA_CS_ADVISOR_CONSENT_PLAN.md, Phase 4).

* ``email_action_tokens``:
  * ``attempts``, counting wrong tries of an emailed one-time code;
  * four new purposes, on the table built for them in 0122:
    * ``advisor_consent_otp``: the 6-digit code that confirms consent given in the app,
      without the link (D2);
    * ``verify_email``: proves a new account holds its mailbox;
    * ``reset_password``: "Forgot password?";
    * ``team_invite``: a new team member sets their own password, instead of being handed
      one.
* ``practice_profiles.suspended_*``: a platform admin can pause a practice reported for
  abuse. It is then not listed or found, and cannot send requests.
* ``advisor_abuse_reports``: "I was not expecting this request", sent from the consent
  link. It is read only by the platform admin, on an unscoped session. No tenant ever sees
  who reported it.

Revision ID: 0125_account_links
Revises: 0124_service_shaped_access
Create Date: 2026-12-03
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision: str = "0125_account_links"
down_revision: Union[str, None] = "0124_service_shaped_access"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_UNSCOPED = "NULLIF(current_setting('app.company_id', true), '') IS NULL"
_OLD_PURPOSES = ("advisor_consent", "practice_invite")
_PURPOSES = (*_OLD_PURPOSES, "advisor_consent_otp", "verify_email", "reset_password", "team_invite")


def _purpose_check(purposes: tuple[str, ...]) -> None:
    op.drop_constraint("ck_email_action_token_purpose", "email_action_tokens", type_="check")
    listed = ", ".join(f"'{p}'" for p in purposes)
    op.create_check_constraint("ck_email_action_token_purpose", "email_action_tokens", f"purpose IN ({listed})")


def upgrade() -> None:
    op.add_column("email_action_tokens",
                  sa.Column("attempts", sa.Integer(), nullable=False, server_default=sa.text("0")))
    _purpose_check(_PURPOSES)

    op.add_column("practice_profiles", sa.Column("suspended_at", sa.TIMESTAMP(timezone=True), nullable=True))
    op.add_column("practice_profiles", sa.Column("suspended_reason", sa.Text(), nullable=True))
    op.add_column("practice_profiles", sa.Column(
        "suspended_by", UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True))

    op.create_table(
        "advisor_abuse_reports",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("creation", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("invitation_id", UUID(as_uuid=True),
                  sa.ForeignKey("engagement_invitations.id", ondelete="SET NULL"), nullable=True),
        sa.Column("token_id", UUID(as_uuid=True), sa.ForeignKey("email_action_tokens.id", ondelete="SET NULL"),
                  nullable=True),
        sa.Column("firm_company_id", UUID(as_uuid=True), sa.ForeignKey("companies.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("firm_name", sa.String(200), nullable=False),
        sa.Column("reporter_email", sa.String(255), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("ip_address", sa.String(64), nullable=True),
        sa.Column("user_agent", sa.Text(), nullable=True),
        sa.Column("resolved_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("resolved_by", UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("resolution", sa.String(20), nullable=True),
        sa.Column("resolution_note", sa.Text(), nullable=True),
        sa.CheckConstraint("resolution IS NULL OR resolution IN ('dismissed', 'suspended')",
                           name="ck_advisor_abuse_resolution"),
    )
    op.create_index("ix_advisor_abuse_reports_firm", "advisor_abuse_reports", ["firm_company_id", "creation"])
    op.create_index("uq_advisor_abuse_reports_token", "advisor_abuse_reports", ["token_id"], unique=True)
    op.execute("ALTER TABLE advisor_abuse_reports ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE advisor_abuse_reports FORCE ROW LEVEL SECURITY")
    # Unscoped sessions only: the public report route and the platform admin. A tenant,
    # the reported practice included, never reads a row.
    op.execute(f"CREATE POLICY advisor_abuse_unscoped ON advisor_abuse_reports USING ({_UNSCOPED})")
    op.execute("GRANT SELECT, INSERT, UPDATE ON advisor_abuse_reports TO erp_app")


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS advisor_abuse_unscoped ON advisor_abuse_reports")
    op.drop_table("advisor_abuse_reports")
    op.drop_column("practice_profiles", "suspended_by")
    op.drop_column("practice_profiles", "suspended_reason")
    op.drop_column("practice_profiles", "suspended_at")
    op.execute("DELETE FROM email_action_tokens WHERE purpose NOT IN ('advisor_consent', 'practice_invite')")
    _purpose_check(_OLD_PURPOSES)
    op.drop_column("email_action_tokens", "attempts")
