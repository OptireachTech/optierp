"""Organisations: what kind of tenant this is, who works in it, and how one is created.

docs/CA_CS_CLIENT_ONBOARDING_PLAN.md section 12. Every organisation is a company (tenant);
its type sits in the ``organisation_profile`` setting:

* ``business`` — runs its own books. After sign-up it gets a *self* practice-client row,
  which drives the same onboarding checklist, data migration and tie-out a practice uses
  for its clients.
* ``ca`` / ``cs`` / ``ca_cs`` — a practice. After sign-up it lands on Practice.

**Access profiles** are named bundles of existing roles, not a second permission model:
the role × doctype matrix stays the single source of truth, and a profile only decides
which roles a person is given. A member's profile is read back from the roles they hold
in this company. Projected roles (an assigned staff member's ``CS Associate``, a firm's
delegated roles in a client's tenant) are never a profile and never shown as one.
"""

from __future__ import annotations

import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import set_company_context
from app.core.exceptions import DuplicateError, PermissionDeniedError, ValidationError
from app.core.permissions import is_platform_admin
from app.core.security import CurrentUser, hash_password
from app.models.core import Company, SystemSetting, User, UserRole
from app.models.practice import PracticeClient, PracticeClientMember
from app.schemas.core import CompanyCreate, SystemSettingUpsert, UserCreate
from app.schemas.organisation import (
    AccessProfileOut,
    OrganisationOut,
    SignupIn,
    TeamMemberIn,
    TeamMemberOut,
    TeamMemberUpdate,
)
from app.schemas.practice import FirmProfileIn
from app.services import company as company_service
from app.services import module_flags as module_flags_service
from app.services import settings as settings_service
from app.services import user as user_service
from app.services.audit import log_audit
from app.services.secretarial.engagement import ALL_DELEGATED_ROLES

ORG_KEY = "organisation_profile"
DELEGATED_ROLES = frozenset(ALL_DELEGATED_ROLES)
PRACTICE_TYPES = frozenset({"ca", "cs", "ca_cs"})
_FIRM_TYPE = {"ca": "ca", "cs": "cs", "ca_cs": "both"}


@dataclass(frozen=True)
class Profile:
    key: str
    label: str
    description: str
    roles: tuple[str, ...]
    admin: bool = False


BUSINESS_PROFILES: tuple[Profile, ...] = (
    Profile("owner", "Owner", "Everything: settings, users, advisors and all records.", ("System Manager",),
            admin=True),
    Profile("accountant", "Accountant",
            "Accounts, GST, TDS, income tax, data import, plus sales, purchase and stock.",
            ("Accounts Manager", "Sales Manager", "Purchase Manager", "Stock Manager")),
    Profile("data_entry", "Data entry", "Enters invoices, payments, orders and stock; cannot cancel or set up.",
            ("Accounts User", "Sales User", "Purchase User", "Stock User")),
    Profile("company_secretary", "Company secretary (in-house)",
            "Meetings, registers, filings and the compliance calendar.", ("Company Secretary",)),
)
PRACTICE_PROFILES: tuple[Profile, ...] = (
    Profile("partner", "Partner",
            "Adds clients, connects businesses, manages the team and sees every client.",
            ("System Manager",), admin=True),
    Profile("staff", "Staff", "Works only on the clients a partner assigns.", ("Practice Staff",)),
)
_ALL_PROFILE_ROLES = frozenset(r for p in (*BUSINESS_PROFILES, *PRACTICE_PROFILES) for r in p.roles)


async def _invited_by_consent_link(db: AsyncSession, raw: str, email: str) -> bool:
    """True when ``raw`` is a live consent link sent to ``email``. Anything else is simply
    not an invitation: sign-up then follows its ordinary rules, and says nothing about why."""
    from app.services.practice.access_requests import PURPOSE  # noqa: PLC0415

    return await _invited_by_link(db, raw, email, PURPOSE)


