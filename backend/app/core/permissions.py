"""RBAC permission engine — mirrors ``frappe.has_permission()``.

Permissions are granted per (role, doctype) in the ``role_permission`` table
with boolean action flags (read/write/create/delete/submit/cancel/amend/
print/email/report) and an ``if_owner`` qualifier. A user holds roles via
``user_role`` (optionally scoped to a company). "System Manager" is a
superuser role, as in ERPNext.
"""

import uuid
from typing import Annotated, Any

from fastapi import Depends, Request
from pydantic import BaseModel
from sqlalchemy import and_, exists, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import PermissionDeniedError
from app.core.field_masking import mask_with, note_clearance, strip_with
from app.core.security import CurrentUser, get_current_user, get_tenant_db
from app.models.core import CompanyRoleCustomisation, RolePermission, UserRole

SUPERUSER_ROLE = "System Manager"

ACTIONS = frozenset(
    {
        "read", "write", "create", "delete", "submit", "cancel", "amend", "print", "email", "report",
        # Privacy Phase 2 (docs/DATA_PRIVACY_ARCHITECTURE.md §5): "view / download / export as
        # three separate permissions" — download fetches one attachment's bytes (a presigned
        # URL), export is the bulk multi-file endpoint. Both independent of "read", which only
        # covers metadata.
        "download", "export",
    }
)


def applicable_rows(company_id: uuid.UUID | None):
    """The ``role_permissions`` rows that apply in ``company_id``
    (docs/USER_AND_ACCESS_MANAGEMENT_PLAN.md §6.1):

    * a role the company has customised: its own copy (the company's rows) and nothing else, so
      an owner can take an action *away* from a built-in role in their company;
    * any other role: the global defaults, plus company rows on top (they only widen).
    """
    customised = exists().where(
        CompanyRoleCustomisation.company_id == company_id,
        CompanyRoleCustomisation.role == RolePermission.role,
    )
    return or_(
        RolePermission.company_id == company_id,
        and_(RolePermission.company_id.is_(None), ~customised),
    )


async def get_user_roles(
    db: AsyncSession, user_id: uuid.UUID, company_id: uuid.UUID | None
) -> list[str]:
    """Roles assigned to the user globally or for the given company, each name once (a platform
    admin who also created the company holds System Manager both ways)."""
    stmt = select(UserRole.role).where(UserRole.user_id == user_id)
    if company_id is not None:
        stmt = stmt.where((UserRole.company_id == company_id) | (UserRole.company_id.is_(None)))
    else:
        stmt = stmt.where(UserRole.company_id.is_(None))
    return list(dict.fromkeys((await db.execute(stmt)).scalars().all()))


async def is_platform_admin(db: AsyncSession, user_id: uuid.UUID) -> bool:
    """True only for a ``System Manager`` granted with ``company_id IS NULL``.

    Not answerable from the token: ``CurrentUser.roles`` merges global and company-scoped
    grants, and every company's creator holds a *company-scoped* System Manager. Anything
    that reaches past one company — platform-wide roles, global permission rows, users of
    other companies — must be gated on this, not on ``SUPERUSER_ROLE in user.roles``
    (docs/SECURITY_AUDIT_2026-11-13.md C1-C3).
    """
    stmt = (
        select(UserRole.user_id)
        .where(
            UserRole.user_id == user_id,
            UserRole.role == SUPERUSER_ROLE,
            UserRole.company_id.is_(None),
        )
        .limit(1)
    )
    return (await db.scalar(stmt)) is not None


async def admin_scope(db: AsyncSession, user: CurrentUser) -> uuid.UUID | None:
    """The company an administrative action is confined to, or ``None`` for the platform
    admin (unconfined). Everyone else is confined to the company their token is for."""
    if await is_platform_admin(db, user.id):
        return None
    if user.company_id is None:
        raise PermissionDeniedError("An active company is required")
    return user.company_id


async def has_permission(
    db: AsyncSession,
    user: CurrentUser,
    doctype: str,
    action: str,
    *,
    doc_owner: uuid.UUID | None = None,
) -> bool:
    """Check whether the user may perform ``action`` on ``doctype``.

    ``doc_owner`` enables the ``if_owner`` rule: a permission row flagged
    if_owner only matches when the user owns the specific document.
    """
    if action not in ACTIONS:
        raise ValueError(f"Unknown permission action: {action}")
    if SUPERUSER_ROLE in user.roles:
        return True

    flag = getattr(RolePermission, f"can_{action}")
    stmt = (
        select(RolePermission.if_owner)
        .where(
            RolePermission.role.in_(user.roles or [""]),
            RolePermission.doctype == doctype,
            flag.is_(True),
        )
        .where(applicable_rows(user.company_id))
    )
    rows = (await db.execute(stmt)).scalars().all()
    for if_owner in rows:
        if not if_owner:
            return True
        if doc_owner is not None and doc_owner == user.id:
            return True
    return False


