"""Agenda items: what happened to each item, who was interested, who dissented.

Minutes record more than whether a resolution passed (plan item 1.3):

* ``outcome``: ``passed`` or ``not_passed`` for a resolution, ``noted`` for an item the board only took
  note of, ``deferred`` or ``withdrawn``. ``is_passed`` is kept in step for a resolution, so everything
  that already reads it (the MGT-14 trigger, the CTC) keeps working.
* ``interests``: the directors interested in the item, each with whether they withdrew. s.184(2) bars an
  interested director from the discussion and the vote; a private company may let them take part after
  disclosure (G.S.R. 464(E), 5 June 2015). Interested directors who withdrew are not counted for the
  item's quorum (s.174(3)).
* ``dissents``: the directors who dissented from, or abstained on, the resolution. Board minutes name
  them (s.118(4)(b)).
* ``votes``: at a general meeting, how the votes were taken (show of hands, poll, e-voting, postal
  ballot) and the votes for, against and invalid. An ordinary resolution passes when the votes for
  exceed those against (s.114(1)); a special resolution needs at least three times as many (s.114(2)(c)).
  The results, the scrutinizer's report and the minutes read them.

Each list holds person ids with a small amount of detail, so the minutes, the checks and the editor
all read the same agenda row.

Revision ID: 0145_agenda_outcome
Revises: 0144_agenda_business
Create Date: 2026-12-25
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0145_agenda_outcome"
down_revision: Union[str, None] = "0144_agenda_business"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("secretarial_agenda_items", sa.Column("outcome", sa.String(20), nullable=True))
    op.add_column("secretarial_agenda_items", sa.Column("interests", postgresql.JSONB(), nullable=True))
    op.add_column("secretarial_agenda_items", sa.Column("dissents", postgresql.JSONB(), nullable=True))
    op.add_column("secretarial_agenda_items", sa.Column("votes", postgresql.JSONB(), nullable=True))
    # Existing rows: a recorded result becomes the matching outcome.
    op.execute(
        "UPDATE secretarial_agenda_items SET outcome = CASE WHEN is_passed THEN 'passed' ELSE 'not_passed' END "
        "WHERE is_passed IS NOT NULL"
    )
    op.create_check_constraint(
        "ck_secretarial_agenda_items_outcome",
        "secretarial_agenda_items",
        "outcome IS NULL OR outcome IN ('passed', 'not_passed', 'noted', 'deferred', 'withdrawn')",
    )


def downgrade() -> None:
    op.drop_constraint("ck_secretarial_agenda_items_outcome", "secretarial_agenda_items", type_="check")
    op.drop_column("secretarial_agenda_items", "votes")
    op.drop_column("secretarial_agenda_items", "dissents")
    op.drop_column("secretarial_agenda_items", "interests")
    op.drop_column("secretarial_agenda_items", "outcome")
