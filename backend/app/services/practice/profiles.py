"""What a practice publishes to businesses, and how a business finds a practice.

docs/CA_CS_ADVISOR_CONSENT_PLAN.md §3.2, §6.1 and §6.2 step 2. Three ways to find a practice,
shaped by the professional bodies' rules:

* **The list** shows CA practices only, those that opted in and that a platform admin has
  verified. It is filtered by service and city and sorted by name. There is no ranking, no
  ratings and no fees: ICAI allows aggregator listings for non-exclusive services only and
  forbids testimonials, ratings and reviews on them.
* **Exact lookup** by an ICAI FRN or membership number, an ICSI membership or COP number, or
  the email a practice's partner signs in with. One exact match or nothing. This is how a
  business finds its CS: the ICSI 2023 guidelines (para 6.4(v)) bar a CS firm from any
  aggregator listing.
* **Invite by email** (``appointments``), for a practice not on OptiERP at all.

The list and the lookup read across tenants, so they take an unscoped session (the
``practice_profiles`` policy allows that); nothing else a practice holds is reachable.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError, PermissionDeniedError, ValidationError
from app.core.permissions import is_platform_admin
from app.core.security import CurrentUser
from app.models.core import Company, User, UserRole
from app.models.practice import PracticeProfile
from app.schemas.advisor import (
    AdminPracticeOut,
    DirectoryEntryOut,
    PracticeProfileIn,
    PracticeProfileOut,
)
from app.services.audit import log_audit, serialize_document
from app.services.practice import advisor_text as words

DEFAULT_SERVICES = {
    "ca": ["books", "gst", "tds", "itr"],
    "cs": ["secretarial"],
    "ca_cs": ["books", "gst", "tds", "itr", "secretarial"],
}
_IDENTIFIERS = ("icai_frn", "icai_membership_no", "icsi_membership_no", "icsi_cop_no")


def can_be_listed(kind: str) -> bool:
    return kind in ("ca", "ca_cs")


def _profile_out(p: PracticeProfile) -> PracticeProfileOut:
    return PracticeProfileOut(
        company_id=p.company_id, kind=p.kind, kind_label=words.firm_kind_label(p.kind),  # type: ignore[arg-type]
        display_name=p.display_name, city=p.city, state=p.state, icai_frn=p.icai_frn,
        icai_membership_no=p.icai_membership_no, icsi_membership_no=p.icsi_membership_no,
        icsi_cop_no=p.icsi_cop_no, services_offered=words.ordered(p.services_offered or []),
        accepting_clients=p.accepting_clients, listed=p.listed, can_be_listed=can_be_listed(p.kind),
        verified=p.verified_at is not None, verified_at=p.verified_at,
        suspended=p.suspended_at is not None, suspended_reason=p.suspended_reason,
    )


def entry_out(p: PracticeProfile) -> DirectoryEntryOut:
    return DirectoryEntryOut(
        company_id=p.company_id, display_name=p.display_name, kind=p.kind,  # type: ignore[arg-type]
        kind_label=words.firm_kind_label(p.kind), city=p.city, state=p.state, icai_frn=p.icai_frn,
        icai_membership_no=p.icai_membership_no, icsi_membership_no=p.icsi_membership_no,
        icsi_cop_no=p.icsi_cop_no, services_offered=words.ordered(p.services_offered or []),
        accepting_clients=p.accepting_clients, verified=p.verified_at is not None,
    )


async def ensure_profile(db: AsyncSession, company_id: uuid.UUID, user_id: uuid.UUID | None) -> PracticeProfile:
    """The practice's profile, created with defaults on first use. ``db`` is scoped to the
    practice (or unscoped)."""
    from app.services.organisation import PRACTICE_TYPES, org_type  # noqa: PLC0415 — avoids a cycle

    profile = await db.scalar(select(PracticeProfile).where(PracticeProfile.company_id == company_id))
    if profile is not None:
        return profile
    kind = await org_type(db, company_id)
    if kind not in PRACTICE_TYPES:
        raise ValidationError("Only a CA or CS practice has a practice profile")
    company = await db.get(Company, company_id)
    profile = PracticeProfile(
        company_id=company_id, kind=kind, display_name=company.company_name if company else "Practice",
        services_offered=DEFAULT_SERVICES[kind], owner=user_id, modified_by=user_id,
    )
    db.add(profile)
    await db.flush()
    return profile


async def _require_partner(db: AsyncSession, user: CurrentUser) -> uuid.UUID:
    from app.services.practice.access_requests import _require_partner as require  # noqa: PLC0415

    return await require(db, user)


async def get_profile(db: AsyncSession, user: CurrentUser) -> PracticeProfileOut:
    firm_id = await _require_partner(db, user)
    profile = await ensure_profile(db, firm_id, user.id)
    await db.commit()
    return _profile_out(profile)


async def update_profile(db: AsyncSession, payload: PracticeProfileIn, user: CurrentUser) -> PracticeProfileOut:
    firm_id = await _require_partner(db, user)
    profile = await ensure_profile(db, firm_id, user.id)
    before = serialize_document(profile)
    if payload.listed and not can_be_listed(profile.kind):
        raise ValidationError(
            "A Company Secretary practice cannot be listed: the ICSI guidelines (2023, para 6.4(v)) do not "
            "allow it. Businesses can still find you by your ICSI number or your email.", field="listed")
    if payload.listed and not (payload.icai_frn or payload.icai_membership_no):
        raise ValidationError("Give your ICAI FRN or membership number to be listed", field="icai_frn")
    if not payload.services_offered:
        raise ValidationError("Choose at least one service you offer", field="services_offered")
    changed_ids = any(getattr(profile, f) != getattr(payload, f) for f in _IDENTIFIERS)
    for field in (*_IDENTIFIERS, "city", "state", "accepting_clients", "listed"):
        setattr(profile, field, getattr(payload, field))
    profile.services_offered = words.ordered(payload.services_offered)
    if changed_ids and profile.verified_at is not None:
        # A verification covers the numbers that were checked, not whatever is typed later.
        profile.verified_at = None
        profile.verified_by = None
    profile.modified_by = user.id
    await db.flush()
    await log_audit(db, doctype="Practice Profile", document_id=profile.id, action="UPDATE", user_id=user.id,
                    company_id=firm_id, data_before=before, data_after=serialize_document(profile))
    await db.commit()
    return _profile_out(profile)


# --- for businesses (unscoped session) -------------------------------------------------


async def directory(
    db: AsyncSession, *, services: list[str], city: str | None = None, q: str | None = None
) -> list[DirectoryEntryOut]:
    # Secretarial work is never a reason to list anyone (ICSI): filter on the CA services only.
    wanted = [s for s in words.ordered(services) if s != "secretarial"]
    stmt = select(PracticeProfile).where(
        PracticeProfile.listed.is_(True),
        PracticeProfile.verified_at.is_not(None),
        PracticeProfile.accepting_clients.is_(True),
        PracticeProfile.kind.in_(("ca", "ca_cs")),
        PracticeProfile.suspended_at.is_(None),
    )
    if wanted:
        stmt = stmt.where(PracticeProfile.services_offered.contains(wanted))
    if city and city.strip():
        stmt = stmt.where(PracticeProfile.city.ilike(f"%{city.strip()}%"))
    if q and q.strip():
        stmt = stmt.where(PracticeProfile.display_name.ilike(f"%{q.strip()}%"))
    rows = (await db.scalars(stmt.order_by(func.lower(PracticeProfile.display_name)).limit(100))).all()
    out = []
    for p in rows:
        entry = entry_out(p)
        # A listed CA-and-CS practice is shown for its CA work only.
        entry.services_offered = [s for s in entry.services_offered if s != "secretarial"]
        out.append(entry)
    return out


async def lookup(db: AsyncSession, identifier: str) -> DirectoryEntryOut | None:
    """One practice, matched exactly on a professional identifier or a partner's email."""
    from app.services.organisation import PRACTICE_TYPES, org_type  # noqa: PLC0415

    raw = identifier.strip()
    if "@" in raw:
        company_ids = (
            await db.scalars(
                select(UserRole.company_id)
                .join(User, User.id == UserRole.user_id)
                .where(func.lower(User.email) == raw.lower(), UserRole.role == "System Manager",
                       UserRole.company_id.is_not(None), User.is_active.is_(True))
            )
        ).all()
        for cid in company_ids:
            if await org_type(db, cid) in PRACTICE_TYPES:
                profile = await ensure_profile(db, cid, None)
                return entry_out(profile) if profile.suspended_at is None else None
        return None
    key = "".join(raw.split()).upper()
    profile = await db.scalar(
        select(PracticeProfile).where(or_(*(getattr(PracticeProfile, f) == key for f in _IDENTIFIERS)),
                                      PracticeProfile.suspended_at.is_(None)).limit(1)
    )
    return entry_out(profile) if profile else None