async def effective_permissions(
    db: AsyncSession, roles: set[str] | list[str], company_id: uuid.UUID | None
) -> dict[str, set[str]]:
    """``{doctype: {action, ...}}`` that ``roles`` give in ``company_id``: the OR of the rows
    that apply there (``applicable_rows``), as ``has_permission`` would decide (``if_owner`` rows
    count as granted; they are narrowed per document). Superuser is not expanded here: callers
    treat ``System Manager`` as everything. Field gates appear as ``read_pii`` /
    ``read_restricted``."""
    if not roles:
        return {}
    flags = [f"can_{a}" for a in sorted(ACTIONS)] + ["can_read_pii", "can_read_restricted"]
    rows = (
        await db.execute(
            select(RolePermission).where(
                RolePermission.role.in_(list(roles)),
                applicable_rows(company_id),
            )
        )
    ).scalars().all()
    out: dict[str, set[str]] = {}
    for row in rows:
        granted = {f.removeprefix("can_") for f in flags if getattr(row, f, False)}
        if granted:
            out.setdefault(row.doctype, set()).update(granted)
    return out


async def get_field_clearance(
    db: AsyncSession, user: CurrentUser, doctype: str
) -> tuple[bool, bool]:
    """(can_read_pii, can_read_restricted) — the field-level gates layered on top of
    ``can_read`` (Section 4 / Privacy Phase 1). Independent of ``if_owner``: a field's
    tier is a property of the column, not of who owns the specific row, so a viewer's
    clearance is the same whether or not they're looking at their own record. OR'd
    across every matching role row, same as ``has_permission``.
    """
    if SUPERUSER_ROLE in user.roles:
        return True, True

    stmt = select(RolePermission.can_read_pii, RolePermission.can_read_restricted).where(
        RolePermission.role.in_(user.roles or [""]),
        RolePermission.doctype == doctype,
        applicable_rows(user.company_id),
    )
    rows = (await db.execute(stmt)).all()
    can_read_pii = any(row[0] for row in rows)
    can_read_restricted = any(row[1] for row in rows)
    return can_read_pii, can_read_restricted


async def mask_for_caller(
    db: AsyncSession, user: CurrentUser, doctype: str, data: Any, model: type[BaseModel]
) -> Any:
    """For a route marked ``masked_in_route`` (``app/core/field_masking.py``): hide, in place,
    the fields of ``data`` (JSON-shaped: a dumped ``model``, or a list of them) that ``user`` is
    not cleared to see on ``doctype``. Returns ``data``."""
    mask_with(data, model, await get_field_clearance(db, user, doctype))
    return data


async def strip_for_caller(
    db: AsyncSession, user: CurrentUser, doctype: str, data: Any, model: type[BaseModel]
) -> Any:
    """The save side of ``mask_for_caller``: drop the blanks a masked form sends back for fields
    ``user`` cannot see on ``doctype``, so they leave the stored value alone. Returns ``data``."""
    strip_with(data, model, await get_field_clearance(db, user, doctype))
    return data


async def _clearance_any(db: AsyncSession, user: CurrentUser, doctypes: list[str]) -> tuple[bool, bool]:
    """A route open to several doctypes: the caller is cleared through any one they hold."""
    pii = restricted = False
    for doctype in doctypes:
        can_pii, can_restricted = await get_field_clearance(db, user, doctype)
        pii, restricted = pii or can_pii, restricted or can_restricted
    return pii, restricted


def require_any_permission(*pairs: tuple[str, str]):
    """FastAPI dependency factory: 403 unless the user holds at least one of the
    ``(doctype, action)`` permissions. For screens two kinds of user share, e.g. the GST
    settings a GST advisor must read but only the business may change."""

    async def _check(
        request: Request,
        current_user: Annotated[CurrentUser, Depends(get_current_user)],
        db: Annotated[AsyncSession, Depends(get_tenant_db)],
    ) -> CurrentUser:
        for doctype, action in pairs:
            if await has_permission(db, current_user, doctype, action):
                async def clearance() -> tuple[bool, bool]:
                    granted = [d for d, a in pairs if await has_permission(db, current_user, d, a)]
                    return await _clearance_any(db, current_user, granted)

                await note_clearance(request, clearance)
                return current_user
        wanted = " or ".join(f"'{a}' on {d}" for d, a in pairs)
        raise PermissionDeniedError(f"Insufficient permissions: requires {wanted}")

    return _check


def require_permission(doctype: str, action: str):
    """FastAPI dependency factory: 403 unless the user holds the permission."""

    async def _check(
        request: Request,
        current_user: Annotated[CurrentUser, Depends(get_current_user)],
        db: Annotated[AsyncSession, Depends(get_tenant_db)],
    ) -> CurrentUser:
        if not await has_permission(db, current_user, doctype, action):
            raise PermissionDeniedError(
                f"Insufficient permissions: requires '{action}' on {doctype}"
            )
        # Personal data in the answer (and blanks sent back for it) follow the caller's
        # clearance on this doctype, as the metadata engine's do (app/core/field_masking.py).
        await note_clearance(request, lambda: get_field_clearance(db, current_user, doctype))
        return current_user

    return _check
