"""User & role-assignment service — Module 01."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.exceptions import (
    AuthenticationError,
    DuplicateError,
    NotFoundError,
    PermissionDeniedError,
    ValidationError,
)
from app.core.security import CurrentUser, hash_password, verify_password
from app.models.core import Role, User, UserRole
from app.schemas.core import UserCreate, UserUpdate
from app.services.audit import log_audit, serialize_document
from app.services.pagination import paginate


async def _validate_roles(db: AsyncSession, role_names: list[str]) -> None:
    """Roles a person may be given by hand. Delegated and projected roles are written only by
    engagement and assignment code (one assigned here is explained by no grant and would be
    deleted at the next resync); inactive and disabled roles are not offered at all
    (docs/USER_AND_ACCESS_MANAGEMENT_PLAN.md §7.1)."""
    if not role_names:
        return
    roles = {
        r.name: r for r in (await db.execute(select(Role).where(Role.name.in_(role_names)))).scalars().all()
    }
    missing = [r for r in role_names if r not in roles]
    if missing:
        raise ValidationError(f"Unknown roles: {', '.join(missing)}", field="roles")
    refused = sorted(name for name, r in roles.items() if not r.assignable or r.disabled)
    if refused:
        raise ValidationError(
            f"These roles cannot be given by hand: {', '.join(refused)}. Access for an advisor comes "
            "from their engagement, and for practice staff from their client assignments.",
            field="roles",
        )


# --- Admin scope ---------------------------------------------------------------------
#
# ``scope`` is the company an administrator is confined to (``permissions.admin_scope``),
# or ``None`` for the platform admin. ``users`` and ``user_roles`` carry no RLS policy, so
# these filters are the only thing keeping one company's administrator out of another's
# people (docs/SECURITY_AUDIT_2026-11-13.md C1, C3).

# Changing these on an account that also belongs elsewhere would let one company's admin
# lock out, or take over, someone another company (or a CA firm) relies on.
_CREDENTIAL_FIELDS = frozenset({"password", "is_active", "default_company_id"})


def _member_of(company_id: uuid.UUID):
    """A user belongs to a company if they hold a role there, or it is their default."""
    return or_(
        User.default_company_id == company_id,
        User.id.in_(select(UserRole.user_id).where(UserRole.company_id == company_id)),
    )


def _belongs_elsewhere(user: User, scope: uuid.UUID) -> bool:
    if user.default_company_id not in (None, scope):
        return True
    return any(r.company_id != scope for r in user.roles)  # NULL = platform-wide, also elsewhere


async def create_user(
    db: AsyncSession,
    payload: UserCreate,
    acting_user: CurrentUser | None,
    scope: uuid.UUID | None = None,
) -> User:
    if scope is not None:
        if payload.default_company_id not in (None, scope):
            raise PermissionDeniedError("You can only add users to your own company")
        # Roles are stored against default_company_id; left NULL they would be platform-wide.
        payload = payload.model_copy(update={"default_company_id": scope})
    if await db.scalar(select(User).where(User.email == payload.email.lower())):
        raise DuplicateError("A user with this email already exists", field="email")
    await _validate_roles(db, payload.roles)

    user = User(
        id=uuid.uuid4(),
        email=payload.email.lower(),
        first_name=payload.first_name,
        last_name=payload.last_name,
        hashed_password=hash_password(payload.password),
        language=payload.language,
        time_zone=payload.time_zone,
        default_company_id=payload.default_company_id,
        owner=acting_user.id if acting_user else None,
    )
    db.add(user)
    await db.flush()
    for role in payload.roles:
        db.add(UserRole(user_id=user.id, role=role, company_id=payload.default_company_id))
    await db.flush()
    await log_audit(
        db,
        doctype="User",
        document_id=user.id,
        action="INSERT",
        user_id=acting_user.id if acting_user else user.id,
        company_id=payload.default_company_id,
        data_after={k: v for k, v in serialize_document(user).items() if k != "hashed_password"},
    )
    await db.commit()
    await db.refresh(user)
    return user


async def authenticate(db: AsyncSession, email: str, password: str) -> User:
    user = await db.scalar(
        select(User).options(selectinload(User.roles)).where(User.email == email.lower())
    )
    if user is None or not verify_password(password, user.hashed_password):
        raise AuthenticationError("Incorrect email or password")
    if not user.is_active:
        raise AuthenticationError("User account is disabled")
    user.last_login = datetime.now(UTC)
    await db.commit()
    return user


async def get_user(db: AsyncSession, user_id: uuid.UUID) -> User:
    user = await db.scalar(
        select(User).options(selectinload(User.roles)).where(User.id == user_id)
    )
    if user is None:
        raise NotFoundError("User not found")
    return user


async def get_user_in_scope(db: AsyncSession, user_id: uuid.UUID, scope: uuid.UUID | None) -> User:
    """``get_user`` for administration: a user outside ``scope`` is reported as not found,
    not forbidden, so ids from other companies cannot be confirmed to exist."""
    user = await get_user(db, user_id)
    if scope is not None and user.default_company_id != scope and all(
        r.company_id != scope for r in user.roles
    ):
        raise NotFoundError("User not found")
    return user


async def list_users(
    db: AsyncSession,
    page: int = 1,
    page_size: int = 20,
    search: str | None = None,
    scope: uuid.UUID | None = None,
) -> tuple[list[User], int]:
    stmt = select(User).order_by(User.email)
    if scope is not None:
        stmt = stmt.where(_member_of(scope))
    if search:
        like = f"%{search}%"
        stmt = stmt.where(
            User.email.ilike(like) | User.first_name.ilike(like) | User.last_name.ilike(like)
        )
    return await paginate(db, stmt, page, page_size)


async def update_user(
    db: AsyncSession,
    user_id: uuid.UUID,
    payload: UserUpdate,
    acting_user: CurrentUser,
    scope: uuid.UUID | None = None,
) -> User:
    user = await get_user_in_scope(db, user_id, scope)
    before = {k: v for k, v in serialize_document(user).items() if k != "hashed_password"}
    data = payload.model_dump(exclude_unset=True)

    if scope is not None:
        if "default_company_id" in data and data["default_company_id"] != scope:
            raise PermissionDeniedError("You can only assign users to your own company")
        touched = _CREDENTIAL_FIELDS & data.keys()
        if touched and _belongs_elsewhere(user, scope):
            raise PermissionDeniedError(
                "This user also belongs to another company; only they or a platform "
                f"administrator can change: {', '.join(sorted(touched))}"
            )

    roles = data.pop("roles", None)
    password = data.pop("password", None)
    for field, value in data.items():
        setattr(user, field, value)
    if password:
        user.hashed_password = hash_password(password)
    if roles is not None:
        await _validate_roles(db, roles)
        # Platform admin keeps the old meaning (roles for the user's default company); a
        # company admin only ever replaces the roles held in its own company.
        target = scope if scope is not None else user.default_company_id
        company_match = UserRole.company_id.is_(None) if target is None else UserRole.company_id == target
        await db.execute(delete(UserRole).where(UserRole.user_id == user.id, company_match))
        for role in roles:
            db.add(UserRole(user_id=user.id, role=role, company_id=target))
    user.modified_by = acting_user.id
    await db.flush()
    await log_audit(
        db,
        doctype="User",
        document_id=user.id,
        action="UPDATE",
        user_id=acting_user.id,
        company_id=acting_user.company_id,
        data_before=before,
        data_after={k: v for k, v in serialize_document(user).items() if k != "hashed_password"},
    )
    await db.commit()
    return await get_user(db, user.id)
