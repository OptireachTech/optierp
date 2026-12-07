"""Delegation, both directions — entity-level access, invitations, suspension.

Three changes, all of them closing gaps between what ``docs/SECRETARIAL_GAP_AND_PLAN.md``
says delegation does and what the code actually did.

1. ``user_entity_access`` (plan §8.1). An ``Engagement`` is "scoped to a single
   entity, never to a whole tenant" — but it projects *company*-scoped roles, so a
   firm engaged over one subsidiary could read every entity in the client's group.
   This table is the missing half. The enforcement rule lives in
   ``services.secretarial.common``: a user with no rows here is unrestricted, a
   user with any row is confined to those entities. That asymmetry is what makes it
   safe to add to a live database — every existing user has zero rows and therefore
   behaves exactly as before, and an empty allow-list can never lock a tenant out of
   its own records.

2. ``engagement_invitations``. Until now only the client could start a
   relationship, because only the client can see the ``entity_id`` a grant needs —
   RLS hides a prospective client's tenant from a practice completely. So "the CS
   firm onboards the client", the ordinary case in this market, had no expression in
   the product at all. A code passed out of band is the only thing that crosses that
   boundary before a relationship exists, which is the same conclusion ``0097``
   reached for directors, and this table gets the same RLS treatment and for the
   same reason: a scoped session sees its own rows, an unscoped one may look a row
   up by hash. Only the SHA-256 of the code is stored, so reading the row confers
   nothing and finding it requires already holding the secret.

   Note what has *not* changed: access still only ever goes live through an act of
   the client — either they issued the invitation, or they redeemed one. The firm
   can now do the paperwork, not grant itself anything.

3. ``engagements``: ``suspended_at``/``suspended_reason``, and ``initiated_by``.
   ``suspended`` has been in the status CHECK constraint since ``0094`` with no code
   path able to reach it; these are the columns that let a client pause a
   relationship instead of choosing between "live" and "torn down".
   ``initiated_by`` records which side proposed it, which is the difference between
   a practice onboarding a client and a client hiring a practice — two situations
   that read very differently in an audit and were previously indistinguishable.

Revision ID: 0109_delegation_scope
Revises: 0108_engagement_scope
Create Date: 2026-09-22
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision: str = "0109_delegation_scope"
down_revision: Union[str, None] = "0108_engagement_scope"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Same two predicates 0097 introduced for portal tokens, repeated rather than
# imported so this migration keeps working if that one is ever squashed away.
_UNSCOPED = "NULLIF(current_setting('app.company_id', true), '') IS NULL"
_SCOPED = "company_id = NULLIF(current_setting('app.company_id', true), '')::uuid"


def _document_columns() -> list[sa.Column]:
    """The metadata columns ``DocumentMixin`` puts on every table."""
    return [
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("creation", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("modified", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("docstatus", sa.SmallInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("owner", UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("modified_by", UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
    ]


def upgrade() -> None:
    # --- 1. Entity-level access ---------------------------------------------------
    op.create_table(
        "user_entity_access",
        *_document_columns(),
        sa.Column(
            "company_id",
            UUID(as_uuid=True),
            sa.ForeignKey("companies.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("user_id", UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column(
            "entity_id",
            UUID(as_uuid=True),
            sa.ForeignKey("secretarial_entities.id", ondelete="CASCADE"),
            nullable=False,
        ),
        # CASCADE, not SET NULL: an access row exists *because* of its grant. Keeping
        # it after the grant is deleted would leave an allow-list entry nothing owns,
        # and because the rule is "any row means restricted", an orphan here is worse
        # than useless — it would silently confine a user to a dead engagement's entity.
        sa.Column(
            "engagement_id",
            UUID(as_uuid=True),
            sa.ForeignKey("engagements.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("source", sa.String(20), nullable=False, server_default=sa.text("'engagement'")),
        sa.CheckConstraint("source IN ('engagement', 'manual')", name="ck_user_entity_access_source"),
    )
    op.create_index("ix_user_entity_access_company_id", "user_entity_access", ["company_id"])
    op.create_index("uq_user_entity_access", "user_entity_access", ["user_id", "entity_id"], unique=True)
    op.create_index("ix_user_entity_access_lookup", "user_entity_access", ["user_id", "company_id"])
    op.execute("ALTER TABLE user_entity_access ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE user_entity_access FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY company_isolation ON user_entity_access USING ({_SCOPED})")

    # --- 2. Invitations -----------------------------------------------------------
    op.create_table(
        "engagement_invitations",
        *_document_columns(),
        sa.Column(
            "issued_by_company_id",
            UUID(as_uuid=True),
            sa.ForeignKey("companies.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("issued_by_name", sa.String(200), nullable=True),
        sa.Column("side", sa.String(10), nullable=False),
        sa.Column(
            "entity_id",
            UUID(as_uuid=True),
            sa.ForeignKey("secretarial_entities.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("entity_name", sa.String(200), nullable=True),
        sa.Column("scope", sa.String(20), nullable=False, server_default=sa.text("'secretarial'")),
        sa.Column("secretarial_access", sa.String(10), nullable=False, server_default=sa.text("'write'")),
        sa.Column("financial_access", sa.String(20), nullable=False, server_default=sa.text("'ledger_read'")),
        sa.Column("include_banking", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("code_hash", sa.String(64), nullable=False),
        sa.Column("expires_at", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default=sa.text("'pending'")),
        sa.Column("redeemed_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column(
            "redeemed_by_company_id",
            UUID(as_uuid=True),
            sa.ForeignKey("companies.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "engagement_id",
            UUID(as_uuid=True),
            sa.ForeignKey("engagements.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("message", sa.Text(), nullable=True),
        sa.CheckConstraint("side IN ('client', 'firm')", name="ck_engagement_invitation_side"),
        sa.CheckConstraint(
            "status IN ('pending', 'redeemed', 'withdrawn', 'expired')",
            name="ck_engagement_invitation_status",
        ),
        # The rule the service states in words, enforced where it cannot be bypassed:
        # a client names the entity, a firm cannot (it has no way to see one).
        sa.CheckConstraint(
            "(side = 'client' AND entity_id IS NOT NULL) OR (side = 'firm' AND entity_id IS NULL)",
            name="ck_engagement_invitation_entity_by_side",
        ),
        # Mirrors ck_engagement_ledger_write_scope on the grant itself: an invitation
        # must not be able to offer terms the resulting engagement would refuse.
        sa.CheckConstraint(
            "financial_access <> 'ledger_write' OR scope IN ('accounting', 'both')",
            name="ck_engagement_invitation_ledger_write_scope",
        ),
    )
    op.create_index("uq_engagement_invitation_code", "engagement_invitations", ["code_hash"], unique=True)
    op.create_index(
        "ix_engagement_invitations_issuer", "engagement_invitations", ["issued_by_company_id", "status"]
    )
    op.execute("ALTER TABLE engagement_invitations ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE engagement_invitations FORCE ROW LEVEL SECURITY")
    # Either party may see it once they are a party; an unscoped session may look one
    # up by hash, which is how redemption works. `issued_by_company_id` stands in for
    # the `company_id` the standard policy expects, since this table has neither a
    # single owner nor a `CompanyScopedMixin`.
    op.execute(
        "CREATE POLICY engagement_invitation_lookup ON engagement_invitations USING ("
        "  issued_by_company_id = NULLIF(current_setting('app.company_id', true), '')::uuid"
        "  OR redeemed_by_company_id = NULLIF(current_setting('app.company_id', true), '')::uuid"
        f"  OR {_UNSCOPED}"
        ")"
    )

    # --- 3. Engagement lifecycle columns ------------------------------------------
    op.add_column("engagements", sa.Column("suspended_at", sa.TIMESTAMP(timezone=True), nullable=True))
    op.add_column("engagements", sa.Column("suspended_reason", sa.Text(), nullable=True))
    op.add_column(
        "engagements",
        sa.Column("initiated_by", sa.String(10), nullable=False, server_default=sa.text("'client'")),
    )
    op.create_check_constraint(
        "ck_engagement_initiated_by", "engagements", "initiated_by IN ('client', 'firm')"
    )


def downgrade() -> None:
    # A suspended grant has no access projected, and dropping the columns would leave
    # it looking merely inactive with no record of why. Close those rows first, so the
    # state left behind is at least honest about access being gone rather than a
    # status nothing in the older code can act on.
    op.execute(
        "UPDATE engagements SET status = 'ended', ended_at = COALESCE(ended_at, suspended_at), "
        "ended_reason = COALESCE(ended_reason, suspended_reason, "
        "'Suspended; closed by schema downgrade') "
        "WHERE status = 'suspended'"
    )
    op.drop_constraint("ck_engagement_initiated_by", "engagements", type_="check")
    op.drop_column("engagements", "initiated_by")
    op.drop_column("engagements", "suspended_reason")
    op.drop_column("engagements", "suspended_at")

    op.execute("DROP POLICY IF EXISTS engagement_invitation_lookup ON engagement_invitations")
    op.drop_table("engagement_invitations")

    op.execute("DROP POLICY IF EXISTS company_isolation ON user_entity_access")
    op.drop_table("user_entity_access")
