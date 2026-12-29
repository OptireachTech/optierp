"""Which job's Home a person gets (docs/ROLE_DASHBOARD_PLAN.md §2, §5).

A persona is a list of Home cards in the order that job needs them. It comes from the person's
roles in the active company, through the role classification of migration 0129 (``roles.kind`` and
``roles.module``), so an owner's own roles (made under Setup → Roles) map by their module too. The
permission check still runs on every card: a persona only orders and narrows what the person may see.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ValidationError
from app.core.permissions import SUPERUSER_ROLE
from app.models.core import Role
from app.models.practice import PracticeProfile


@dataclass(frozen=True)
class Persona:
    key: str
    label: str
    cards: tuple[str, ...]


_MONEY = ("cash_bank", "receivables", "payables", "collections", "expenses", "bank_unreconciled")
_COMPLIANCE = ("obligations", "meetings", "evidence_pending", "sec_tasks", "sec_approvals", "dsc_expiring")

PERSONAS: dict[str, Persona] = {p.key: p for p in (
    Persona("owner", "Owner", (
        "sales", "profit", "cash_bank", "receivables", "payables", "purchases", "tax_due", "obligations", "drafts",
        "collections", "expenses", "stock_value", "low_stock", "production", "sales_orders", "purchase_orders",
        "customers", "suppliers", "bank_unreconciled", "meetings", "sec_approvals",
    )),
    Persona("practice", "Practice", (
        "practice_due", "practice_clients", "obligations", "meetings", "sec_tasks", "evidence_pending",
        "sec_approvals", "dsc_expiring", "drafts",
    )),
    Persona("accounts", "Accounts", (
        *_MONEY, "drafts", "tax_due", "profit", "sales", "purchases", "practice_due", "practice_clients", "sec_approvals",
    )),
    Persona("compliance", "Compliance", (*_COMPLIANCE, "practice_due", "practice_clients")),
    Persona("sales", "Sales", (
        "sales", "sales_orders", "quotations", "receivables", "customers", "drafts", "low_stock",
    )),
    Persona("purchase", "Purchase", (
        "purchases", "purchase_orders", "payables", "material_requests", "suppliers", "drafts", "low_stock",
    )),
    Persona("manufacturing", "Production", (
        "production", "job_cards", "quality_pending", "production_output", "low_stock", "drafts",
    )),
    Persona("stock", "Stock and warehouse", (
        "stock_value", "low_stock", "goods_to_receive", "goods_to_dispatch", "material_requests", "drafts",
    )),
    Persona("viewer", "Viewer", (
        "sales", "profit", "cash_bank", "receivables", "payables", "purchases", "stock_value", "low_stock", "production",
        "tax_due", "sales_orders", "purchase_orders", "customers", "suppliers", "collections", "expenses",
    )),
    Persona("custom", "My work", ()),  # every card the person may read, catalogue order
)}

# When roles give several personas, the first of these is the Home; the rest follow it.
PRIORITY = ("owner", "practice", "accounts", "compliance", "sales", "purchase", "manufacturing", "stock", "viewer")

MODULE_PERSONA = {
    "selling": "sales", "buying": "purchase", "stock": "stock", "manufacturing": "manufacturing",
    "accounting": "accounts", "taxation": "accounts", "assets": "accounts", "data_migration": "accounts",
    "secretarial": "compliance", "practice": "practice",
}

SECTIONS: dict[str, str] = {
    "money": "Money", "work": "Your work", "sales": "Sales", "purchase": "Purchase", "stock": "Stock",
    "production": "Production", "compliance": "Compliance", "practice": "Clients",
}


def persona_of_role(name: str, kind: str | None, module: str | None) -> str | None:
    """The persona one role stands for, or None for a role that says nothing about the job
    (an inactive role, or an extra one with no module)."""
    if name == SUPERUSER_ROLE or kind == "owner":
        return "owner"
    if name in ("Viewer", "Practice Viewer"):
        return "viewer"
    if kind == "delegated":  # a firm person inside a client that consented
        return "compliance" if name.startswith("Delegated CS") else "accounts"
    if kind == "projected":  # a firm person inside a managed client (Practice Accountant / Preparer)
        return "accounts"
    if kind == "practice":
        return "practice"
    return MODULE_PERSONA.get(module or "")


def order_personas(found: set[str]) -> list[str]:
    return [p for p in PRIORITY if p in found] or ["custom"]


@dataclass
class Resolved:
    key: str
    label: str
    all: list[str]
    roles: list[str]
    profile: str | None = None
    profile_label: str | None = None
    shown: list[str] = field(default_factory=list)  # the personas whose cards are shown, in order


async def resolve(
    db: AsyncSession, company_id: uuid.UUID, roles: set[str], *, owner: bool, requested: str | None = None
) -> Resolved:
    from app.services import organisation  # noqa: PLC0415 — heavy module, only needed here

    rows = (await db.execute(select(Role.name, Role.kind, Role.module).where(Role.name.in_(roles)))).all() if roles else []
    info = {r.name: (r.kind, r.module) for r in rows}
    found = {p for name in roles if (p := persona_of_role(name, *info.get(name, (None, None))))}
    if owner:
        found.add("owner")
    is_practice = await db.scalar(select(PracticeProfile.id).where(PracticeProfile.company_id == company_id)) is not None
    if is_practice and "owner" in found:
        found.add("practice")  # a partner: the clients come first, the firm's own books after
    ordered = order_personas(found)
    if is_practice and "owner" in found:
        ordered = ["practice", *[p for p in ordered if p != "practice"]]

    if requested is not None:
        if requested not in PERSONAS:
            raise ValidationError(f"persona must be one of {', '.join(PERSONAS)}", field="persona")
        if requested not in ordered and "owner" not in found:
            raise ValidationError("That Home is not one of yours: pick one of persona.all", field="persona")
        shown = [requested]
    else:
        shown = ordered

    kind = await organisation.org_type(db, company_id)
    key = organisation.preset_key(kind, set(roles))
    label = None
    if key == organisation.CUSTOM:
        label = "Custom"
    elif key:
        label = next((p.label for p in organisation.profiles_for(kind) if p.key == key), None)
    primary = shown[0]
    return Resolved(key=primary, label=PERSONAS[primary].label, all=ordered, roles=sorted(roles),
                    profile=key, profile_label=label, shown=shown)


def card_order(shown: list[str], catalogue: list[str], *, view_all: bool) -> list[str]:
    """The card keys to compute, in display order: each shown persona's list in turn, then (for
    ``view=all`` or the custom persona) every other card in catalogue order."""
    out: list[str] = []
    for p in shown:
        for key in PERSONAS[p].cards:
            if key not in out:
                out.append(key)
    if view_all or "custom" in shown:
        out.extend(k for k in catalogue if k not in out)
    return out
