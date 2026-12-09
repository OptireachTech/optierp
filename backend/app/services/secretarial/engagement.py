"""Delegation — a client tenant granting a firm access to one entity: a Company
Secretary practice, a Chartered Accountant, or both (``scope``, Privacy Phase 5).

Plan §2.2. The important thing to understand before editing: **this module creates no
new way to authenticate.** It writes ordinary ``user_roles`` rows into the client's
tenant, and the existing ``POST /auth/switch-company`` then does what it always did —
refuses to issue a token for a company the user holds no role in. The engagement is the
governed record of *why* those rows exist, so revoking is exact rather than approximate.

Four invariants the code enforces:

1. Only the **client** side may create, amend or end a grant. A firm cannot grant itself
   access, and a firm cannot un-revoke.
2. Projected roles are always **company-scoped**. A global role row (``company_id IS
   NULL``) would leak into every tenant the user touches — the one mistake in this file
   that would be a security bug rather than an inconvenience.
3. Every CS-ladder rung is read-only on financial data (plan §2.2.1) — enforced by which
   roles exist at all: the seeded CS financial roles carry ``can_read`` and nothing else,
   so there is no code path that could grant more. The one exception is deliberate and
   narrow: ``ledger_write`` (Phase 5) is a real write-capable role for an accounting-scoped
   engagement — a Chartered Accountant doing bookkeeping needs to actually write the
   books — and it is unreachable from a secretarial-only grant both here
   (``_check_ledger_write_needs_accounting_scope``) and at the database (migration
   0108's ``ck_engagement_ledger_write_scope``).
4. ``scope`` gates which half of the grant projects anything at all (``roles_for()``) —
   an accounting-scoped engagement never grants a secretarial role, and vice versa, even
   if the other field carries a leftover value.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError, PermissionDeniedError, ValidationError
from app.core.security import CurrentUser
from app.models.core import Company, UserRole
from app.models.secretarial import Engagement, UserEntityAccess
from app.schemas.secretarial import (
    AccessSummary,
    EngagementCreate,
    EngagementEndIn,
    EngagementSuspendIn,
    EngagementUpdate,
)
from app.services.audit import log_audit, serialize_document
from app.services.pagination import paginate
from app.services.secretarial.common import get_entity

_DOCTYPE = "Engagement"

ROLE_SECRETARIAL_WRITE = "Delegated CS Secretarial"
ROLE_SECRETARIAL_READ = "Delegated CS Observer"
ROLE_FACTS = "Delegated CS Facts"
ROLE_REPORTS = "Delegated CS Reports"
ROLE_LEDGER = "Delegated CS Ledger"
ROLE_BANKING = "Delegated CS Banking"
# Privacy Phase 5: the one rung above ledger_read. Every CS-ladder rung is
# deliberately read-only (a CS only needs to *read* financials to know which
# filings apply) — this is the sole write-capable role in the whole ladder,
# and migration 0108's ck_engagement_ledger_write_scope constraint makes it
# unreachable except through an accounting- or both-scoped grant, enforced at
# the database, not just here.
ROLE_LEDGER_WRITE = "Delegated CA Bookkeeping"
# docs/USER_AND_ACCESS_MANAGEMENT_PLAN.md §8 (migration 0132): what a firm member at *Prepare*
# gets in place of the bookkeeping rung — the same work without submit, cancel or amend.
ROLE_LEDGER_PREPARE = "Delegated CA Preparer"
# Phase 3 of docs/CA_CS_ADVISOR_CONSENT_PLAN.md (migration 0124): one role per return service
# the owner chose. Each adds the return's own permission to the read rung; none can post.
ROLE_GST_RETURNS = "Delegated GST Returns"
ROLE_TDS_RETURNS = "Delegated TDS Returns"
ROLE_INCOME_TAX = "Delegated Income Tax"
SERVICE_ROLES: dict[str, str] = {"gst": ROLE_GST_RETURNS, "tds": ROLE_TDS_RETURNS, "itr": ROLE_INCOME_TAX}

# Each rung includes the rungs below it — a firm that can read the ledger can
# obviously read the reports it was derived from.
_FINANCIAL_ROLE_LADDER: dict[str, list[str]] = {
    "none": [],
    "derived_only": [ROLE_FACTS],
    "reports_read": [ROLE_FACTS, ROLE_REPORTS],
    "ledger_read": [ROLE_FACTS, ROLE_REPORTS, ROLE_LEDGER],
    "ledger_write": [ROLE_FACTS, ROLE_REPORTS, ROLE_LEDGER, ROLE_LEDGER_WRITE],
}

ALL_DELEGATED_ROLES = (
    ROLE_SECRETARIAL_WRITE,
    ROLE_SECRETARIAL_READ,
    ROLE_FACTS,
    ROLE_REPORTS,
    ROLE_LEDGER,
    ROLE_LEDGER_WRITE,
    ROLE_LEDGER_PREPARE,
    ROLE_BANKING,
    ROLE_GST_RETURNS,
    ROLE_TDS_RETURNS,
    ROLE_INCOME_TAX,
)


def roles_for(engagement: Engagement) -> list[str]:
    """The exact role set a grant projects — the single source of truth for both
    activation and revocation, so the two can never drift.

    Privacy Phase 5: ``scope`` decides which half of the grant actually
    projects anything — a pure ``accounting`` engagement grants no secretarial
    role even if ``secretarial_access`` carries a value, and a pure
    ``secretarial`` one grants no financial role even if ``financial_access``
    does. Only ``both`` projects everything the two fields describe.

    Phase 3: within the accounting half, ``financial_access`` is the rung (read or write)
    and ``services`` adds one role per return service chosen. "GST returns" alone therefore
    projects the read rung plus the GST role, and posting stays with "Bookkeeping". A grant
    made before services were recorded (``services`` is null) projects its rung only.
    """
    roles: list[str] = []
    if engagement.scope in ("secretarial", "both"):
        roles.append(
            ROLE_SECRETARIAL_WRITE
            if engagement.secretarial_access == "write"
            else ROLE_SECRETARIAL_READ
        )
    if engagement.scope in ("accounting", "both"):
        roles.extend(_FINANCIAL_ROLE_LADDER.get(engagement.financial_access, []))
        if engagement.include_banking:
            roles.append(ROLE_BANKING)
        services = getattr(engagement, "services", None) or []
        roles.extend(SERVICE_ROLES[s] for s in ("gst", "tds", "itr") if s in services)
    return roles


MEMBER_LEVELS = ("view", "prepare", "full")


def roles_for_member(engagement: Engagement, level: str) -> list[str]:
    """The roles one firm member gets from this grant at the firm's ``level`` for them
    (docs/USER_AND_ACCESS_MANAGEMENT_PLAN.md §8). ``roles_for`` stays the ceiling: every level
    gives a subset of what the business consented to, never more
    (tests/unit/test_member_levels.py checks it permission by permission).

    * ``full``: the grant as it stands.
    * ``prepare``: the bookkeeping rung becomes ``Delegated CA Preparer`` (drafts only); return
      services and secretarial write stay, since preparing them is the work.
    * ``view``: the read rungs only — no bookkeeping, no return services, secretarial read-only.
    """
    roles = roles_for(engagement)
    if level == "full":
        return roles
    out: list[str] = []
    for role in roles:
        if role == ROLE_LEDGER_WRITE:
            if level == "prepare":
                out.append(ROLE_LEDGER_PREPARE)
        elif role in SERVICE_ROLES.values():
            if level == "prepare":
                out.append(role)
        elif role == ROLE_SECRETARIAL_WRITE and level == "view":
            out.append(ROLE_SECRETARIAL_READ)
        else:
            out.append(role)
    return out


def member_level(engagement: Engagement, user_id: uuid.UUID) -> str:
    level = (getattr(engagement, "member_levels", None) or {}).get(str(user_id), "full")
    return level if level in MEMBER_LEVELS else "full"


_FINANCIAL_WORDING = {
    "none": "No access to your accounts.",
    "derived_only": (
        "Only the summary figures used to decide which filings apply "
        "(turnover, net profit, net worth). No transactions."
    ),
    "reports_read": (
        "Read-only access to your financial statements — profit & loss, "
        "balance sheet, trial balance. No transactions, no edits."
    ),
    "ledger_read": (
        "Read-only access to your books: financial statements plus the general "
        "ledger, journal entries and invoices behind them. They can look at "
        "anything, but change nothing."
    ),
    "ledger_write": (
        # Must match what the "Delegated CA Bookkeeping" role actually carries -- the client
        # consents to this sentence. Since 2026-11-20 that role mirrors an in-house
        # accountant's work (scripts/seed.py _ROLE_MIRRORS) minus deleting records.
        "Full bookkeeping access: can keep your books as your own accountant would -- "
        "import data from your old system, and record and correct invoices, payments and "
        "journal entries (including cancelling an entry). Cannot delete records. GST, TDS "
        "and income-tax returns are separate services."
    ),
}

_NOT_IN_SCOPE = "Not part of this engagement."


def access_summary(engagement: Any) -> AccessSummary:
    """Plain-language rendering shown to the client *before* they accept.

    Takes an ``Engagement`` or an ``EngagementInvitation``: both carry the same four
    terms, and the summary has to read identically on the invitation preview and on
    the live grant, or the sentence someone agreed to is not the sentence they are
    later held to.

    Required by plan §2.2.1: ``ledger_read``/``ledger_write`` being able to see
    everything means a client could otherwise hand over their whole book of
    accounts by clicking Accept on a screen full of enum names. Privacy Phase 5:
    a field outside the grant's ``scope`` reads as "not part of this engagement"
    rather than silently describing a value that was never actually projected.
    """
    secretarial_in_scope = engagement.scope in ("secretarial", "both")
    financial_in_scope = engagement.scope in ("accounting", "both")

    warnings: list[str] = []
    if financial_in_scope and engagement.financial_access in ("ledger_read", "ledger_write"):
        warnings.append("This firm will be able to read every transaction in your accounts.")
    if financial_in_scope and engagement.financial_access == "ledger_write":
        warnings.append(
            "This firm will also be able to post, cancel and correct entries on your behalf."
        )
    if financial_in_scope and engagement.include_banking:
        warnings.append(
            "This grant also includes bank statements and payment details, which are "
            "excluded by default."
        )

    return AccessSummary(
        secretarial=(
            (
                "Full access to statutory records — registers, meetings, filings — for this "
                "entity only."
                if engagement.secretarial_access == "write"
                else "Can view statutory records for this entity, but not change them."
            )
            if secretarial_in_scope
            else _NOT_IN_SCOPE
        ),
        financial=(
            _FINANCIAL_WORDING.get(engagement.financial_access, "Unknown")
            if financial_in_scope
            else _NOT_IN_SCOPE
        ),
        banking=(
            (
                "Bank statements and payment details are included."
                if engagement.include_banking
                else "Bank statements, payment details and payroll are excluded."
            )
            if financial_in_scope
            else _NOT_IN_SCOPE
        ),
        warnings=warnings,
    )


async def acting_firm_for(
    db: AsyncSession, user_id: uuid.UUID, client_company_id: uuid.UUID
) -> uuid.UUID | None:
    """The firm this user reaches ``client_company_id`` through, or ``None`` if they
    are simply one of the client's own people.

    Answered from ``granted_user_ids`` rather than from "which company do they
    normally log into", because a user can work at two firms and the grant is the
    only record that says which one this access came from.

    The caller must already have set the RLS context to ``client_company_id`` — the
    ``engagement_parties`` policy (migration ``0094``) matches either party against
    ``app.company_id``, so an unscoped session sees no engagements at all.
    """
    rows = (
        (
            await db.execute(
                select(Engagement).where(
                    Engagement.client_company_id == client_company_id,
                    Engagement.status == "active",
                )
            )
        )
        .scalars()
        .all()
    )
    needle = str(user_id)
    for engagement in rows:
        if needle in (engagement.granted_user_ids or []):
            return engagement.firm_company_id
    return None


async def get_engagement(
    db: AsyncSession, engagement_id: uuid.UUID, company_id: uuid.UUID
) -> Engagement:
    """Visible to either party; RLS enforces the same rule at the row level."""
    engagement = await db.get(Engagement, engagement_id)
    if engagement is None or company_id not in (
        engagement.client_company_id,
        engagement.firm_company_id,
    ):
        raise NotFoundError("Engagement not found")
    return engagement


def _require_client_side(engagement: Engagement, company_id: uuid.UUID) -> None:
    if engagement.client_company_id != company_id:
        raise PermissionDeniedError(
            "Only the client who granted this engagement can change or end it"
        )


async def _firm_user_ids(
    db: AsyncSession, firm_company_id: uuid.UUID, user_ids: list[uuid.UUID]
) -> list[uuid.UUID]:
    """Keep only users who actually work at the firm.

    A user belongs to a firm if they hold any role scoped to it. Without this check a
    client could be tricked into granting access to an arbitrary account.
    """
    if not user_ids:
        return []
    stmt = select(UserRole.user_id).where(
        UserRole.user_id.in_(user_ids), UserRole.company_id == firm_company_id
    )
    found = set((await db.execute(stmt)).scalars().all())
    missing = [u for u in user_ids if u not in found]
    if missing:
        raise ValidationError(
            "One or more users do not belong to that firm and cannot be granted access",
            field="grant_to_user_ids",
        )
    return list(found)


def check_ledger_write_needs_accounting_scope(scope: str, financial_access: str | None) -> None:
    """Same rule as migration 0108's ck_engagement_ledger_write_scope, checked here
    too for a clean 422 instead of a raw constraint-violation 500 — the DB
    constraint is the actual guarantee; this is just a better error message.

    Public because ``services.secretarial.invitations`` must apply it when the terms
    are *proposed*, not only when the grant is finally written: an invitation
    offering a combination the database will refuse should fail while the issuer is
    still looking at the screen, not for whoever redeems it a week later.
    """
    if financial_access == "ledger_write" and scope not in ("accounting", "both"):
        raise ValidationError(
            "ledger_write requires scope to be 'accounting' or 'both'",
            field="financial_access",
        )


# Retained under the old private name so nothing in this module has to change.
_check_ledger_write_needs_accounting_scope = check_ledger_write_needs_accounting_scope


async def create_engagement(
    db: AsyncSession, payload: EngagementCreate, user: CurrentUser
) -> Engagement:
    """Issued by the client tenant. Starts ``pending`` until explicitly activated."""
    assert user.company_id is not None
    if payload.firm_company_id == user.company_id:
        raise ValidationError(
            "A tenant cannot engage itself; pick the CS firm's company",
            field="firm_company_id",
        )
    _check_ledger_write_needs_accounting_scope(payload.scope, payload.financial_access)

    entity = await get_entity(db, payload.entity_id, user.company_id)

    firm = await db.get(Company, payload.firm_company_id)
    if firm is None:
        raise NotFoundError("Firm company not found")
    client = await db.get(Company, user.company_id)

    existing = await db.scalar(
        select(Engagement.id).where(
            Engagement.entity_id == payload.entity_id,
            Engagement.firm_company_id == payload.firm_company_id,
            Engagement.status.in_(("pending", "active", "suspended")),
        )
    )
    if existing:
        raise ValidationError("This firm already has a live engagement for this entity")

    granted = await _firm_user_ids(db, payload.firm_company_id, payload.grant_to_user_ids)

    engagement = Engagement(
        client_company_id=user.company_id,
        firm_company_id=payload.firm_company_id,
        entity_id=payload.entity_id,
        entity_name=entity.entity_name,
        entity_kind=entity.kind,
        entity_registration_no=entity.registration_no,
        client_name=client.company_name if client else None,
        firm_name=firm.company_name,
        scope=payload.scope,
        secretarial_access=payload.secretarial_access,
        financial_access=payload.financial_access,
        include_banking=payload.include_banking,
        starts_on=payload.starts_on,
        ends_on=payload.ends_on,
        granted_user_ids=[str(u) for u in granted],
        notes=payload.notes,
        status="pending",
        owner=user.id,
        modified_by=user.id,
    )
    db.add(engagement)
    await db.flush()
    await log_audit(
        db,
        doctype=_DOCTYPE,
        document_id=engagement.id,
        action="INSERT",
        user_id=user.id,
        company_id=user.company_id,
        data_after=serialize_document(engagement),
    )
    await db.commit()
    return engagement


def _user_ids(engagement: Engagement) -> list[uuid.UUID]:
    return [uuid.UUID(u) for u in (engagement.granted_user_ids or [])]


async def _live_grants(
    db: AsyncSession, client_company_id: uuid.UUID, *, exclude_id: uuid.UUID | None = None
) -> list[Engagement]:
    stmt = select(Engagement).where(
        Engagement.client_company_id == client_company_id,
        Engagement.status == "active",
    )
    if exclude_id is not None:
        stmt = stmt.where(Engagement.id != exclude_id)
    return list((await db.execute(stmt)).scalars().all())


async def _resync_roles(
    db: AsyncSession,
    client_company_id: uuid.UUID,
    user_ids: list[uuid.UUID],
    *,
    include: Engagement | None = None,
    exclude_id: uuid.UUID | None = None,
) -> None:
    """Rewrite these users' delegated roles as the **union** of every live grant.

    The thing to understand before editing: a role row is keyed
    ``(user, role, company)``. Two grants from one client to one firm over two
    subsidiaries therefore want *the same row*, not one each — so roles are a union
    over live grants, never a per-grant projection. Both of the obvious
    implementations are wrong and fail loudly: appending on activation violates the
    unique index, and deleting on revocation takes a sibling's access down with it
    while the sibling's own record still reads ``active``. Recomputing does neither,
    and is idempotent, so re-running it can never drift.

    ``include`` is the grant being activated or amended right now, which may not yet
    read ``active`` in the session; ``exclude_id`` is the grant being withdrawn,
    which may still read ``active``. Passing both is how a re-projection expresses
    "this grant, as it is about to be, plus everything else as it stands".

    **Known limitation, deliberately accepted.** Because the union is company-wide,
    a user holding two grants from one client gets the *stronger* role set over
    *both* entities their access rows name. The permission engine has no per-entity
    role, so expressing it exactly would mean a second permission model; the entity
    allow-list still confines them to the two entities actually granted, which is the
    boundary that matters. Worth knowing when a client gives one firm full
    secretarial access to one subsidiary and read-only to another.
    """
    if not user_ids:
        return

    await db.execute(
        delete(UserRole).where(
            UserRole.user_id.in_(user_ids),
            UserRole.company_id == client_company_id,
            UserRole.role.in_(ALL_DELEGATED_ROLES),
        )
    )
    await db.flush()

    grants = await _live_grants(db, client_company_id, exclude_id=exclude_id)
    if include is not None:
        grants = [g for g in grants if g.id != include.id] + [include]

    wanted: dict[uuid.UUID, set[str]] = {u: set() for u in user_ids}
    for grant in grants:
        grant_users = set(_user_ids(grant))
        for user_id in user_ids:
            if user_id in grant_users:
                # Each person at the level their firm set for them on this grant (plan §8).
                wanted[user_id].update(roles_for_member(grant, member_level(grant, user_id)))

    for user_id, roles in wanted.items():
        for role in sorted(roles):
            db.add(
                UserRole(
                    user_id=user_id,
                    role=role,
                    # Scoped to the client company — never NULL. A global row here
                    # would grant the firm access to every tenant this user touches.
                    company_id=client_company_id,
                )
            )
    await db.flush()


def _add_entity_access(db: AsyncSession, engagement: Any, user_ids: list[uuid.UUID]) -> None:
    """The row that says *which entity* those roles reach. Roles alone are
    company-scoped, so without this a grant over one subsidiary would hand the firm
    the client's whole group (plan §2.2, §8.1)."""
    for user_id in user_ids:
        db.add(
            UserEntityAccess(
                company_id=engagement.client_company_id,
                user_id=user_id,
                entity_id=engagement.entity_id,
                engagement_id=engagement.id,
                source="engagement",
            )
        )


