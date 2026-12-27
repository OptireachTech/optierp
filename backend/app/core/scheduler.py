"""APScheduler setup + job registry (Section 4.6).

Jobs register themselves by appending to SCHEDULED_JOBS; later modules
(stock reorder, depreciation posting, SLA checks, ...) add entries as they
are migrated. Job functions are referenced by dotted path so the registry
stays import-light.
"""

import importlib
from collections.abc import Callable
from typing import Any

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from app.core.logging import get_logger

logger = get_logger(__name__)

# trigger kwargs follow APScheduler cron/interval semantics
SCHEDULED_JOBS: list[dict[str, Any]] = [
    # Generate due Subscription invoices (idempotent; never double-bills a period).
    {"func": "app.jobs.subscription.process_subscriptions", "trigger": "cron", "hour": 2},
    # Post due asset depreciation (idempotent; never double-books a period).
    {"func": "app.jobs.assets.process_depreciation", "trigger": "cron", "hour": 3},
    # Advance-tax shortfall reminders (idempotent via tax_compliance_reminders).
    {"func": "app.jobs.tax_reminders.process_tax_reminders", "trigger": "cron", "hour": 7},
    # Secretarial: roll compliance statuses, chase ROC deadlines, refresh practice
    # rosters (idempotent via secretarial_compliance_reminders).
    {"func": "app.jobs.secretarial_reminders.run_nightly", "trigger": "cron", "hour": 8},
    # Practice access requests: remind owners after 3 days, expire after 14 (idempotent
    # via reminded_at and the status change).
    {"func": "app.jobs.advisor_requests.run_daily", "trigger": "cron", "hour": 9},
    # Advisor access with an end date: end it the day after, and send the 30-day notice
    # once (idempotent via renewal_notified_at and the status change).
    {"func": "app.services.practice.engagement_changes.run_terms", "trigger": "cron", "hour": 9, "minute": 5},
    # Retire Tally imports whose background run stopped beating (idempotent;
    # only touches sessions stuck in "Importing" past the heartbeat timeout).
    {"func": "app.jobs.migration_reaper.run_reaper", "trigger": "interval", "minutes": 10},
    # Same for document captures stuck in uploaded / processing.
    {"func": "app.jobs.capture_reaper.run_reaper", "trigger": "interval", "minutes": 10},
    # Remove the images of captures nobody saved, once CAPTURE_UNSAVED_RETENTION_DAYS is set (0 = keep).
    {"func": "app.jobs.capture_retention.run_retention", "trigger": "cron", "hour": 3, "minute": 30},
    # Reminders and notifications (docs/REMINDERS_AND_NOTIFICATIONS_PLAN.md §8.6). Idempotent via
    # the delivery log's unique key; each takes an advisory lock so two servers don't both run it.
    {"func": "app.jobs.reminders.run_daily", "trigger": "cron", "hour": 7, "timezone": "Asia/Kolkata"},
    {"func": "app.jobs.reminders.wake_snoozed", "trigger": "interval", "minutes": 5},
    {"func": "app.jobs.reminders.send_digests", "trigger": "interval", "minutes": 15},
    {"func": "app.jobs.reminders.run_weekly", "trigger": "cron", "day_of_week": "mon", "hour": 8,
     "timezone": "Asia/Kolkata"},
    {"func": "app.jobs.reminders.cleanup", "trigger": "cron", "hour": 3, "minute": 45, "timezone": "Asia/Kolkata"},
]

scheduler = AsyncIOScheduler()


def _resolve(dotted: str) -> Callable[..., Any]:
    module_path, func_name = dotted.rsplit(".", 1)
    return getattr(importlib.import_module(module_path), func_name)


def start_scheduler() -> None:
    for job in SCHEDULED_JOBS:
        spec = dict(job)
        func = _resolve(spec.pop("func"))
        trigger = spec.pop("trigger")
        scheduler.add_job(func, trigger, id=job["func"], replace_existing=True, **spec)
        logger.info("job_registered", job=job["func"], trigger=trigger)
    scheduler.start()
    logger.info("scheduler_started", jobs=len(SCHEDULED_JOBS))


def shutdown_scheduler() -> None:
    if scheduler.running:
        scheduler.shutdown(wait=False)