async def _invited_by_link(db: AsyncSession, raw: str, email: str, purpose: str) -> bool:
    from app.services import email_tokens  # noqa: PLC0415

    try:
        token = await email_tokens.find(db, raw, purpose)
    except email_tokens.EmailLinkInvalid:
        return False
    return email_tokens.usable(token) and token.recipient_email == email


async def claim_practice_invite(raw: str, user: User, company_id: uuid.UUID) -> None:
    """After a practice signs up from a business's invitation, take the request into its
    Requests inbox (plan §6.6). Its own session: the claim reads across tenants."""
    from app.core.database import async_session_factory  # noqa: PLC0415
    from app.services.practice import appointments  # noqa: PLC0415

    acting = CurrentUser({"sub": str(user.id), "email": user.email, "company_id": str(company_id),
                          "roles": ["System Manager"]})
    async with async_session_factory() as session:
        await appointments.claim(session, raw, acting)


def profiles_for(org_type: str) -> tuple[Profile, ...]:
    return PRACTICE_PROFILES if org_type in PRACTICE_TYPES else BUSINESS_PROFILES


def profile_of(org_type: str, roles: set[str]) -> Profile | None:
    """The first profile whose every role this person holds (admin profiles first)."""
    for profile in profiles_for(org_type):
        if set(profile.roles) <= roles:
            return profile
    return None


# --- organisation profile --------------------------------------------------------


async def org_type(db: AsyncSession, company_id: uuid.UUID) -> str:
    rows = {
        r.key: r.value
        for r in (
            await db.scalars(
                select(SystemSetting).where(
                    SystemSetting.company_id == company_id,
                    SystemSetting.key.in_((ORG_KEY, "practice_profile")),
                )
            )
        ).all()
    }
    org = rows.get(ORG_KEY)
    if isinstance(org, dict) and org.get("org_type"):
        return str(org["org_type"])
    firm = rows.get("practice_profile")  # set up through the section 11 POC before types existed
    if isinstance(firm, dict) and firm.get("firm_type"):
        return {"ca": "ca", "cs": "cs", "both": "ca_cs"}.get(firm["firm_type"], "ca")
    return "business"


async def _roles_here(db: AsyncSession, user_id: uuid.UUID, company_id: uuid.UUID) -> set[str]:
    return set(
        (
            await db.scalars(
                select(UserRole.role).where(UserRole.user_id == user_id, UserRole.company_id == company_id)
            )
        ).all()
    )


async def is_admin(db: AsyncSession, user: CurrentUser, company_id: uuid.UUID | None = None) -> bool:
    """Owner of a business, partner of a practice, or the platform admin."""
    company_id = company_id or user.company_id
    if company_id is None:
        return False
    if await is_platform_admin(db, user.id):
        return True
    return "System Manager" in await _roles_here(db, user.id, company_id)


async def get_organisation(db: AsyncSession, user: CurrentUser) -> OrganisationOut:
    if user.company_id is None:
        raise ValidationError("No organisation is open")
    company = await db.get(Company, user.company_id)
    kind = await org_type(db, user.company_id)
    roles = await _roles_here(db, user.id, user.company_id)
    platform = await is_platform_admin(db, user.id)
    own_roles = roles - DELEGATED_ROLES
    advisor = bool(roles) and not own_roles and not platform
    profile = profile_of(kind, roles) if own_roles else None
    if platform and profile is None:
        profile = profiles_for(kind)[0]
    settings = get_settings()
    return OrganisationOut(
        company_id=user.company_id,
        name=company.company_name if company else "",
        org_type=kind,  # type: ignore[arg-type]
        is_practice=kind in PRACTICE_TYPES,
        my_profile=profile.key if profile else None,
        is_admin=bool(profile and profile.admin),
        acting_as_advisor=advisor,
        is_platform_admin=platform,
        profiles=[AccessProfileOut(key=p.key, label=p.label, description=p.description) for p in profiles_for(kind)],
        signup_open=settings.signup_enabled,
    )


# --- sign-up -----------------------------------------------------------------------


