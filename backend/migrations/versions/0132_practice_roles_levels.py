"""CA/CS firm roles and per-client staff levels.

docs/USER_AND_ACCESS_MANAGEMENT_PLAN.md Phase 4 (§8).

Firm roles, alongside Partner (System Manager) and Practice Staff:

* **Practice Manager** sees every client and decides who works on which, through two
  permission-only doctypes (``All Practice Clients`` read, ``Client Assignment`` write) instead
  of being hard-wired to System Manager. Team and the firm's settings stay with partners.
* **Practice Article** works on assigned clients like Staff, at View or Prepare only.

Per-client level, ``practice_client_members.access_level`` (``view`` / ``prepare`` / ``full``;
existing assignments are ``full``, which is what they had). What each level projects:

* a managed client's books: **Practice Viewer** (reads, prints, reports), **Practice Preparer**
  (enters drafts; no submit, cancel, amend or delete), or Practice Accountant as before;
* a connected business: never more than the business consented to. ``engagements.member_levels``
  records each person's level, so the business sees it; at Prepare the bookkeeping rung becomes
  **Delegated CA Preparer** (bookkeeping without submit, cancel or amend).

The three new projected roles mirror the accounting managers' rows like Practice Accountant
(``scripts/seed.py`` ``_ROLE_MIRRORS``), so they keep up as modules add doctypes. New databases
get every row from the seed; ``tests/unit/test_role_classification.py`` keeps the two in step.

Revision ID: 0132_practice_roles_levels
Revises: 0131_company_role_customisations
Create Date: 2026-12-08
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0132_practice_roles_levels"
down_revision: Union[str, None] = "0131_company_role_customisations"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# name -> (description, kind, module, level, assignable)
ROLES = {
    "Practice Manager": ("Sees every client of the practice and decides who works on which; works on the "
                         "clients assigned to them.", "practice", "practice", None, True),
    "Practice Article": ("An article or trainee: works on the clients a partner or manager assigns, at View "
                         "or Prepare only.", "practice", "practice", None, True),
    "Practice Viewer": ("Projected into a managed client's books for a staff member at View: reads, prints "
                        "and reports. Not assigned by hand.", "projected", None, None, False),
    "Practice Preparer": ("Projected into a managed client's books for a staff member at Prepare: enters "
                          "drafts; cannot submit, cancel, amend or delete. Not assigned by hand.",
                          "projected", None, None, False),
    "Delegated CA Preparer": ("Engagement projection for a firm member at Prepare on a bookkeeping grant: "
                              "enters drafts in the client's books; cannot submit, cancel, amend or delete. "
                              "Not assigned by hand.", "delegated", None, None, False),
}

# role -> {actions: doctypes}
GRANTS: dict[str, dict[tuple[str, ...], tuple[str, ...]]] = {
    "Practice Manager": {
        ("read", "write", "report"): ("Practice Client",),
        ("read", "write"): ("Client Assignment",),
        ("read",): ("All Practice Clients", "Company"),
    },
    "Practice Article": {
        ("read", "write", "report"): ("Practice Client",),
        ("read",): ("Company",),
    },
}

# The accounting managers whose rows Practice Accountant mirrors (scripts/seed.py).
SOURCES = ("Accounts Manager", "Sales Manager", "Purchase Manager", "Stock Manager")
FLAGS = (
    "can_read", "can_write", "can_create", "can_delete", "can_submit", "can_cancel", "can_amend",
    "can_print", "can_email", "can_report", "can_read_pii", "can_read_restricted", "can_download",
    "can_export",
)
RETURN_DOCTYPES = ("GST Return", "TDS Return", "Income Tax Computation")
_UNDO = frozenset({"can_submit", "can_cancel", "can_amend", "can_delete"})
# target -> (flags dropped, doctypes skipped); the same as scripts/seed.py _ROLE_MIRRORS.
MIRRORS: dict[str, tuple[frozenset[str], tuple[str, ...]]] = {
    "Practice Preparer": (_UNDO | {"can_read_restricted"}, ()),
    "Practice Viewer": (_UNDO | {"can_read_restricted", "can_write", "can_create", "can_email"}, ()),
    "Delegated CA Preparer": (_UNDO | {"can_read_restricted"}, RETURN_DOCTYPES),
}


def grant_rows() -> set[tuple[str, str, frozenset[str]]]:
    return {
        (role, doctype, frozenset(actions))
        for role, by_actions in GRANTS.items()
        for actions, doctypes in by_actions.items()
        for doctype in doctypes
    }


def upgrade() -> None:
    for name, (description, kind, module, level, assignable) in ROLES.items():
        op.execute(
            sa.text(
                "INSERT INTO roles (id, name, description, is_system, kind, module, level, assignable) "
                "VALUES (gen_random_uuid(), :name, :description, true, :kind, :module, :level, :assignable) "
                "ON CONFLICT (name) DO UPDATE SET kind = EXCLUDED.kind, module = EXCLUDED.module, "
                "level = EXCLUDED.level, assignable = EXCLUDED.assignable"
            ).bindparams(name=name, description=description, kind=kind, module=module, level=level,
                         assignable=assignable)
        )
    for role, doctype, actions in sorted(grant_rows(), key=lambda r: (r[0], r[1])):
        flags = sorted(f"can_{a}" for a in actions)
        op.execute(
            sa.text(
                f"INSERT INTO role_permissions (id, role, doctype, company_id, {', '.join(flags)}) "
                f"SELECT gen_random_uuid(), :role, :doctype, NULL, {', '.join('true' for _ in flags)} "
                "WHERE NOT EXISTS (SELECT 1 FROM role_permissions WHERE role = :role AND doctype = :doctype "
                "AND company_id IS NULL)"
            ).bindparams(role=role, doctype=doctype)
        )
    for target, (drop, skip) in MIRRORS.items():
        kept = [f for f in FLAGS if f not in drop]
        op.execute(
            sa.text(
                f"INSERT INTO role_permissions (id, role, doctype, company_id, {', '.join(kept)}) "
                f"SELECT gen_random_uuid(), :target, s.doctype, NULL, "
                f"{', '.join(f'bool_or(s.{f})' for f in kept)} "
                "FROM role_permissions s WHERE s.role IN :sources AND s.company_id IS NULL "
                "AND s.doctype NOT IN :skip AND NOT EXISTS (SELECT 1 FROM role_permissions t "
                "WHERE t.role = :target AND t.doctype = s.doctype AND t.company_id IS NULL) "
                f"GROUP BY s.doctype HAVING {' OR '.join(f'bool_or(s.{f})' for f in kept)}"
            ).bindparams(
                sa.bindparam("sources", value=SOURCES, expanding=True),
                sa.bindparam("skip", value=skip or ("",), expanding=True),
                target=target,
            )
        )

    op.add_column(
        "practice_client_members",
        sa.Column("access_level", sa.String(10), nullable=False, server_default=sa.text("'full'")),
    )
    op.create_check_constraint(
        "ck_practice_client_member_level", "practice_client_members",
        "access_level IN ('view', 'prepare', 'full')",
    )
    op.add_column(
        "engagements",
        sa.Column("member_levels", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
    )


def downgrade() -> None:
    op.drop_column("engagements", "member_levels")
    op.drop_constraint("ck_practice_client_member_level", "practice_client_members", type_="check")
    op.drop_column("practice_client_members", "access_level")
    names = tuple(ROLES)
    for table, column in (("role_permissions", "role"), ("user_roles", "role"), ("roles", "name")):
        op.execute(sa.text(f"DELETE FROM {table} WHERE {column} IN :names").bindparams(
            sa.bindparam("names", value=names, expanding=True)))
