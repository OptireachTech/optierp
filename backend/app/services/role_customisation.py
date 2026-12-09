"""Customising a built-in role for one company (docs/USER_AND_ACCESS_MANAGEMENT_PLAN.md §6).

The first save copies the role into ``role_permissions`` rows with the company's id and records a
``CompanyRoleCustomisation``; ``app.core.permissions.applicable_rows`` then uses the copy instead
of the global defaults in that company only. Reset deletes both. Owners only.

Rules the editor and the server share:

* only built-in module and extra roles (Sales User, Stock Manager, Viewer, ...) can be changed:
  never the owner role, a practice role, or a role an engagement or assignment projects;
* each doctype offers the actions the permission catalogue gives it (submit / cancel / amend on
  documents only, the personal-data switches on sensitive ones);
* any action needs read; a doctype that can be changed needs read on what its form picks from
  (``needs_read``); every role reads the company;
* administration (users, roles, settings) is never added to a role that lacks it by default.

A release that adds a doctype to a default reaches every copy through ``sync_company``: added and
flagged new, unless the owner had taken it out (it is then in ``seen_doctypes``).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import set_company_context
from app.core.exceptions import NotFoundError, PermissionDeniedError, ValidationError
from app.core.permission_catalogue import BASELINE_READ, CATALOGUE, CHANGING_ACTIONS, MODULES
from app.core.permissions import ACTIONS, SUPERUSER_ROLE
from app.core.security import CurrentUser
from app.models.core import Company, CompanyRoleCustomisation, Role, RolePermission, User, UserRole
from app.schemas.organisation import CustomRoleDetailOut, CustomRoleOut, RoleRowOut
from app.services.audit import log_audit

CUSTOMISABLE_KINDS = frozenset({"module", "extra"})
FIELD_GATES = ("read_pii", "read_restricted")
# Never added to a role that does not have it by default: these run the organisation itself.
ADMIN_ONLY = frozenset({"User", "Role", "System Settings", "Workflow", "Naming Series"})
# Practice clients come from a partner's client assignments, never from a role: not offered.
ASSIGNMENT_MODULES = frozenset({"practice"})
_FLAGS = tuple(sorted(ACTIONS)) + FIELD_GATES

Grants = dict[str, set[str]]


def _flags_of(row: RolePermission) -> set[str]:
    return {a for a in _FLAGS if getattr(row, f"can_{a}", False)}


def _row(role: str, doctype: str, company_id: uuid.UUID | None, actions: set[str]) -> RolePermission:
    row = RolePermission(role=role, doctype=doctype, company_id=company_id)
    for action in _FLAGS:
        setattr(row, f"can_{action}", action in actions)
    return row


def editable_actions(doctype: str) -> tuple[str, ...]:
    entry = CATALOGUE[doctype]
    return entry.actions + (FIELD_GATES if entry.sensitive else ())


# --- reading -------------------------------------------------------------------------------


async def _rows(db: AsyncSession, role: str, company_id: uuid.UUID | None) -> Grants:
    cond = RolePermission.company_id.is_(None) if company_id is None else RolePermission.company_id == company_id
    out: Grants = {}
    for row in (await db.scalars(select(RolePermission).where(RolePermission.role == role, cond))).all():
        flags = _flags_of(row)
        if flags:
            out.setdefault(row.doctype, set()).update(flags)
    return out


async def defaults(db: AsyncSession, role: str) -> Grants:
    return await _rows(db, role, None)


async def customisation(db: AsyncSession, company_id: uuid.UUID, role: str) -> CompanyRoleCustomisation | None:
    return await db.scalar(
        select(CompanyRoleCustomisation).where(
            CompanyRoleCustomisation.company_id == company_id, CompanyRoleCustomisation.role == role
        )
    )


async def current(db: AsyncSession, company_id: uuid.UUID, role: str) -> Grants:
    """What the role gives in this company now: its copy, or the defaults widened by any
    company rows (``app.core.permissions.applicable_rows``)."""
    own = await _rows(db, role, company_id)
    if await customisation(db, company_id, role) is not None:
        return own
    merged = await defaults(db, role)
    for doctype, actions in own.items():
        merged.setdefault(doctype, set()).update(actions)
    return merged


async def _role(db: AsyncSession, name: str) -> Role:
    role = await db.scalar(select(Role).where(Role.name == name))
    if role is None:
        raise NotFoundError(f"No role called '{name}'")
    if (role.name == SUPERUSER_ROLE or role.kind not in CUSTOMISABLE_KINDS or not role.assignable
            or role.disabled or not role.is_system):
        raise ValidationError(f"{name} cannot be customised: only built-in module and extra roles can")
    return role


async def customisable_roles(db: AsyncSession) -> list[Role]:
    rows = await db.scalars(
        select(Role).where(Role.kind.in_(CUSTOMISABLE_KINDS), Role.assignable.is_(True),
                           Role.disabled.is_(False), Role.is_system.is_(True), Role.name != SUPERUSER_ROLE)
    )
    order = list(MODULES)
    return sorted(rows, key=lambda r: (order.index(r.module) if r.module in order else len(order),
                                       r.level != "manager", r.name))


async def holders(db: AsyncSession, company_id: uuid.UUID) -> dict[str, int]:
    rows = await db.execute(
        select(UserRole.role, func.count(func.distinct(UserRole.user_id)))
        .join(User, User.id == UserRole.user_id)
        .where(UserRole.company_id == company_id, User.is_active.is_(True))
        .group_by(UserRole.role)
    )
    return {role: count for role, count in rows.all()}


# --- the rules -----------------------------------------------------------------------------


def check(grants: Grants, default: Grants) -> Grants:
    """Normalise and validate ``grants`` (doctype -> actions). Returns the cleaned grants or
    raises ``ValidationError`` naming the first problem in plain words."""
    clean: Grants = {}
    for doctype, actions in grants.items():
        actions = set(actions)
        if not actions:
            continue
        if doctype not in CATALOGUE:
            raise ValidationError(f"Unknown document type '{doctype}'", field="grants")
        if doctype in ADMIN_ONLY and doctype not in default:
            raise ValidationError(f"{doctype} is for owners only and cannot be added to a role", field="grants")
        if CATALOGUE[doctype].module in ASSIGNMENT_MODULES and doctype not in default:
            raise ValidationError(f"{doctype} comes from client assignments, not from a role", field="grants")
        unknown = actions - set(editable_actions(doctype))
        if unknown:
            raise ValidationError(f"{doctype} has no {', '.join(sorted(unknown))}", field="grants")
        clean[doctype] = actions | {"read"}  # every other action needs read
    for doctype, actions in clean.items():
        if actions & CHANGING_ACTIONS:
            missing = [n for n in CATALOGUE[doctype].needs_read if "read" not in clean.get(n, set())]
            if missing:
                raise ValidationError(
                    f"{doctype} needs read on {', '.join(missing)}: its form picks from them", field="grants")
    for doctype in BASELINE_READ:
        if "read" not in clean.get(doctype, set()):
            raise ValidationError(f"Every role reads {doctype}", field="grants")
    return clean


def summary(grants: Grants) -> list[str]:
    """The role in plain words, one line per kind of right."""
    def names(pred) -> str:
        found = sorted(d for d, a in grants.items() if pred(a))
        return ", ".join(found[:8]) + (f" and {len(found) - 8} more" if len(found) > 8 else "")

    lines = []
    undo = names(lambda a: a & {"cancel", "amend", "delete"})
    submit = names(lambda a: "submit" in a)
    enter = names(lambda a: a & {"create", "write"} and "submit" not in a)
    view = names(lambda a: not a & (CHANGING_ACTIONS | {"cancel", "delete"}))
    if submit:
        lines.append(f"Creates and submits {submit}.")
    if enter:
        lines.append(f"Creates and edits {enter}.")
    if undo:
        lines.append(f"Can cancel, amend or delete {undo}.")
    else:
        lines.append("Cannot cancel, amend or delete anything.")
    if view:
        lines.append(f"Only views {view}.")
    pii = names(lambda a: "read_pii" in a)
    lines.append(f"Sees personal details on {pii}." if pii else "Personal details stay masked.")
    return lines


# --- what the editor shows ----------------------------------------------------------------


async def list_out(db: AsyncSession, user: CurrentUser) -> list[CustomRoleOut]:
    company_id = await _require_owner(db, user)
    counts = await holders(db, company_id)
    customs = {c.role: c for c in (await db.scalars(
        select(CompanyRoleCustomisation).where(CompanyRoleCustomisation.company_id == company_id))).all()}
    return [
        CustomRoleOut(
            name=r.name, description=r.description, kind=r.kind, module=r.module, level=r.level,
            customised=r.name in customs, customised_at=customs[r.name].modified if r.name in customs else None,
            holders=counts.get(r.name, 0), new_count=len(customs[r.name].new_doctypes or []) if r.name in customs else 0,
        )
        for r in await customisable_roles(db)
    ]


async def detail_out(db: AsyncSession, user: CurrentUser, role_name: str) -> CustomRoleDetailOut:
    company_id = await _require_owner(db, user)
    role = await _role(db, role_name)
    default = await defaults(db, role.name)
    now = await current(db, company_id, role.name)
    custom = await customisation(db, company_id, role.name)
    new = set(custom.new_doctypes or []) if custom else set()
    rows = [
        RoleRowOut(
            doctype=e.doctype, module=e.module, actions=list(editable_actions(e.doctype)),
            default=sorted(default.get(e.doctype, set())), current=sorted(now.get(e.doctype, set())),
            differs=default.get(e.doctype, set()) != now.get(e.doctype, set()), new=e.doctype in new,
            needs_read=list(e.needs_read), sensitive=e.sensitive,
        )
        for e in sorted(CATALOGUE.values(), key=lambda e: (list(MODULES).index(e.module), e.doctype))
        if (e.doctype not in ADMIN_ONLY and e.module not in ASSIGNMENT_MODULES) or e.doctype in default
    ]
    counts = await holders(db, company_id)
    return CustomRoleDetailOut(
        name=role.name, description=role.description, kind=role.kind, module=role.module, level=role.level,
        customised=custom is not None, customised_at=custom.modified if custom else None,
        holders=counts.get(role.name, 0), new_count=len(new), note=custom.note if custom else None,
        summary=summary(now), rows=rows, modules=dict(MODULES),
    )


# --- writing -------------------------------------------------------------------------------


async def _require_owner(db: AsyncSession, user: CurrentUser) -> uuid.UUID:
    from app.services.organisation import is_admin  # noqa: PLC0415

    if user.company_id is None or not await is_admin(db, user):
        raise PermissionDeniedError("Only an owner can change what a role may do")
    return user.company_id


def _as_lists(grants: Grants) -> dict[str, list[str]]:
    return {d: sorted(a) for d, a in sorted(grants.items())}


async def save(
    db: AsyncSession, user: CurrentUser, role_name: str, grants: dict[str, list[str]], note: str | None
) -> CompanyRoleCustomisation:
    company_id = await _require_owner(db, user)
    role = await _role(db, role_name)
    default = await defaults(db, role.name)
    clean = check({d: set(a) for d, a in grants.items()}, default)
    before = await current(db, company_id, role.name)
    await db.execute(delete(RolePermission).where(RolePermission.role == role.name,
                                                  RolePermission.company_id == company_id))
    for doctype, actions in clean.items():
        db.add(_row(role.name, doctype, company_id, actions))
    custom = await customisation(db, company_id, role.name)
    if custom is None:
        custom = CompanyRoleCustomisation(company_id=company_id, role=role.name, owner=user.id)
        db.add(custom)
    custom.seen_doctypes = sorted(default)
    custom.new_doctypes = []
    custom.note = note
    custom.modified_by = user.id
    await db.flush()
    await log_audit(db, doctype="Role Permission", document_id=custom.id, action="UPDATE", user_id=user.id,
                    company_id=company_id, data_before={"role": role.name, "grants": _as_lists(before)},
                    data_after={"role": role.name, "grants": _as_lists(clean), "note": note})
    await db.commit()
    return custom


async def reset(db: AsyncSession, user: CurrentUser, role_name: str) -> None:
    company_id = await _require_owner(db, user)
    role = await _role(db, role_name)
    custom = await customisation(db, company_id, role.name)
    if custom is None:
        raise ValidationError(f"{role.name} already uses the default")
    before = await current(db, company_id, role.name)
    await db.execute(delete(RolePermission).where(RolePermission.role == role.name,
                                                  RolePermission.company_id == company_id))
    await db.delete(custom)
    await db.flush()
    await log_audit(db, doctype="Role Permission", document_id=custom.id, action="DELETE", user_id=user.id,
                    company_id=company_id, data_before={"role": role.name, "grants": _as_lists(before)},
                    data_after={"role": role.name, "reset_to_default": True})
    await db.commit()


# --- new releases (plan §6.3) ----------------------------------------------------------------


@dataclass
class SyncResult:
    company_id: uuid.UUID
    role: str
    added: list[str]


async def sync_company(db: AsyncSession, company_id: uuid.UUID) -> list[SyncResult]:
    """Bring a company's copies up to date with the defaults: a doctype the default gained since
    the copy was made is added (and flagged new); one the owner took out stays out. Actions on a
    doctype the copy already has are left as the owner set them. The caller commits."""
    out = []
    customs = (await db.scalars(
        select(CompanyRoleCustomisation).where(CompanyRoleCustomisation.company_id == company_id))).all()
    for custom in customs:
        default = await defaults(db, custom.role)
        seen = set(custom.seen_doctypes or [])
        added = sorted(set(default) - seen)
        if not added:
            continue
        have = await _rows(db, custom.role, company_id)
        for doctype in added:
            if doctype not in have:
                db.add(_row(custom.role, doctype, company_id, default[doctype]))
        custom.seen_doctypes = sorted(seen | set(added))
        custom.new_doctypes = sorted(set(custom.new_doctypes or []) | set(added))
        out.append(SyncResult(company_id, custom.role, added))
    await db.flush()
    return out


async def sync_all(db: AsyncSession) -> list[SyncResult]:
    """Every company, one at a time under its own RLS context (the table forces RLS)."""
    out = []
    for company_id in (await db.scalars(select(Company.id))).all():
        await set_company_context(db, company_id)
        out.extend(await sync_company(db, company_id))
    await db.commit()
    return out
