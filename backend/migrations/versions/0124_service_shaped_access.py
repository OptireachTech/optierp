"""Services that mean something (docs/CA_CS_ADVISOR_CONSENT_PLAN.md, Phase 3).

Until now every books-family service projected the same full-bookkeeping rung, so a business
that chose "GST returns" gave its advisor the right to post entries. From here:

* **Two permission doctypes** gate the return screens, which used to ride on invoice
  permissions: ``GST Return`` (GSTR-1/3B, IFF, CMP-08, GSTR-4, GSTR-2B reconciliation) and
  ``TDS Return`` (26Q, 16A). Every non-delegated role that could open them before (it held
  ``report`` on Sales or Purchase Invoice) keeps that, copied here, company-scoped rows
  included, so nobody loses a screen. scripts/seed.py declares the same for new databases.
* **Three delegated roles**, one per service: ``Delegated GST Returns``, ``Delegated TDS
  Returns`` and ``Delegated Income Tax``. An engagement projects the one for each service the
  owner chose, on top of the read rung (``ledger_read``). Only "Bookkeeping" projects the
  write rung.
* ``Delegated CA Bookkeeping`` no longer carries income-tax work: bookkeeping alone is not a
  consent to file returns. Live grants that include the income-tax, GST or TDS service get
  the matching new role here, so no current advisor loses what was consented.
* ``engagements.renewal_notified_at``: the 30-day notice before an end date is sent once.
* ``engagement_invitations.amends_engagement_id``: a request that adds services to a live
  engagement instead of creating one.

Revision ID: 0124_service_shaped_access
Revises: 0123_advisor_appointments
Create Date: 2026-12-03
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision: str = "0124_service_shaped_access"
down_revision: Union[str, None] = "0123_advisor_appointments"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

ROLES = (
    ("Delegated GST Returns", "Engagement projection: prepare GST returns and the GSTR-2B reconciliation, with "
                              "read access to the books. Not assigned by hand."),
    ("Delegated TDS Returns", "Engagement projection: prepare TDS returns (26Q, 16A), with read access to the "
                              "books. Not assigned by hand."),
    ("Delegated Income Tax", "Engagement projection: prepare the income-tax computation and return, with read "
                             "access to the books. Not assigned by hand."),
)
SERVICE_ROLES = (("gst", "Delegated GST Returns"), ("tds", "Delegated TDS Returns"), ("itr", "Delegated Income Tax"))
# What each new delegated role may do. Mirrored in scripts/seed.py.
GRANTS = (
    ("Delegated GST Returns", "GST Return", ("read", "report")),
    ("Delegated TDS Returns", "TDS Return", ("read", "report")),
    ("Delegated Income Tax", "Income Tax Computation", ("read", "write", "create", "submit", "report")),
)


def _grant(role: str, doctype: str, actions: tuple[str, ...]) -> None:
    flags = ", ".join(f"can_{a}" for a in actions)
    values = ", ".join("true" for _ in actions)
    op.execute(
        sa.text(
            f"INSERT INTO role_permissions (id, role, doctype, company_id, {flags}) "
            f"SELECT gen_random_uuid(), :role, :doctype, NULL, {values} "
            "WHERE NOT EXISTS (SELECT 1 FROM role_permissions WHERE role = :role AND doctype = :doctype "
            "AND company_id IS NULL)"
        ).bindparams(role=role, doctype=doctype)
    )


def upgrade() -> None:
    for name, description in ROLES:
        op.execute(
            sa.text(
                "INSERT INTO roles (id, name, description, is_system) "
                "VALUES (gen_random_uuid(), :n, :d, true) ON CONFLICT (name) DO NOTHING"
            ).bindparams(n=name, d=description)
        )

    # Whoever could open a return screen through an invoice permission keeps it. Delegated
    # roles are left out on purpose: for an advisor, the return is a service of its own.
    for target, source in (("GST Return", "Sales Invoice"), ("GST Return", "Purchase Invoice"),
                           ("TDS Return", "Purchase Invoice")):
        op.execute(
            sa.text(
                "INSERT INTO role_permissions (id, role, doctype, company_id, can_read, can_report) "
                "SELECT gen_random_uuid(), rp.role, :target, rp.company_id, true, true "
                "FROM role_permissions rp "
                "WHERE rp.doctype = :source AND rp.can_report AND rp.role NOT LIKE 'Delegated %' "
                "AND NOT EXISTS (SELECT 1 FROM role_permissions x WHERE x.role = rp.role AND x.doctype = :target "
                "AND x.company_id IS NOT DISTINCT FROM rp.company_id)"
            ).bindparams(target=target, source=source)
        )
    for role, doctype, actions in GRANTS:
        _grant(role, doctype, actions)

    # Bookkeeping alone is not a consent to income-tax work.
    op.execute("DELETE FROM role_permissions WHERE role = 'Delegated CA Bookkeeping' "
               "AND doctype IN ('Income Tax Computation', 'GST Return', 'TDS Return')")

    op.add_column("engagements", sa.Column("renewal_notified_at", sa.TIMESTAMP(timezone=True), nullable=True))
    op.add_column("engagement_invitations", sa.Column(
        "amends_engagement_id", UUID(as_uuid=True), sa.ForeignKey("engagements.id", ondelete="SET NULL"),
        nullable=True))

    # Live grants that include a return service get its role now, so nobody loses what the
    # owner consented to. engagements forces RLS with no unscoped reading, so the owner role
    # lifts FORCE for these two statements only.
    op.execute("ALTER TABLE engagements NO FORCE ROW LEVEL SECURITY")
    for service, role in SERVICE_ROLES:
        op.execute(
            sa.text(
                "INSERT INTO user_roles (id, user_id, role, company_id) "
                "SELECT gen_random_uuid(), u.value::uuid, :role, e.client_company_id "
                "FROM engagements e CROSS JOIN LATERAL jsonb_array_elements_text(e.granted_user_ids) AS u(value) "
                "WHERE e.status = 'active' AND e.scope IN ('accounting', 'both') AND e.services ? :service "
                "ON CONFLICT ON CONSTRAINT uq_user_role_company DO NOTHING"
            ).bindparams(role=role, service=service)
        )
        op.execute(
            sa.text(
                "UPDATE engagements SET projected_roles = COALESCE(projected_roles, '[]'::jsonb) || to_jsonb(:role) "
                "WHERE status = 'active' AND scope IN ('accounting', 'both') AND services ? :service "
                "AND NOT COALESCE(projected_roles, '[]'::jsonb) ? :role"
            ).bindparams(role=role, service=service)
        )
    op.execute("ALTER TABLE engagements FORCE ROW LEVEL SECURITY")


def downgrade() -> None:
    op.drop_column("engagement_invitations", "amends_engagement_id")
    op.drop_column("engagements", "renewal_notified_at")
    names = tuple(r for r, _ in ROLES)
    op.execute(sa.text("DELETE FROM user_roles WHERE role IN :names").bindparams(
        sa.bindparam("names", value=names, expanding=True)))
    op.execute(sa.text("DELETE FROM role_permissions WHERE role IN :names OR doctype IN ('GST Return', 'TDS Return')")
               .bindparams(sa.bindparam("names", value=names, expanding=True)))
    op.execute(sa.text("DELETE FROM roles WHERE name IN :names").bindparams(
        sa.bindparam("names", value=names, expanding=True)))
    # Income-tax work returns to the bookkeeping rung (as scripts/seed.py's mirror gave it).
    op.execute(
        "INSERT INTO role_permissions (id, role, doctype, company_id, can_read, can_write, can_create, can_submit, "
        "can_report) SELECT gen_random_uuid(), 'Delegated CA Bookkeeping', 'Income Tax Computation', NULL, "
        "true, true, true, true, true WHERE NOT EXISTS (SELECT 1 FROM role_permissions WHERE "
        "role = 'Delegated CA Bookkeeping' AND doctype = 'Income Tax Computation' AND company_id IS NULL)"
    )