async def create_from_invitation(
    db: AsyncSession,
    *,
    invitation: Any,
    entity: Any,
    client_company_id: uuid.UUID,
    firm_company_id: uuid.UUID,
    grant_to_user_ids: list[uuid.UUID],
    user: CurrentUser,
    terms: dict | None = None,
    services: list[str] | None = None,
) -> Engagement:
    """Create and activate a grant from redeemed invitation terms.

    ``terms`` (scope, secretarial_access, financial_access, include_banking) replaces the
    invitation's terms when the client narrowed them on the consent page. It is never wider:
    ``services.practice.access_requests`` derives it from a subset of the proposed services.

    Separate from ``create_engagement`` because the two differ in who is acting: here
    the caller may be *either* party, and which one they are has already been worked
    out by ``invitations.redeem``. The terms come off the invitation rather than off
    a request body, so what goes live is what the other side was shown — not
    something re-derived, and not something the redeemer can widen on the way
    through.

    Created and activated in one step. A pending state would mean the client
    consented twice for no added protection: on a client-issued invitation they
    consented by issuing it, and on a firm-issued one by redeeming it.
    """
    granted = await _firm_user_ids(db, firm_company_id, grant_to_user_ids)
    if not granted:
        raise ValidationError(
            "Name at least one user at the firm who should get access",
            field="grant_to_user_ids",
        )

    client = await db.get(Company, client_company_id)
    firm = await db.get(Company, firm_company_id)
    agreed = terms or {
        "scope": invitation.scope,
        "secretarial_access": invitation.secretarial_access,
        "financial_access": invitation.financial_access,
        "include_banking": invitation.include_banking,
    }
    check_ledger_write_needs_accounting_scope(agreed["scope"], agreed["financial_access"])

    engagement = Engagement(
        client_company_id=client_company_id,
        firm_company_id=firm_company_id,
        entity_id=entity.id,
        entity_name=entity.entity_name,
        entity_kind=entity.kind,
        entity_registration_no=entity.registration_no,
        client_name=client.company_name if client else None,
        firm_name=firm.company_name if firm else None,
        scope=agreed["scope"],
        secretarial_access=agreed["secretarial_access"],
        financial_access=agreed["financial_access"],
        include_banking=agreed["include_banking"],
        services=services,
        granted_user_ids=[str(u) for u in granted],
        initiated_by=invitation.side,
        status="active",
        accepted_at=datetime.now(UTC),
        owner=user.id,
        modified_by=user.id,
    )
    db.add(engagement)
    await db.flush()
    engagement.projected_roles = await _project_roles(db, engagement)
    await db.flush()
    await log_audit(
        db,
        doctype=_DOCTYPE,
        document_id=engagement.id,
        action="SUBMIT",
        user_id=user.id,
        company_id=client_company_id,
        data_after=serialize_document(engagement),
    )
    return engagement


