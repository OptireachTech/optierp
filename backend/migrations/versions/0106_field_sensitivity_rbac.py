"""Privacy Phase 1 — field-level RBAC gates on role_permissions.

Current RBAC (``role_permissions``: role x doctype x action, plus ``if_owner`` —
``app/core/permissions.py``) is doctype-level only: a role with ``read`` on Customer
gets every column back, PAN and bank details included. This adds two gate flags,
checked in addition to ``can_read`` rather than instead of it:

- ``can_read_pii`` — may see Tier-2 fields (email, phone, address, PAN, bank/IBAN)
  tagged ``sensitivity="pii"`` on a ``FieldSpec`` (``app/registry/base.py``).
- ``can_read_restricted`` — may see Tier-3 fields (KYC, DIN, DOB, identity documents)
  tagged ``sensitivity="restricted"``; every such read is also audit-logged
  (``app/services/audit.py::log_read``).

Both default false: existing roles keep seeing Tier-1 data exactly as before and
gain Tier-2/3 visibility only once explicitly granted — see
``docs/DATA_PRIVACY_ARCHITECTURE.md`` §4 and ``docs/PRIVACY_IMPLEMENTATION_PLAN.md``
Phase 1.

Revision ID: 0106_field_sensitivity_rbac
Revises: 0105_quality_inspection_rls
Create Date: 2026-09-17
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0106_field_sensitivity_rbac"
down_revision: Union[str, None] = "0105_quality_inspection_rls"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "role_permissions",
        sa.Column("can_read_pii", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.add_column(
        "role_permissions",
        sa.Column("can_read_restricted", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )


def downgrade() -> None:
    op.drop_column("role_permissions", "can_read_restricted")
    op.drop_column("role_permissions", "can_read_pii")
