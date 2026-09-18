"""Scheduled job: generate due Subscription invoices (daily).

Sweeps every Active/Past Due Subscription whose cursor (``next_invoice_date``) is due
``<= today`` — across all companies — and bills each missed period until it catches up
to today. Each generated invoice + cursor advance is one atomic transaction, so the job
is fully idempotent: a re-run (or a retry after a crash) never double-bills a period.

Per-subscription errors are caught and logged so one bad subscription can't stop the
batch (the same skip-and-continue pattern as the dunning/statement email batches).

Privacy Phase 4: iterates companies one at a time and arms the RLS tenant context
(``set_company_context``) for each before querying its subscriptions — see
``app/jobs/assets.py``'s docstring (the depreciation job) for the full story; this job
had the exact same two bugs (queries silently returned zero rows with no tenant context
armed, and the actor-resolution fallback could grab any System Manager from any tenant)
and gets the same fix: per-company RLS context, and the seeded system-actor account from
``app/services/system_actor.py`` instead of impersonating a real user.
"""

from datetime import date

from sqlalchemy import select

from app.core.database import async_session_factory, set_company_context
from app.core.logging import get_logger
from app.models.accounts import Subscription
from app.models.core import Company
from app.services import subscription as service
from app.services.system_actor import resolve_system_actor

logger = get_logger(__name__)

# stop runaway catch-up (e.g. a subscription whose cursor is years behind); a daily job
# never needs to mint more than this many invoices for one subscription in one run.
_MAX_CATCHUP = 60


async def process_subscriptions(*, on_date: date | None = None) -> int:
    """Bill all due subscriptions. Returns the number of invoices generated."""
    today = on_date or date.today()
    generated = 0
    async with async_session_factory() as db:
        company_ids = (await db.execute(select(Company.id))).scalars().all()
        for company_id in company_ids:
            await set_company_context(db, company_id)

            due = list(
                (
                    await db.execute(
                        select(Subscription)
                        .where(
                            Subscription.company_id == company_id,
                            Subscription.status.in_(("Active", "Past Due")),
                            Subscription.next_invoice_date <= today,
                        )
                        .order_by(Subscription.next_invoice_date)
                    )
                )
                .scalars()
                .all()
            )
            if not due:
                continue

            actor = await resolve_system_actor(db, company_id)
            if actor is None:
                logger.warning("subscription_skipped_no_system_actor", company=str(company_id))
                continue

            for sub in due:
                sub_id = sub.id  # captured before any call — see the except block below
                # catch up every missed period for this subscription, up to the safety cap
                for _ in range(_MAX_CATCHUP):
                    try:
                        result = await service.generate_due_invoice(
                            db, sub, on_date=today, user=actor
                        )
                    except Exception:  # noqa: BLE001 — one bad sub must not abort the batch
                        await db.rollback()
                        # Log sub_id (captured above), not sub.id — a failure deep inside
                        # generate_due_invoice can leave `sub` expired, and re-reading an
                        # expired ORM attribute here triggers an implicit reload that can
                        # itself raise on a connection the earlier failure already broke,
                        # turning "one bad subscription" into a crash that takes the rest
                        # of the batch down with it (see app/jobs/assets.py's twin of this
                        # fix for the live reproduction that found it).
                        logger.exception("subscription_generate_failed", subscription=str(sub_id))
                        break
                    if not result.generated:
                        break
                    generated += 1
                    logger.info("subscription_invoice_generated", subscription=str(sub_id),
                                invoice=result.invoice_name)
    logger.info("process_subscriptions_done", generated=generated)
    return generated