async def _project_roles(db: AsyncSession, engagement: Engagement) -> list[str]:
    """Give this grant effect: roles for the union it belongs to, access to its entity."""
    user_ids = _user_ids(engagement)
    # Entity access is engagement-scoped and so can be replaced exactly. Clearing
    # first makes re-projection idempotent and drops anyone removed from the grant.
    await db.execute(
        delete(UserEntityAccess).where(UserEntityAccess.engagement_id == engagement.id)
    )
    await _resync_roles(
        db,
        engagement.client_company_id,
        user_ids,
        include=engagement,
        exclude_id=engagement.id,
    )
    _add_entity_access(db, engagement, user_ids)
    await db.flush()
    return roles_for(engagement)


async def project_for_transfer(db: AsyncSession, engagement: Engagement) -> list[str]:
    """``_project_roles`` under a public name, for ``services.secretarial.ownership``.

    That module creates a grant as part of re-homing an entity rather than through
    the ordinary client-issued path, so it needs the projection without the
    surrounding create/activate flow — and should not be reaching into a private
    helper to get it.
    """
    return await _project_roles(db, engagement)


async def _clear_roles(db: AsyncSession, engagement: Engagement) -> None:
    """Withdraw this grant: drop its entity access outright, and recompute roles from
    whatever other live grants remain.

    Recomputing rather than deleting is the fix for a real defect — see
    ``_resync_roles`` for why a plain delete took a sibling grant's access down with
    it while the sibling still read ``active``.
    """
    user_ids = _user_ids(engagement)
    if not user_ids:
        return

    await db.execute(
        delete(UserEntityAccess).where(UserEntityAccess.engagement_id == engagement.id)
    )
    await _resync_roles(
        db, engagement.client_company_id, user_ids, exclude_id=engagement.id
    )