async def get_for_business(db: AsyncSession, company_id: uuid.UUID) -> PracticeProfile:
    profile = await db.scalar(select(PracticeProfile).where(PracticeProfile.company_id == company_id))
    if profile is None:
        # A practice that has never opened its profile can still be chosen once found by lookup.
        from app.services.organisation import PRACTICE_TYPES, org_type  # noqa: PLC0415

        if await org_type(db, company_id) not in PRACTICE_TYPES:
            raise NotFoundError("Practice not found")
        profile = await ensure_profile(db, company_id, None)
    if profile.suspended_at is not None:  # paused after abuse reports: not to be found or chosen
        raise NotFoundError("Practice not found")
    return profile


# --- platform admin (unscoped session) ---------------------------------------------------


async def _require_platform_admin(db: AsyncSession, user: CurrentUser) -> None:
    if not await is_platform_admin(db, user.id):
        raise PermissionDeniedError("Only the platform administrator can do this")


async def admin_list(db: AsyncSession, user: CurrentUser) -> list[AdminPracticeOut]:
    await _require_platform_admin(db, user)
    rows = (await db.scalars(select(PracticeProfile).order_by(
        PracticeProfile.verified_at.is_not(None), func.lower(PracticeProfile.display_name)))).all()
    out = []
    for p in rows:
        partners = (
            await db.scalars(
                select(User.email).join(UserRole, UserRole.user_id == User.id)
                .where(UserRole.company_id == p.company_id, UserRole.role == "System Manager")
            )
        ).all()
        out.append(AdminPracticeOut(**_profile_out(p).model_dump(), partners=sorted(partners)))
    return out


