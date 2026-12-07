"""Give a filing a due date of its own, and a link to the allotment that caused it.

Both columns exist for the same gap. Until now ``allot_event`` cut the certificates
and stopped: PAS-3 had to be remembered and raised by hand, which is the single most
common way a perfectly good allotment turns into a late-filing penalty. The content
packs have carried ``compliance_meta.triggered_filings`` since Phase 2 with nothing
reading it.

``due_on`` — most filings inherit their deadline from the compliance item behind
them, whose rule computes it from the financial year. An event-triggered filing has
no calendar row to inherit from and its clock runs from the event: s.39(4) gives
thirty days from the *allotment*, not from anything the FY sweep knows about.

``capital_event_id`` — the thread back to the allotment, and the idempotency key.
Without it a second allotment run would raise a second PAS-3, and a firm looking at
two rows for one allotment has to work out which is real, which is worse than
having no row at all.

The same migration adds ESOP **exercise**, which Phase 5 left unmodelled: the grant
was recorded and the options could never become shares. Exercise is its own event
type pointing back at its grant through the new ``parent_event_id``, not a state of
the grant, because a scheme is exercised in tranches — different people, different
years — so one grant gives rise to many allotments and a grant that also tried to be
the allotment could only ever record the last one. It is also where PAS-3 falls due:
s.62(1)(b) confers a right to subscribe, and no shares exist until somebody takes
it up.

Revision ID: 0111_filing_due_and_event
Revises: 0110_practice_tasks_approvals
Create Date: 2026-09-23
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision: str = "0111_filing_due_and_event"
down_revision: Union[str, None] = "0110_practice_tasks_approvals"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("secretarial_filings", sa.Column("due_on", sa.Date(), nullable=True))
    op.add_column(
        "secretarial_filings",
        sa.Column(
            "capital_event_id",
            UUID(as_uuid=True),
            sa.ForeignKey("secretarial_capital_events.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    # The lookup `_prepare_triggered_filings` does before creating anything. Partial,
    # because the overwhelming majority of filings have no capital event behind them
    # and there is no reason to carry them in this index.
    op.create_index(
        "ix_secretarial_filings_capital_event",
        "secretarial_filings",
        ["capital_event_id", "form_code"],
        postgresql_where=sa.text("capital_event_id IS NOT NULL"),
    )

    # --- ESOP exercise ------------------------------------------------------------
    op.add_column(
        "secretarial_capital_events",
        sa.Column(
            "parent_event_id",
            UUID(as_uuid=True),
            sa.ForeignKey("secretarial_capital_events.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.create_index(
        "ix_secretarial_capital_events_parent",
        "secretarial_capital_events",
        ["parent_event_id"],
        postgresql_where=sa.text("parent_event_id IS NOT NULL"),
    )
    op.drop_constraint(
        "ck_secretarial_capital_event_type", "secretarial_capital_events", type_="check"
    )
    op.create_check_constraint(
        "ck_secretarial_capital_event_type",
        "secretarial_capital_events",
        "event_type IN ('right_issue', 'private_placement', 'preferential_allotment', "
        "'esop_grant', 'esop_exercise', 'bonus_issue', 'buyback', 'dividend')",
    )


def downgrade() -> None:
    # Exercises are allotted shares with certificates behind them, so they cannot be
    # deleted on the way down. Re-typing them as preferential allotments keeps the
    # rows readable under the old constraint and is the nearest true description:
    # shares issued to named people under a resolution, outside a rights offer.
    op.execute(
        "UPDATE secretarial_capital_events SET event_type = 'preferential_allotment' "
        "WHERE event_type = 'esop_exercise'"
    )
    op.drop_constraint(
        "ck_secretarial_capital_event_type", "secretarial_capital_events", type_="check"
    )
    op.create_check_constraint(
        "ck_secretarial_capital_event_type",
        "secretarial_capital_events",
        "event_type IN ('right_issue', 'private_placement', 'preferential_allotment', "
        "'esop_grant', 'bonus_issue', 'buyback', 'dividend')",
    )
    op.drop_index(
        "ix_secretarial_capital_events_parent", table_name="secretarial_capital_events"
    )
    op.drop_column("secretarial_capital_events", "parent_event_id")

    op.drop_index("ix_secretarial_filings_capital_event", table_name="secretarial_filings")
    op.drop_column("secretarial_filings", "capital_event_id")
    op.drop_column("secretarial_filings", "due_on")