async def activate_engagement(
    db: AsyncSession, engagement_id: uuid.UUID, user: CurrentUser
) -> Engagement:
    assert user.company_id is not None
    engagement = await get_engagement(db, engagement_id, user.company_id)
    _require_client_side(engagement, user.company_id)
    if engagement.status == "ended":
        raise ValidationError("An ended engagement cannot be reactivated; create a new one")
    if not engagement.granted_user_ids:
        raise ValidationError(
            "Name at least one user at the firm before activating", field="grant_to_user_ids"
        )

    before = serialize_document(engagement)
    engagement.projected_roles = await _project_roles(db, engagement)
    engagement.status = "active"
    engagement.accepted_at = datetime.now(UTC)
    engagement.modified_by = user.id
    await db.flush()
    await log_audit(
        db,
        doctype=_DOCTYPE,
        document_id=engagement.id,
        action="SUBMIT",
        user_id=user.id,
        company_id=user.company_id,
        data_before=before,
        data_after=serialize_document(engagement),
    )
    await db.commit()
    return engagement


async def update_engagement(
    db: AsyncSession, engagement_id: uuid.UUID, payload: EngagementUpdate, user: CurrentUser
) -> Engagement:
    """Change scope. If the grant is live, roles are re-projected immediately —
    narrowing access must take effect now, not on next login."""
    assert user.company_id is not None
    engagement = await get_engagement(db, engagement_id, user.company_id)
    _require_client_side(engagement, user.company_id)
    if engagement.status == "ended":
        raise ValidationError("An ended engagement cannot be amended")

    before = serialize_document(engagement)
    data = payload.model_dump(exclude_unset=True)
    _check_ledger_write_needs_accounting_scope(
        data.get("scope", engagement.scope), data.get("financial_access", engagement.financial_access)
    )
    if "grant_to_user_ids" in data:
        granted = await _firm_user_ids(
            db, engagement.firm_company_id, data.pop("grant_to_user_ids") or []
        )
        await _clear_roles(db, engagement)
        engagement.granted_user_ids = [str(u) for u in granted]
    for field, value in data.items():
        setattr(engagement, field, value)
    engagement.modified_by = user.id

    if engagement.status == "active":
        engagement.projected_roles = await _project_roles(db, engagement)

    await db.flush()
    await log_audit(
        db,
        doctype=_DOCTYPE,
        document_id=engagement.id,
        action="UPDATE",
        user_id=user.id,
        company_id=user.company_id,
        data_before=before,
        data_after=serialize_document(engagement),
    )
    await db.commit()
    return engagement