def signup_options() -> tuple[bool, bool]:
    settings = get_settings()
    return settings.signup_enabled, bool(settings.signup_code)


async def signup(db: AsyncSession, payload: SignupIn) -> tuple[User, Company]:
    """Create an organisation and its first administrator in one transaction.

    ``create_company`` checks its unique name/abbreviation before it writes or commits
    anything, so a clash rolls the new user back with it.
    """
    from app.services.practice import clients as client_service  # noqa: PLC0415 — avoids a cycle

    settings = get_settings()
    email = payload.email.lower()
    invited = await _invited_by_consent_link(db, payload.consent_token, email) if payload.consent_token else False
    if invited and payload.org_type != "business":
        raise ValidationError("A practice's request is answered by a business account", field="org_type")
    practice_invited = (
        await _invited_by_link(db, payload.practice_invite_token, email, "practice_invite")
        if payload.practice_invite_token else False
    )
    if practice_invited and payload.org_type not in PRACTICE_TYPES:
        raise ValidationError("A business's invitation is answered by a practice account", field="org_type")
    invited = invited or practice_invited
    if not invited:
        if not settings.signup_enabled:
            raise PermissionDeniedError("Sign-up is closed. Ask us for an account.")
        if settings.signup_code and (payload.signup_code or "").strip() != settings.signup_code:
            raise ValidationError("That sign-up code is not valid", field="signup_code")
    if await db.scalar(select(User.id).where(func.lower(User.email) == email)):
        raise DuplicateError("An account with this email already exists. Sign in instead.", field="email")
    if payload.org_type == "business":
        if "itr" in payload.services and payload.constitution != "company":
            raise ValidationError("Income tax in this version covers companies (ITR-6) only", field="services")
        if "secretarial" in payload.services and payload.constitution not in ("company", "llp"):
            raise ValidationError("Secretarial compliance applies to companies and LLPs only", field="services")

    user = User(
        id=uuid.uuid4(),
        email=email,
        first_name=payload.first_name,
        last_name=payload.last_name,
        hashed_password=hash_password(payload.password),
        # Holding a link we emailed to this address is proof of the mailbox.
        email_verified_at=datetime.now(UTC) if invited else None,
    )
    db.add(user)
    await db.flush()
    acting = CurrentUser({"sub": str(user.id), "email": email, "company_id": None, "roles": []})

    company = await company_service.create_company(  # also makes the user its System Manager
        db,
        CompanyCreate(
            company_name=payload.org_name,
            abbr=await client_service.unique_abbr(db, payload.org_name),
            default_currency="INR",
            country_code="IN",
            tax_id=payload.gstin if payload.org_type == "business" else None,
            pan=payload.pan,
        ),
        acting,
    )
    await set_company_context(db, company.id)
    user = await db.get(User, user.id)
    assert user is not None
    user.default_company_id = company.id
    acting = CurrentUser(
        {"sub": str(user.id), "email": email, "company_id": str(company.id), "roles": ["System Manager"]}
    )
    await settings_service.upsert_setting(
        db,
        SystemSettingUpsert(key=ORG_KEY, company_id=company.id, value={"org_type": payload.org_type}),
        acting,
    )
    if payload.org_type in PRACTICE_TYPES:
        await client_service.set_firm(
            db, FirmProfileIn(firm_type=_FIRM_TYPE[payload.org_type], firm_name=payload.org_name), acting
        )
    else:
        await ensure_self_client(db, acting, services=list(payload.services), constitution=payload.constitution,
                                 gstin=payload.gstin, pan=payload.pan, source_system=payload.source_system)
    await log_audit(db, doctype="Organisation", document_id=company.id, action="INSERT", user_id=user.id,
                    company_id=company.id, data_after={"org_type": payload.org_type, "name": payload.org_name})
    await db.commit()
    await db.refresh(user)
    return user, company


