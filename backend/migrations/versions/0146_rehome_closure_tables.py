"""Entity hand-over: the move policy for tables added to the entity's graph after 0115.

0115 granted the narrow ``entity_transfer_in`` / ``entity_transfer_out`` policy pair to every
table in an entity's graph, as a literal list. ``secretarial_circulation_comments`` (0139,
comments on a draft agenda) joined the graph later without it. The ORM closure plans to move
its rows, and PostgreSQL then refuses ``UPDATE ... SET company_id = <other tenant>`` under the
ordinary ``company_isolation`` policy: handing over an entity whose draft agenda had any
comment failed outright. Caught by ``test_ownership_closure``, which compares the closure
with 0115's list plus every later ``REHOME_ADDED``.

The policies are exactly 0115's, so a later table follows the same pattern: a new migration
with its own ``REHOME_ADDED`` list.

Revision ID: 0146_rehome_closure_tables
Revises: 0145_agenda_outcome
Create Date: 2026-12-25
"""

from typing import Sequence, Union

from alembic import op

revision: str = "0146_rehome_closure_tables"
down_revision: Union[str, None] = "0145_agenda_outcome"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_CURRENT = "NULLIF(current_setting('app.company_id', true), '')::uuid"
_DEST = "NULLIF(current_setting('app.transfer_to', true), '')::uuid"

# A literal on purpose, like 0115's REHOME_TABLES: a migration must not import application code.
REHOME_ADDED = [
    "secretarial_circulation_comments",
]


def upgrade() -> None:
    for table in REHOME_ADDED:
        op.execute(f"DROP POLICY IF EXISTS entity_transfer_in ON {table}")
        op.execute(f"DROP POLICY IF EXISTS entity_transfer_out ON {table}")
        op.execute(f"CREATE POLICY entity_transfer_in ON {table} FOR SELECT USING (company_id = {_DEST})")
        op.execute(
            f"CREATE POLICY entity_transfer_out ON {table} FOR UPDATE "
            f"USING (company_id = {_CURRENT}) WITH CHECK (company_id = {_DEST})"
        )


def downgrade() -> None:
    for table in REHOME_ADDED:
        op.execute(f"DROP POLICY IF EXISTS entity_transfer_out ON {table}")
        op.execute(f"DROP POLICY IF EXISTS entity_transfer_in ON {table}")