async def suspend_engagement(
    db: AsyncSession, engagement_id: uuid.UUID, payload: EngagementSuspendIn, user: CurrentUser
) -> Engagement:
    """Pause access without ending the relationship.

    The middle state a client actually needs: a fee dispute, a change of partner at
    the firm, an audit — reasons to stop access today without tearing down a grant
    whose history and roster row are still wanted. Access is withdrawn exactly as it
    is on revoke; the difference is that resuming is one click rather than a fresh
    negotiation.
    """
    assert user.company_id is not None
    engagement = await get_engagement(db, engagement_id, user.company_id)
    _require_client_side(engagement, user.company_id)
    if engagement.status != "active":
        raise ValidationError(f"Only an active engagement can be suspended; this one is {engagement.status}")

    before = serialize_document(engagement)
    await _clear_roles(db, engagement)
    engagement.status = "suspended"
    engagement.projected_roles = []
    engagement.suspended_at = datetime.now(UTC)
    engagement.suspended_reason = payload.reason
    engagement.modified_by = user.id
    await db.flush()
    await log_audit(
        db,
        doctype=_DOCTYPE,
        document_id=engagement.id,
        action="UPDATE",
        user_id=user.id,
        company_id=user.company_id,
        data_before=before,
        data_after=serialize_document(engagement),
    )
    await db.commit()
    return engagement


