"""A capital event for increasing authorised share capital (so SH-7 is raised by it).

Revision ID: 0138_capital_increase_event
Revises: 0137_document_captures
Create Date: 2026-12-23
"""

from typing import Sequence, Union

from alembic import op

revision: str = "0138_capital_increase_event"
down_revision: Union[str, None] = "0137_document_captures"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_OLD = (
    "event_type IN ('right_issue', 'private_placement', 'preferential_allotment', "
    "'esop_grant', 'esop_exercise', 'bonus_issue', 'buyback', 'dividend')"
)
_NEW = (
    "event_type IN ('right_issue', 'private_placement', 'preferential_allotment', "
    "'esop_grant', 'esop_exercise', 'bonus_issue', 'buyback', 'dividend', 'capital_increase')"
)


def upgrade() -> None:
    op.drop_constraint("ck_secretarial_capital_event_type", "secretarial_capital_events", type_="check")
    op.create_check_constraint("ck_secretarial_capital_event_type", "secretarial_capital_events", _NEW)


def downgrade() -> None:
    # A capital increase has no shares behind it, so re-typing it as a dividend (the other
    # event with no allotment) keeps the row readable under the old constraint.
    op.execute(
        "UPDATE secretarial_capital_events SET event_type = 'dividend' WHERE event_type = 'capital_increase'"
    )
    op.drop_constraint("ck_secretarial_capital_event_type", "secretarial_capital_events", type_="check")
    op.create_check_constraint("ck_secretarial_capital_event_type", "secretarial_capital_events", _OLD)