async def ensure_self_client(
    db: AsyncSession,
    user: CurrentUser,
    *,
    services: list[str] | None = None,
    constitution: str = "company",
    gstin: str | None = None,
    pan: str | None = None,
    source_system: str | None = None,
) -> PracticeClient:
    """A business's own onboarding row (relationship ``self``), created on first use."""
    assert user.company_id is not None
    row = await db.scalar(
        select(PracticeClient).where(
            PracticeClient.company_id == user.company_id, PracticeClient.relationship == "self"
        )
    )
    if row is not None:
        return row
    company = await db.get(Company, user.company_id)
    services = services or ["books", "gst"]
    entity_id = None
    if "secretarial" in services:
        from app.services.secretarial import entity as entity_service  # noqa: PLC0415

        await module_flags_service.update_module_flags(db, user.company_id, {"secretarial": True})
        await db.commit()
        await entity_service.ensure_bootstrap(db, user.company_id, user)
        entity_id = await _own_entity_id(db, user.company_id)
    row = PracticeClient(
        company_id=user.company_id,
        client_name=company.company_name if company else "My business",
        constitution=constitution,
        pan=pan or (company.pan if company else None),
        gstin=gstin or (company.tax_id if company else None),
        services=services,
        books_company_id=user.company_id,
        secretarial_entity_id=entity_id,
        relationship="self",
        source_system=source_system,
        owner=user.id,
        modified_by=user.id,
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return row


async def _own_entity_id(db: AsyncSession, company_id: uuid.UUID) -> uuid.UUID | None:
    from app.models.secretarial import SecretarialEntity  # noqa: PLC0415

    return await db.scalar(
        select(SecretarialEntity.id).where(
            SecretarialEntity.company_id == company_id, SecretarialEntity.linked_company_id == company_id
        ).limit(1)
    )


# --- team --------------------------------------------------------------------------


async def _require_admin(db: AsyncSession, user: CurrentUser) -> uuid.UUID:
    if user.company_id is None or not await is_admin(db, user):
        raise PermissionDeniedError("Only an owner or partner can manage the team")
    return user.company_id


async def list_team(db: AsyncSession, user: CurrentUser) -> list[TeamMemberOut]:
    if user.company_id is None:
        raise ValidationError("No organisation is open")
    company_id = user.company_id
    kind = await org_type(db, company_id)
    rows = (
        await db.execute(
            select(User, UserRole.role)
            .join(UserRole, UserRole.user_id == User.id)
            .where(UserRole.company_id == company_id)
        )
    ).all()
    by_user: dict[uuid.UUID, tuple[User, set[str]]] = {}
    for u, role in rows:
        by_user.setdefault(u.id, (u, set()))[1].add(role)
    counts = dict(
        (
            await db.execute(
                select(PracticeClientMember.user_id, func.count())
                .where(PracticeClientMember.company_id == company_id)
                .group_by(PracticeClientMember.user_id)
            )
        ).all()
    )
    from app.services import account_links  # noqa: PLC0415

    invites = await account_links.invite_states(db, company_id)
    out = []
    for u, roles in by_user.values():
        if not roles - DELEGATED_ROLES:
            continue  # an advisor from another firm: shown on Advisors, not here
        profile = profile_of(kind, roles)
        out.append(
            TeamMemberOut(
                user_id=u.id, full_name=u.full_name, email=u.email, profile=profile.key if profile else None,
                is_active=u.is_active, is_me=u.id == user.id, assigned_clients=counts.get(u.id, 0),
                invite_status=invites.get(u.id),
            )
        )
    return sorted(out, key=lambda m: (not m.is_me, m.full_name.lower()))


def _profile(kind: str, key: str) -> Profile:
    for p in profiles_for(kind):
        if p.key == key:
            return p
    raise ValidationError(f"Unknown access profile '{key}'", field="profile")


async def add_member(db: AsyncSession, payload: TeamMemberIn, user: CurrentUser) -> TeamMemberOut:
    """Add someone to the team. Without a password they are emailed an invitation and choose
    their own (Phase 4); with one, the admin passes it on and the member must replace it."""
    from app.services import account_links  # noqa: PLC0415

    company_id = await _require_admin(db, user)
    kind = await org_type(db, company_id)
    profile = _profile(kind, payload.profile)
    if await db.scalar(select(User.id).where(func.lower(User.email) == payload.email.lower())):
        raise DuplicateError("Someone already has an account with this email", field="email")
    invite = payload.password is None
    created = await user_service.create_user(
        db,
        UserCreate(
            email=payload.email, first_name=payload.first_name, last_name=payload.last_name,
            password=account_links.unusable_password() if invite else payload.password,
            default_company_id=company_id, roles=list(profile.roles),
        ),
        user,
        scope=company_id,
    )
    await set_company_context(db, company_id)
    member = await db.get(User, created.id)
    assert member is not None
    sent: bool | None = None
    if invite:
        sent = await account_links.send_team_invite(db, member, company_id, user, profile=profile.label,
                                                    note=profile.description)
    else:  # the admin chose this password, so the member must replace it
        member.must_change_password = True
    await db.commit()
    return TeamMemberOut(
        user_id=created.id, full_name=created.full_name, email=created.email, profile=profile.key,
        is_active=created.is_active, is_me=False, invite_status="pending" if invite else None, invite_sent=sent,
    )


async def _own_member(db: AsyncSession, member_id: uuid.UUID, company_id: uuid.UUID) -> User:
    """A member whose account belongs to this organisation (their home company is this one).
    Anything that can take over the account (a reset, an invitation) is only for those:
    otherwise one organisation's admin could take over an account another relies on."""
    roles = await _roles_here(db, member_id, company_id)
    member = await db.get(User, member_id) if roles - DELEGATED_ROLES else None
    if member is None:
        raise ValidationError("This person is not on your team")
    if member.default_company_id != company_id:
        raise PermissionDeniedError("This account belongs to another organisation. Ask them to reset it there.")
    return member


async def resend_invite(db: AsyncSession, member_id: uuid.UUID, user: CurrentUser) -> TeamMemberOut:
    from app.services import account_links  # noqa: PLC0415

    company_id = await _require_admin(db, user)
    member = await _own_member(db, member_id, company_id)
    state = (await account_links.invite_states(db, company_id)).get(member.id)
    if state is None:
        raise ValidationError("This person has already joined. Send a password reset link instead.")
    kind = await org_type(db, company_id)
    profile = profile_of(kind, await _roles_here(db, member.id, company_id))
    sent = await account_links.send_team_invite(
        db, member, company_id, user, profile=profile.label if profile else "a team member",
        note=profile.description if profile else "",
    )
    await db.commit()
    return TeamMemberOut(user_id=member.id, full_name=member.full_name, email=member.email,
                         profile=profile.key if profile else None, is_active=member.is_active, is_me=False,
                         invite_status="pending", invite_sent=sent)


async def send_member_reset_link(
    db: AsyncSession, isolated: AsyncSession, member_id: uuid.UUID, user: CurrentUser
) -> bool:
    """Email a team member a link to choose a new password (instead of a temporary one).
    Nothing changes until they use it."""
    from app.services import account_links  # noqa: PLC0415

    company_id = await _require_admin(db, user)
    if member_id == user.id:
        raise ValidationError("Use Forgot password on the sign-in page for your own account")
    member = await _own_member(db, member_id, company_id)
    if not member.is_active:
        raise ValidationError("This person's account is switched off")
    sent = await account_links.request_reset(isolated, member.email, requested_by=user.id)
    await log_audit(db, doctype="Team Member", document_id=member_id, action="UPDATE", user_id=user.id,
                    company_id=company_id, data_after={"reset_link_sent": True})
    await db.commit()
    return sent


def temporary_password() -> str:
    """Readable (no 0/O, 1/l/I) and strong enough to pass on once: ~57 bits."""
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789"
    body = "".join(secrets.choice(alphabet) for _ in range(10))
    return f"{body[:5]}-{body[5:]}!{secrets.randbelow(10)}"


async def reset_member_password(db: AsyncSession, member_id: uuid.UUID, user: CurrentUser) -> tuple[str, str]:
    """A new temporary password for a team member who forgot theirs (there is no email
    reset yet). Signs them out everywhere and makes them choose their own at next sign-in.

    Only for accounts that *belong* to this organisation (their home company is this one):
    otherwise one organisation's admin could take over an account another organisation
    relies on.
    """
    from app.services import auth_sessions  # noqa: PLC0415

    company_id = await _require_admin(db, user)
    if member_id == user.id:
        raise ValidationError("Use Change password for your own account")
    member = await _own_member(db, member_id, company_id)
    password = temporary_password()
    member.hashed_password = hash_password(password)
    member.must_change_password = True
    member.is_active = True
    await auth_sessions.revoke_all_for_user(db, member_id, reason="password_reset_by_admin")
    await log_audit(db, doctype="Team Member", document_id=member_id, action="UPDATE", user_id=user.id,
                    company_id=company_id, data_after={"password_reset": True})
    await db.commit()
    return member.email, password


async def _admins(db: AsyncSession, company_id: uuid.UUID) -> set[uuid.UUID]:
    return set(
        (
            await db.scalars(
                select(UserRole.user_id).where(
                    UserRole.company_id == company_id, UserRole.role == "System Manager"
                )
            )
        ).all()
    )


async def change_member(
    db: AsyncSession, member_id: uuid.UUID, payload: TeamMemberUpdate, user: CurrentUser
) -> TeamMemberOut:
    company_id = await _require_admin(db, user)
    kind = await org_type(db, company_id)
    profile = _profile(kind, payload.profile)
    roles = await _roles_here(db, member_id, company_id)
    if not roles - DELEGATED_ROLES:
        raise ValidationError("This person is not on your team")
    admins = await _admins(db, company_id)
    if member_id in admins and not profile.admin and len(admins) <= 1:
        raise ValidationError("Keep at least one owner or partner")
    # Swap profile roles only; projected roles (assignments) are managed elsewhere.
    await db.execute(
        delete(UserRole).where(
            UserRole.user_id == member_id, UserRole.company_id == company_id,
            UserRole.role.in_(_ALL_PROFILE_ROLES),
        )
    )
    for role in profile.roles:
        db.add(UserRole(user_id=member_id, role=role, company_id=company_id))
    await db.flush()
    await log_audit(db, doctype="Team Member", document_id=member_id, action="UPDATE", user_id=user.id,
                    company_id=company_id, data_after={"profile": profile.key})
    await db.commit()
    member = await db.get(User, member_id)
    assert member is not None
    return TeamMemberOut(user_id=member.id, full_name=member.full_name, email=member.email, profile=profile.key,
                         is_active=member.is_active, is_me=member.id == user.id)


async def remove_member(db: AsyncSession, member_id: uuid.UUID, user: CurrentUser) -> None:
    """Take someone off the team: their roles here, their client assignments (and so
    every access those projected), and the account itself if nothing else uses it."""
    from app.services.practice import assignments  # noqa: PLC0415

    company_id = await _require_admin(db, user)
    if member_id == user.id:
        raise ValidationError("You cannot remove yourself")
    roles = await _roles_here(db, member_id, company_id)
    if not roles - DELEGATED_ROLES:
        raise ValidationError("This person is not on your team")
    await assignments.remove_from_all_clients(db, company_id, member_id, user)
    await db.execute(
        delete(UserRole).where(
            UserRole.user_id == member_id, UserRole.company_id == company_id,
            UserRole.role.not_in(ALL_DELEGATED_ROLES),
        )
    )
    await db.flush()
    remaining = await db.scalar(select(func.count()).select_from(UserRole).where(UserRole.user_id == member_id))
    if not remaining:
        member = await db.get(User, member_id)
        if member is not None:
            member.is_active = False
    await log_audit(db, doctype="Team Member", document_id=member_id, action="DELETE", user_id=user.id,
                    company_id=company_id, data_after={"removed": True})
    await db.commit()