async def admin_verify(db: AsyncSession, company_id: uuid.UUID, verified: bool, user: CurrentUser) -> AdminPracticeOut:
    await _require_platform_admin(db, user)
    profile = await db.scalar(select(PracticeProfile).where(PracticeProfile.company_id == company_id))
    if profile is None:
        raise NotFoundError("Practice profile not found")
    before = serialize_document(profile)
    profile.verified_at = datetime.now(UTC) if verified else None
    profile.verified_by = user.id if verified else None
    profile.modified_by = user.id
    await db.flush()
    await log_audit(db, doctype="Practice Profile", document_id=profile.id, action="UPDATE", user_id=user.id,
                    company_id=company_id, data_before=before, data_after=serialize_document(profile))
    await db.commit()
    return next(p for p in await admin_list(db, user) if p.company_id == company_id)


async def admin_suspend(
    db: AsyncSession, company_id: uuid.UUID, suspend: bool, reason: str | None, user: CurrentUser
) -> AdminPracticeOut:
    """Pause a practice (not listed, not found, no new requests) or lift the pause. What it
    already has is unchanged: each business ends its own access."""
    await _require_platform_admin(db, user)
    profile = await db.scalar(select(PracticeProfile).where(PracticeProfile.company_id == company_id))
    if profile is None:
        profile = await ensure_profile(db, company_id, user.id)
    if suspend and not (reason or "").strip():
        raise ValidationError("Give the reason for pausing this practice", field="reason")
    before = serialize_document(profile)
    profile.suspended_at = datetime.now(UTC) if suspend else None
    profile.suspended_reason = reason.strip() if suspend and reason else None
    profile.suspended_by = user.id if suspend else None
    profile.modified_by = user.id
    await db.flush()
    await log_audit(db, doctype="Practice Profile", document_id=profile.id, action="UPDATE", user_id=user.id,
                    company_id=company_id, data_before=before, data_after=serialize_document(profile))
    await db.commit()
    return next(p for p in await admin_list(db, user) if p.company_id == company_id)
