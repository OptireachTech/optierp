"""Scheduled job: post due asset depreciation (daily).

Sweeps every Submitted/Partially Depreciated Asset that has a depreciation row due
(``schedule_date <= today``, not yet posted) — across all companies — and books each as
a Journal Entry (Dr Depreciation Expense / Cr Accumulated Depreciation). Each posted row
is flagged in the same transaction as its entry, so the job is fully idempotent: a re-run
(or crash-retry) never double-books a period.

Per-asset errors are caught and logged so one bad asset can't stop the batch (the same
skip-and-continue pattern as the Subscription billing job).

Privacy Phase 4: iterates companies one at a time and arms the RLS tenant context
(``set_company_context``) for each before querying its assets — company-scoped tables
carry ``FORCE ROW LEVEL SECURITY`` (Phase 0), and this job's session never went through
``get_tenant_db()`` (the only other place that call happens), so before this fix every
query here ran with no tenant context set at all. Verified live against a real,
RLS-enforced Postgres: an unscoped session sees zero rows and any INSERT is flatly
rejected (``InsufficientPrivilegeError: new row violates row-level security policy``) —
this job was silently posting nothing, every run, not failing loudly. Also replaces the
old ``_resolve_actor_user`` (company owner, else any user with a role in the company,
else — worst case — *any System Manager in the entire database*, no company filter) with
the seeded system-actor account (``app/services/system_actor.py``): a real, honest,
company-scoped identity instead of impersonating whichever human happened to exist.
"""

from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.core.database import async_session_factory, set_company_context
from app.core.logging import get_logger
from app.models.assets import Asset, AssetDepreciationSchedule
from app.models.base import DOCSTATUS_SUBMITTED
from app.models.core import Company
from app.services import asset as service
from app.services.system_actor import resolve_system_actor

logger = get_logger(__name__)


async def process_depreciation(*, on_date: date | None = None) -> int:
    """Post all due asset depreciation. Returns the number of entries booked."""
    today = on_date or date.today()
    posted = 0
    async with async_session_factory() as db:
        company_ids = (await db.execute(select(Company.id))).scalars().all()
        for company_id in company_ids:
            await set_company_context(db, company_id)

            due_asset_ids = list(
                (
                    await db.execute(
                        select(Asset.id)
                        .join(AssetDepreciationSchedule, AssetDepreciationSchedule.asset_id == Asset.id)
                        .where(
                            Asset.company_id == company_id,
                            Asset.docstatus == DOCSTATUS_SUBMITTED,
                            Asset.status.in_(("Submitted", "Partially Depreciated")),
                            AssetDepreciationSchedule.posted.is_(False),
                            AssetDepreciationSchedule.schedule_date <= today,
                        )
                        .distinct()
                    )
                ).scalars().all()
            )
            if not due_asset_ids:
                continue

            actor = await resolve_system_actor(db, company_id)
            if actor is None:
                logger.warning("asset_depreciation_skipped_no_system_actor", company=str(company_id))
                continue

            for asset_id in due_asset_ids:
                asset = await db.scalar(
                    select(Asset).options(selectinload(Asset.schedule)).where(Asset.id == asset_id)
                )
                if asset is None:
                    continue
                try:
                    result = await service.depreciate_due(db, asset, on_date=today, actor=actor)
                except Exception:  # noqa: BLE001 — one bad asset must not abort the batch
                    await db.rollback()
                    # Log the id captured before the call (asset_id, a plain UUID), not
                    # asset.id — depreciate_due's own rollback on failure expires the ORM
                    # object, and re-reading an expired attribute triggers an implicit
                    # reload that can itself raise (MissingGreenlet) on a connection the
                    # earlier failure may have already left unusable — turning "one bad
                    # asset" into a crash that takes the rest of the batch down with it.
                    # Found live: exactly this, verifying this very fix.
                    logger.exception("asset_depreciation_batch_failed", asset=str(asset_id))
                    continue
                posted += result.posted_count
    logger.info("process_depreciation_done", posted=posted)
    return posted
