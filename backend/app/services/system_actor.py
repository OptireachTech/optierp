"""Service identity for background/scheduled jobs — Privacy Phase 4
(docs/PRIVACY_IMPLEMENTATION_PLAN.md; docs/DATA_PRIVACY_ARCHITECTURE.md §6
"Machine identity, credentials & vendors": "the depreciation job's borrowed
superuser identity is a live gap").

Before this: ``app/jobs/assets.py`` and ``app/jobs/subscription.py`` each ran
their own ``_resolve_actor_user()`` — grab the company's owner, else any user
with a role in that company, else (worst case) *any System Manager in the
entire database, no company filter* — and forged a ``CurrentUser`` to
impersonate them. Two problems, not one: the audit trail then falsely
attributes system-generated entries to a real person who never touched them,
and the last-resort fallback had no company filter at all — a cross-tenant
identity leak waiting for the right (wrong) edge case.

This replaces that with one deterministic, seeded, clearly-labelled account
(``scripts/seed.py``'s ``seed_system_actor`` — re-run idempotently on every
container start, same as the rest of bootstrap) — audit entries it creates
say "System (Scheduled Jobs)", not a person's name.
"""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import CurrentUser
from app.models.core import User

SYSTEM_ACTOR_EMAIL = "system@optireach.internal"
SYSTEM_ACTOR_FULL_NAME = "System (Scheduled Jobs)"


async def resolve_system_actor(db: AsyncSession, company_id: uuid.UUID) -> CurrentUser | None:
    """A ``CurrentUser`` for the seeded system account, scoped to ``company_id``.

    Returns ``None`` (rather than raising) if the account is somehow missing —
    callers should log and skip that company's work for this run, the same
    "one bad unit doesn't abort the batch" posture these jobs already use for
    everything else, not crash the whole run over one misconfigured
    environment.
    """
    user_id = await db.scalar(select(User.id).where(User.email == SYSTEM_ACTOR_EMAIL))
    if user_id is None:
        return None
    return CurrentUser(
        {"sub": str(user_id), "company_id": str(company_id), "roles": ["System Manager"]}
    )
