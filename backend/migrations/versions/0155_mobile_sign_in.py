"""Sign-in by mobile number with a one-time code (docs/MOBILE_BACKEND_REQUIREMENTS_STATUS.md §3.1).

* ``auth_otp_codes``: one row per code sent to sign in; only a keyed hash of the code is kept.
  Personal, used before there is a session, so no row-level security (like ``refresh_tokens``).
* ``users.mobile_verified_via``: how the number was confirmed (``simulated`` / ``whatsapp``), so a
  number confirmed in development simulation is not trusted once real codes are switched on.
* ``uq_users_verified_mobile``: a confirmed number belongs to one person. Should two people already
  hold the same confirmed number, the earlier confirmation is cleared first (the later one stands).

Revision ID: 0155_mobile_sign_in
Revises: 0154_reminders
Create Date: 2026-12-28
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0155_mobile_sign_in"
down_revision: Union[str, None] = "0154_reminders"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_UUID = postgresql.UUID(as_uuid=True)
_TS = postgresql.TIMESTAMP(timezone=True)


def upgrade() -> None:
    op.add_column("users", sa.Column("mobile_verified_via", sa.String(20), nullable=True))
    op.execute(
        """
        UPDATE users u SET mobile_verified_at = NULL
         WHERE u.mobile_verified_at IS NOT NULL
           AND EXISTS (SELECT 1 FROM users o
                        WHERE o.mobile = u.mobile AND o.id <> u.id AND o.mobile_verified_at IS NOT NULL
                          AND (o.mobile_verified_at, o.id) > (u.mobile_verified_at, u.id))
        """
    )
    op.create_index(
        "uq_users_verified_mobile", "users", ["mobile"], unique=True,
        postgresql_where=sa.text("mobile_verified_at IS NOT NULL"),
    )

    op.create_table(
        "auth_otp_codes",
        sa.Column("id", _UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("creation", _TS, nullable=False, server_default=sa.text("now()")),
        sa.Column("phone", sa.String(20), nullable=False),
        sa.Column("user_id", _UUID, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("purpose", sa.String(20), nullable=False, server_default=sa.text("'sign_in'")),
        sa.Column("code_hash", sa.String(128), nullable=False),
        sa.Column("channel", sa.String(20), nullable=False),
        sa.Column("expires_at", _TS, nullable=False),
        sa.Column("attempts", sa.Integer, nullable=False, server_default=sa.text("0")),
        sa.Column("closed_at", _TS, nullable=True),
        sa.Column("closed_reason", sa.String(20), nullable=True),
        sa.Column("request_ip", sa.String(64), nullable=True),
        sa.Column("device_id", sa.String(64), nullable=True),
    )
    op.create_index("ix_auth_otp_codes_phone_creation", "auth_otp_codes", ["phone", "creation"])
    op.create_index("ix_auth_otp_codes_user_id", "auth_otp_codes", ["user_id"])

    # Grants follow the default privileges from 0001; repeated in case the role was created later.
    op.execute(
        """
        DO $$
        BEGIN
          IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'erp_app') THEN
            GRANT SELECT, INSERT, UPDATE, DELETE ON auth_otp_codes TO erp_app;
          END IF;
        END $$;
        """
    )


def downgrade() -> None:
    op.drop_index("ix_auth_otp_codes_user_id", table_name="auth_otp_codes")
    op.drop_index("ix_auth_otp_codes_phone_creation", table_name="auth_otp_codes")
    op.drop_table("auth_otp_codes")
    op.drop_index("uq_users_verified_mobile", table_name="users")
    op.drop_column("users", "mobile_verified_via")
