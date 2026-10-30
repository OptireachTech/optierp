"""Keep an approval's decision after it has been relied on.

``guard()`` originally spent an approval by setting ``status = 'withdrawn'`` and
overwriting ``decision_note`` with "Used". That destroyed the checker's own note and
moved the row out of the approved history, so the moment a second signature was
relied upon it stopped being visible as one. An approval trail that erases itself
when used is not a trail.

``used`` is the missing state: granted, then relied on. The checker's decision,
note and timestamp all survive it.

Revision ID: 0114_approval_used_status
Revises: 0113_client_portal
Create Date: 2026-09-23
"""

from typing import Sequence, Union

from alembic import op

revision: str = "0114_approval_used_status"
down_revision: Union[str, None] = "0113_client_portal"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_constraint("ck_secretarial_approval_status", "secretarial_approvals", type_="check")
    op.create_check_constraint(
        "ck_secretarial_approval_status",
        "secretarial_approvals",
        "status IN ('pending', 'approved', 'used', 'rejected', 'withdrawn')",
    )
    # A used approval was decided by somebody, exactly like an approved one.
    op.drop_constraint("ck_secretarial_approval_decider", "secretarial_approvals", type_="check")
    op.create_check_constraint(
        "ck_secretarial_approval_decider",
        "secretarial_approvals",
        "status NOT IN ('approved', 'used', 'rejected') OR decided_by IS NOT NULL",
    )


def downgrade() -> None:
    # `used` does not exist below this revision; `approved` is its nearest truthful
    # description (it was granted, and the older code cannot represent "and spent").
    op.execute("UPDATE secretarial_approvals SET status = 'approved' WHERE status = 'used'")
    op.drop_constraint("ck_secretarial_approval_decider", "secretarial_approvals", type_="check")
    op.create_check_constraint(
        "ck_secretarial_approval_decider",
        "secretarial_approvals",
        "status NOT IN ('approved', 'rejected') OR decided_by IS NOT NULL",
    )
    op.drop_constraint("ck_secretarial_approval_status", "secretarial_approvals", type_="check")
    op.create_check_constraint(
        "ck_secretarial_approval_status",
        "secretarial_approvals",
        "status IN ('pending', 'approved', 'rejected', 'withdrawn')",
    )
