"""CSR-2 applies by the s.135 thresholds, not to every company.

The shipped CSR-2 rule carried the Phase 1 static filter (``kinds: [company]``) and a note
saying Phase 4 would evaluate the thresholds from the company's figures. Phase 4 built the
engine -- and the marquee example in ``docs/SECRETARIAL_GAP_AND_PLAN.md`` is exactly this rule --
but the seeded data was never upgraded, so every company, however small, was told it owed a CSR
report, and the applicability panel had no real rule to demonstrate.

This updates the system catalogue row **only where it still holds the old static value**, so a
tenant or reviewer who has already changed it is left alone. It touches the machine-evaluated
applicability and the explanatory note, not the rule's title, form, section or due date.

The rule remains subject to the publish gate: a fresh database seeds it as a draft, and someone
qualified still has to approve it under their own name. On a database where it was already
published (with a placeholder reviewer, in demos), the reviewer should re-confirm.

Revision ID: 0116_csr2_applicability
Revises: 0115_entity_transfer_offers
Create Date: 2026-09-25
"""

from typing import Sequence, Union

from alembic import op

revision: str = "0116_csr2_applicability"
down_revision: Union[str, None] = "0115_entity_transfer_offers"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_OLD = '{"kinds": ["company"]}'
_NEW = (
    '{"all": [{"eq": ["entity.kind", "company"]}, {"any": ['
    '{"gte": ["facts.net_worth", 5000000000]}, '
    '{"gte": ["facts.turnover", 10000000000]}, '
    '{"gte": ["facts.net_profit", 50000000]}]}]}'
)
_NOTE_NEW = (
    "s.135(1) threshold: net worth of Rs 500 crore or more, turnover of Rs 1,000 crore or more, or "
    "net profit of Rs 5 crore or more. Evaluated against the figures entered for the financial year "
    "being generated; the Act tests the immediately preceding year, so enter (or confirm) the figures "
    "accordingly. Where a figure is missing the obligation is added and flagged for a human rather "
    "than silently exempted. Reviewer to confirm the wording before publishing."
)
_NOTE_OLD = (
    "Applicability is threshold-driven (net worth, turnover or net profit). Phase 1 flags it for "
    "every company; Phase 4 evaluates the thresholds from ledger facts."
)


def upgrade() -> None:
    op.execute(
        f"UPDATE secretarial_compliance_rules SET applicability = '{_NEW}'::jsonb, "
        f"penalty_note = '{_NOTE_NEW}' "
        f"WHERE code = 'CSR-2' AND company_id IS NULL AND applicability = '{_OLD}'::jsonb"
    )


def downgrade() -> None:
    op.execute(
        f"UPDATE secretarial_compliance_rules SET applicability = '{_OLD}'::jsonb, "
        f"penalty_note = '{_NOTE_OLD}' "
        f"WHERE code = 'CSR-2' AND company_id IS NULL AND applicability = '{_NEW}'::jsonb"
    )