async def resume_engagement(
    db: AsyncSession, engagement_id: uuid.UUID, user: CurrentUser
) -> Engagement:
    """Restore a suspended grant on its existing terms."""
    assert user.company_id is not None
    engagement = await get_engagement(db, engagement_id, user.company_id)
    _require_client_side(engagement, user.company_id)
    if engagement.status != "suspended":
        raise ValidationError(f"Only a suspended engagement can be resumed; this one is {engagement.status}")

    before = serialize_document(engagement)
    engagement.status = "active"
    engagement.projected_roles = await _project_roles(db, engagement)
    engagement.suspended_at = None
    engagement.suspended_reason = None
    engagement.modified_by = user.id
    await db.flush()
    await log_audit(
        db,
        doctype=_DOCTYPE,
        document_id=engagement.id,
        action="UPDATE",
        user_id=user.id,
        company_id=user.company_id,
        data_before=before,
        data_after=serialize_document(engagement),
    )
    await db.commit()
    return engagement


async def end_engagement(
    db: AsyncSession, engagement_id: uuid.UUID, payload: EngagementEndIn, user: CurrentUser
) -> Engagement:
    """Revoke. Roles vanish in the same transaction; the record of the grant stays."""
    assert user.company_id is not None
    engagement = await get_engagement(db, engagement_id, user.company_id)
    _require_client_side(engagement, user.company_id)
    if engagement.status == "ended":
        return engagement

    before = serialize_document(engagement)
    await _clear_roles(db, engagement)
    engagement.status = "ended"
    engagement.ended_at = datetime.now(UTC)
    engagement.ended_reason = payload.ended_reason
    engagement.projected_roles = []
    engagement.modified_by = user.id
    await db.flush()
    await log_audit(
        db,
        doctype=_DOCTYPE,
        document_id=engagement.id,
        action="CANCEL",
        user_id=user.id,
        company_id=user.company_id,
        data_before=before,
        data_after=serialize_document(engagement),
    )
    await db.commit()
    return engagement


async def list_engagements(
    db: AsyncSession,
    company_id: uuid.UUID,
    *,
    direction: str = "all",
    status: str | None = None,
    page: int = 1,
    page_size: int = 50,
) -> tuple[list[Engagement], int]:
    """``direction``: ``granted`` (we are the client) · ``held`` (we are the firm) · ``all``."""
    stmt = select(Engagement)
    if direction == "granted":
        stmt = stmt.where(Engagement.client_company_id == company_id)
    elif direction == "held":
        stmt = stmt.where(Engagement.firm_company_id == company_id)
    else:
        stmt = stmt.where(
            or_(
                Engagement.client_company_id == company_id,
                Engagement.firm_company_id == company_id,
            )
        )
    if status:
        stmt = stmt.where(Engagement.status == status)
    return await paginate(db, stmt.order_by(Engagement.creation.desc()), page, page_size)
