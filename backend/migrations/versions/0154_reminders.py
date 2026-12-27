"""Reminders and notifications (docs/REMINDERS_AND_NOTIFICATIONS_PLAN.md §8.5).

* ``notifications`` gains the reminder fields (category, link, stage, resolved, snooze...) and one
  live row per person + type + record (``uq_notifications_live``). A second, permissive policy lets
  a person read and update **their own** rows in every company when the session names them in
  ``app.notify_user_id`` (the bell across companies); ``company_isolation`` still applies otherwise.
* Personal tables (no row-level security, like ``device_tokens``): ``reminder_preferences``,
  ``reminder_user_settings``, ``reminder_mutes``.
* Company tables (company isolation, forced): ``reminder_company_settings``, ``reminder_deliveries``,
  ``statutory_filing_marks``, ``reminder_channel_usage``.
* WhatsApp-ready, switched off: ``whatsapp_consents``, ``users.mobile``,
  ``secretarial_client_requests.recipient_mobile``, ``customers.reminder_email`` / ``reminder_mobile``.

0153 is reserved for the statutory-registers work of the secretarial workbench plan, so this follows
0152 directly; whichever lands second re-points its ``down_revision``.

Revision ID: 0154_reminders
Revises: 0152_practice_time_fees
Create Date: 2026-12-26
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0154_reminders"
down_revision: Union[str, None] = "0152_practice_time_fees"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_CURRENT = "NULLIF(current_setting('app.company_id', true), '')::uuid"
_UUID = postgresql.UUID(as_uuid=True)
_TS = postgresql.TIMESTAMP(timezone=True)

_COMPANY_TABLES = (
    "reminder_company_settings",
    "reminder_deliveries",
    "statutory_filing_marks",
    "reminder_channel_usage",
)


def _id() -> sa.Column:
    return sa.Column("id", _UUID, primary_key=True, server_default=sa.text("gen_random_uuid()"))


def _times() -> list[sa.Column]:
    return [
        sa.Column("creation", _TS, nullable=False, server_default=sa.func.now()),
        sa.Column("modified", _TS, nullable=False, server_default=sa.func.now()),
    ]


def _document() -> list[sa.Column]:
    return [
        _id(),
        *_times(),
        sa.Column("docstatus", sa.SmallInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("owner", _UUID, sa.ForeignKey("users.id"), nullable=True),
        sa.Column("modified_by", _UUID, sa.ForeignKey("users.id"), nullable=True),
    ]


def _company() -> sa.Column:
    return sa.Column("company_id", _UUID, sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False)


def upgrade() -> None:
    # --- notifications ----------------------------------------------------------------------
    op.alter_column("notifications", "kind", type_=sa.String(60), existing_type=sa.String(40), existing_nullable=False)
    for column in (
        sa.Column("category", sa.String(20)),
        sa.Column("priority", sa.String(10), nullable=False, server_default=sa.text("'normal'")),
        sa.Column("link", postgresql.JSONB()),
        sa.Column("actions", postgresql.JSONB()),
        sa.Column("record_key", sa.String(200)),
        sa.Column("group_count", sa.Integer()),
        sa.Column("due_on", sa.Date()),
        sa.Column("stage", sa.String(40)),
        sa.Column("why", sa.Text()),
        sa.Column("resolved_at", _TS),
        sa.Column("resolved_reason", sa.String(200)),
        sa.Column("snoozed_until", _TS),
        sa.Column("email_mode", sa.String(10)),
        sa.Column("updated_at", _TS, nullable=False, server_default=sa.func.now()),
    ):
        op.add_column("notifications", column)
    op.execute("UPDATE notifications SET updated_at = creation")
    op.create_index("ix_notifications_user_updated", "notifications", ["user_id", "updated_at"])
    op.create_index(
        "uq_notifications_live", "notifications", ["company_id", "user_id", "kind", "record_key"], unique=True,
        postgresql_where=sa.text("record_key IS NOT NULL"),
    )
    op.execute(
        "CREATE POLICY own_notifications ON notifications "
        "USING (user_id = NULLIF(current_setting('app.notify_user_id', true), '')::uuid)"
    )

    # --- personal tables ----------------------------------------------------------------------
    op.create_table(
        "reminder_preferences",
        _id(),
        *_times(),
        sa.Column("user_id", _UUID, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("company_id", _UUID, sa.ForeignKey("companies.id", ondelete="CASCADE")),
        sa.Column("type_key", sa.String(60), nullable=False),
        sa.Column("enabled", sa.Boolean()),
        sa.Column("channels", postgresql.JSONB()),
        sa.Column("scope", sa.String(10)),
        sa.Column("before_days", postgresql.JSONB()),
        sa.Column("after_days", postgresql.JSONB()),
        sa.Column("repeat_every_days", sa.Integer()),
        sa.CheckConstraint("scope IS NULL OR scope IN ('mine', 'all')", name="ck_reminder_pref_scope"),
    )
    op.create_index("ix_reminder_preferences_user_id", "reminder_preferences", ["user_id"])
    op.create_index("uq_reminder_pref_all", "reminder_preferences", ["user_id", "type_key"], unique=True,
                    postgresql_where=sa.text("company_id IS NULL"))
    op.create_index("uq_reminder_pref_company", "reminder_preferences", ["user_id", "company_id", "type_key"],
                    unique=True, postgresql_where=sa.text("company_id IS NOT NULL"))

    op.create_table(
        "reminder_user_settings",
        _id(),
        *_times(),
        sa.Column("user_id", _UUID, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("paused_until", sa.Date()),
        sa.Column("digest_enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("digest_time", sa.String(5), nullable=False, server_default=sa.text("'09:00'")),
        sa.Column("quiet_from", sa.String(5), nullable=False, server_default=sa.text("'21:00'")),
        sa.Column("quiet_to", sa.String(5), nullable=False, server_default=sa.text("'08:00'")),
        sa.Column("lock_screen_details", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("last_digest_at", _TS),
        sa.Column("whatsapp_opt_in", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("pending_mobile", sa.String(20)),
        sa.Column("mobile_code_hash", sa.String(128)),
        sa.Column("mobile_code_expires_at", _TS),
        sa.Column("mobile_code_attempts", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.UniqueConstraint("user_id", name="uq_reminder_user_settings_user"),
    )

    op.create_table(
        "reminder_mutes",
        _id(),
        *_times(),
        sa.Column("user_id", _UUID, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("company_id", _UUID, sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("type_key", sa.String(60)),
        sa.Column("record_key", sa.String(200), nullable=False),
        sa.Column("until", _TS),
        sa.Column("label", sa.String(200)),
        sa.Column("notification_id", _UUID),
        sa.CheckConstraint("kind IN ('mute', 'snooze')", name="ck_reminder_mutes_kind"),
    )
    op.create_index("ix_reminder_mutes_user", "reminder_mutes", ["user_id", "company_id"])

    op.create_table(
        "whatsapp_consents",
        _id(),
        *_times(),
        sa.Column("company_id", _UUID, sa.ForeignKey("companies.id", ondelete="CASCADE")),
        sa.Column("number", sa.String(20), nullable=False),
        sa.Column("subject_kind", sa.String(20), nullable=False),
        sa.Column("subject_id", _UUID),
        sa.Column("opted_in_at", _TS),
        sa.Column("how", sa.String(40)),
        sa.Column("opted_out_at", _TS),
    )
    op.create_index("ix_whatsapp_consents_number", "whatsapp_consents", ["number"])
    # A customer's or client contact's consent is the company's record; a team member's own (no
    # company) follows the person.
    op.execute("ALTER TABLE whatsapp_consents ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE whatsapp_consents FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY company_isolation ON whatsapp_consents USING (company_id IS NULL OR company_id = {_CURRENT})")

    # --- company tables ---------------------------------------------------------------------
    op.create_table(
        "reminder_company_settings",
        *_document(),
        _company(),
        sa.Column("compulsory", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("request_schedule", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("customer_reminders", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.UniqueConstraint("company_id", name="uq_reminder_company_settings"),
    )
    op.create_index("ix_reminder_company_settings_company_id", "reminder_company_settings", ["company_id"])

    op.create_table(
        "reminder_deliveries",
        _id(),
        sa.Column("creation", _TS, nullable=False, server_default=sa.func.now()),
        _company(),
        sa.Column("sent_on", sa.Date(), nullable=False),
        sa.Column("type_key", sa.String(60), nullable=False),
        sa.Column("record_key", sa.String(200), nullable=False),
        sa.Column("stage", sa.String(40), nullable=False),
        sa.Column("recipient", sa.String(200), nullable=False),
        sa.Column("recipient_user_id", _UUID),
        sa.Column("channel", sa.String(20), nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("reason", sa.Text()),
        sa.Column("notification_id", _UUID),
        sa.Column("email_log_id", _UUID),
        sa.Column("provider_message_id", sa.String(120)),
        sa.Column("delivered_at", _TS),
        sa.Column("read_at", _TS),
        sa.Column("cost_category", sa.String(20)),
        sa.UniqueConstraint(
            "company_id", "type_key", "record_key", "stage", "recipient", "channel", name="uq_reminder_delivery"
        ),
        sa.CheckConstraint(
            "status IN ('sent', 'failed', 'skipped', 'digest', 'nobody')", name="ck_reminder_deliveries_status"
        ),
    )
    op.create_index("ix_reminder_deliveries_company_id", "reminder_deliveries", ["company_id"])
    op.create_index("ix_reminder_deliveries_company_created", "reminder_deliveries", ["company_id", "creation"])

    op.create_table(
        "statutory_filing_marks",
        *_document(),
        _company(),
        sa.Column("obligation_key", sa.String(40), nullable=False),
        sa.Column("filed_on", sa.Date(), nullable=False),
        sa.Column("reference", sa.String(80)),
        sa.UniqueConstraint("company_id", "obligation_key", name="uq_statutory_filing_mark"),
    )
    op.create_index("ix_statutory_filing_marks_company_id", "statutory_filing_marks", ["company_id"])

    op.create_table(
        "reminder_channel_usage",
        _id(),
        _company(),
        sa.Column("channel", sa.String(20), nullable=False),
        sa.Column("month", sa.String(7), nullable=False),
        sa.Column("sent", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("cap", sa.Integer()),
        sa.Column("warned_at", _TS),
        sa.UniqueConstraint("company_id", "channel", "month", name="uq_reminder_channel_usage"),
    )
    op.create_index("ix_reminder_channel_usage_company_id", "reminder_channel_usage", ["company_id"])

    for table in _COMPANY_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY company_isolation ON {table} USING (company_id = {_CURRENT})")

    # --- WhatsApp-ready contact columns ------------------------------------------------------
    op.add_column("users", sa.Column("mobile", sa.String(20)))
    op.add_column("users", sa.Column("mobile_verified_at", _TS))
    op.add_column("secretarial_client_requests", sa.Column("recipient_mobile", sa.String(20)))
    op.add_column("customers", sa.Column("reminder_email", sa.String(140)))
    op.add_column("customers", sa.Column("reminder_mobile", sa.String(20)))

    # The application role reads and writes the new tables like every other (grants follow the
    # default privileges set up in 0001; repeat them in case a deployment created the role later).
    op.execute(
        """
        DO $$
        BEGIN
          IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'erp_app') THEN
            GRANT SELECT, INSERT, UPDATE, DELETE ON
              reminder_preferences, reminder_user_settings, reminder_mutes, whatsapp_consents,
              reminder_company_settings, reminder_deliveries, statutory_filing_marks, reminder_channel_usage
            TO erp_app;
          END IF;
        END $$;
        """
    )


def downgrade() -> None:
    op.drop_column("customers", "reminder_mobile")
    op.drop_column("customers", "reminder_email")
    op.drop_column("secretarial_client_requests", "recipient_mobile")
    op.drop_column("users", "mobile_verified_at")
    op.drop_column("users", "mobile")
    for table in _COMPANY_TABLES:
        op.execute(f"DROP POLICY IF EXISTS company_isolation ON {table}")
    op.execute("DROP POLICY IF EXISTS company_isolation ON whatsapp_consents")
    for table in ("reminder_channel_usage", "statutory_filing_marks", "reminder_deliveries",
                  "reminder_company_settings", "whatsapp_consents", "reminder_mutes", "reminder_user_settings",
                  "reminder_preferences"):
        op.drop_table(table)
    op.execute("DROP POLICY IF EXISTS own_notifications ON notifications")
    op.drop_index("uq_notifications_live", table_name="notifications")
    op.drop_index("ix_notifications_user_updated", table_name="notifications")
    for column in ("updated_at", "email_mode", "snoozed_until", "resolved_reason", "resolved_at", "why", "stage", "due_on",
                   "group_count", "record_key", "actions", "link", "priority", "category"):
        op.drop_column("notifications", column)
    op.alter_column("notifications", "kind", type_=sa.String(40), existing_type=sa.String(60), existing_nullable=False)
