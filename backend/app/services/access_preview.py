"""What a set of roles would let someone do here, before it is saved
(docs/USER_AND_ACCESS_MANAGEMENT_PLAN.md §21).

The New User form and the Team dialogs call this as roles are ticked, so whoever gives
access sees its effect first: module by module, document by document, which role gives
what, and anything worth knowing (a role that adds nothing, one meant for another kind of
organisation, a module switched off here). It works the access out exactly as
``organisation.member_access`` does for a saved member, including this company's own copy
of a role.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import PermissionDeniedError, ValidationError
from app.core.permission_catalogue import BASELINE_READ, CATALOGUE, MODULES, doctypes_in
from app.core.permissions import SUPERUSER_ROLE, effective_permissions
from app.core.security import CurrentUser
from app.models.core import Company, CompanyRoleCustomisation, Role
from app.schemas.organisation import (
    AccessPreviewOut,
    DoctypeAccessOut,
    ModulePreviewOut,
    RoleEffectOut,
)
from app.services import module_flags as module_flags_service
from app.services.organisation import PRACTICE_TYPES, is_admin, module_level, org_type
from app.services.role_customisation import summary

FIELD_GATES = frozenset({"read_pii", "read_restricted"})
# Most access first, so the modules that matter most lead the list.
_RANK = {"full": 0, "manage": 1, "enter": 2, "view": 3, "lookup": 4, "none": 5}


def _covers(have: dict[str, set[str]], want: dict[str, set[str]]) -> bool:
    return all(actions <= have.get(doctype, set()) for doctype, actions in want.items())


def _without_baseline(grants: dict[str, set[str]]) -> dict[str, set[str]]:
    """Every role reads the company (BASELINE_READ) so its forms can show it: not worth
    listing, and it would put Setup at View for everyone."""
    return {d: a for d, a in grants.items() if not (d in BASELINE_READ and a - FIELD_GATES <= {"read"})}


def _union(grants: list[dict[str, set[str]]]) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for g in grants:
        for doctype, actions in g.items():
            out.setdefault(doctype, set()).update(actions)
    return out


def _module_rows(module: str, permissions: dict[str, set[str]]) -> list[DoctypeAccessOut]:
    return [
        DoctypeAccessOut(doctype=d, actions=sorted(permissions[d] - FIELD_GATES), document=CATALOGUE[d].submittable)
        for d in sorted(doctypes_in(module))
        if permissions.get(d, set()) - FIELD_GATES
    ]


async def preview(db: AsyncSession, user: CurrentUser, role_names: list[str]) -> AccessPreviewOut:
    if user.company_id is None:
        raise ValidationError("No organisation is open")
    company_id = user.company_id
    if not await is_admin(db, user):
        raise PermissionDeniedError("Only an owner or partner can give access")

    wanted = list(dict.fromkeys(role_names))
    found = {r.name: r for r in (await db.scalars(select(Role).where(Role.name.in_(wanted or [""])))).all()}
    unknown = [r for r in wanted if r not in found]
    if unknown:
        raise ValidationError(f"Unknown roles: {', '.join(unknown)}", field="roles")

    company = await db.get(Company, company_id)
    kind = await org_type(db, company_id)
    flags = await module_flags_service.get_module_flags(db, company_id)
    customised = set(
        (
            await db.scalars(
                select(CompanyRoleCustomisation.role).where(CompanyRoleCustomisation.company_id == company_id)
            )
        ).all()
    )

    owner = SUPERUSER_ROLE in wanted
    per_role = {name: _without_baseline(await effective_permissions(db, [name], company_id)) for name in wanted}
    permissions = {} if owner else _union(list(per_role.values()))

    warnings: list[str] = []
    roles_out: list[RoleEffectOut] = []
    for name in wanted:
        role = found[name]
        mine = per_role[name]
        others = [per_role[o] for o in wanted if o != name]
        adds_nothing = bool(others) and name != SUPERUSER_ROLE and (owner or _covers(_union(others), mine))
        roles_out.append(
            RoleEffectOut(
                name=name,
                description=role.description,
                kind=role.kind,
                customised=name in customised,
                summary=(["Everything: every module, every action, users, roles, settings and advisors."]
                         if name == SUPERUSER_ROLE else summary(mine)),
                adds_nothing=adds_nothing,
            )
        )
        if not role.assignable or role.disabled:
            warnings.append(f"{name} cannot be given by hand: it comes from an engagement or a client assignment.")
        elif kind == "business" and role.kind == "practice":
            warnings.append(f"{name} is for a CA or CS practice. In a business it opens no records.")
        elif kind in PRACTICE_TYPES and role.kind == "module":
            warnings.append(f"{name} is for a business's own team. A practice's staff work on clients "
                            "through their client assignments instead.")

    if owner and len(wanted) > 1:
        warnings.insert(0, f"{SUPERUSER_ROLE} already gives everything, so the other roles add nothing.")
    elif not owner:
        for r in roles_out:
            if r.adds_nothing:
                cover = next((o for o in wanted if o != r.name and _covers(per_role[o], per_role[r.name])), None)
                warnings.append(
                    f"{r.name} adds nothing: {cover} already allows everything it does." if cover
                    else f"{r.name} adds nothing: the other roles together already allow everything it does."
                )

    modules: list[ModulePreviewOut] = []
    no_access: list[str] = []
    # A business has no Practice screens: a business role that reads a practice record (Accounts
    # User) opens nothing there, so it is not listed unless a practice role was chosen.
    practice_role = any(found[n].kind == "practice" for n in wanted)
    for key, label in MODULES.items():
        if key == "practice" and kind not in PRACTICE_TYPES and not practice_role and not owner:
            continue
        level = "full" if owner else module_level(key, permissions)
        if level == "none":
            if key != "practice" or kind in PRACTICE_TYPES:
                no_access.append(label)
            continue
        in_module = set(doctypes_in(key))
        modules.append(
            ModulePreviewOut(
                module=key, label=label, level=level,
                doctypes=[] if owner else _module_rows(key, permissions),
                from_roles=[SUPERUSER_ROLE] if owner else [
                    n for n in wanted if any(per_role[n].get(d, set()) - FIELD_GATES for d in in_module)
                ],
                enabled=flags.get(key, True),
            )
        )
        if not flags.get(key, True):
            warnings.append(f"{label} is switched off for this company, so they will not see it "
                            "until it is switched on in Settings.")
    modules.sort(key=lambda m: _RANK[m.level])

    return AccessPreviewOut(
        company_name=company.company_name if company else "",
        owner=owner,
        roles=roles_out,
        modules=modules,
        no_access=[] if owner else no_access,
        sees_personal_data=sorted(d for d, a in permissions.items() if "read_pii" in a),
        warnings=warnings,
    )
