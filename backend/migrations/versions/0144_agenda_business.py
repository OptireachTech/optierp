"""Agenda items: ordinary or special business, and the explanatory statement (s.102).

At an annual general meeting the business is ordinary only for the four matters in s.102(2)(a):
the financial statements and reports, a dividend, directors retiring, and the auditors' appointment
and remuneration. Everything else, and everything at any other general meeting, is special business,
and the notice must annex a statement of the material facts for each item, including the concern or
interest of each director, manager and KMP and their relatives (s.102(1)).

The statement is its own column, not the item's body: the body is the note on the agenda that also
appears in the minutes, while the statement belongs only to the notice.

Revision ID: 0144_agenda_business
Revises: 0143_secretarial_demat
Create Date: 2026-12-25
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0144_agenda_business"
down_revision: Union[str, None] = "0143_secretarial_demat"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("secretarial_agenda_items", sa.Column("business", sa.String(10), nullable=True))
    op.add_column("secretarial_agenda_items", sa.Column("explanatory_statement", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("secretarial_agenda_items", "explanatory_statement")
    op.drop_column("secretarial_agenda_items", "business")
