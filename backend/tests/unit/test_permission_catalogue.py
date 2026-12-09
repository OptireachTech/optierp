"""The permission catalogue stays complete, and built-in roles can use what they are given.

docs/USER_AND_ACCESS_MANAGEMENT_PLAN.md §6.2. Runs without a database, like
``test_rls_coverage.py``: it reads the routes, the registry, the report registry, the seed
and the source for every doctype string the permission check is asked about.

What it catches:

* a new screen checks a doctype the catalogue does not know (the editor and the launcher
  would never show it);
* a catalogue entry nothing checks any more (stale);
* a built-in role that can create or change a document but cannot read a master that
  document's form picks from (a Stock User raising a Delivery Note with no Customer list:
  fixed by migration 0129, the same kind of gap 0126 fixed for Address and Contact);
* submit / cancel / amend granted on a doctype that has no document life.
"""

from __future__ import annotations

import re
from pathlib import Path

from app.core.permission_catalogue import BASELINE_READ, CATALOGUE, CHANGING_ACTIONS, DOCUMENT_ACTIONS, MODULES
from app.core.permissions import ACTIONS
from app.main import app
from app.registry import REGISTRY
from app.services import reports as _reports  # noqa: F401  (import registers the reports)
from app.services.reports import registry as report_registry
from scripts.seed import DEFAULT_PERMISSIONS, seed_permission_matrix

APP_DIR = Path(__file__).resolve().parents[2] / "app"

# Field gates and the superuser are not doctype permissions.
_SUPERUSER = "System Manager"

_LITERAL = re.compile(
    r"""(?:require_permission|has_permission|require_any_permission)\((?:[^()"']*?,\s*)?["']([^"']+)["']"""
)
_PAIR = re.compile(
    r"""\(\s*["']([A-Z][^"']+)["']\s*,\s*["'](?:read|write|create|delete|submit|cancel|amend|print|email|report|"""
    r"""download|export)["']\s*\)"""
)


def _walk(routes):
    for route in routes:
        inner = getattr(route, "original_router", None)
        if inner is not None:
            yield from _walk(inner.routes)
        else:
            yield route


def _dependencies(dependant):
    for dep in dependant.dependencies:
        yield dep
        yield from _dependencies(dep)


def _route_doctypes() -> set[str]:
    """Doctypes named by the require_permission / require_any_permission dependencies of
    every route, read from the dependency closures (catches names held in constants)."""
    found: set[str] = set()
    for route in _walk(app.routes):
        dependant = getattr(route, "dependant", None)
        if dependant is None:
            continue
        for dep in _dependencies(dependant):
            fn = dep.call
            if getattr(fn, "__qualname__", "").split(".")[0] not in ("require_permission", "require_any_permission"):
                continue
            cells = dict(zip(fn.__code__.co_freevars, (c.cell_contents for c in fn.__closure__ or ())))
            if "doctype" in cells:
                found.add(cells["doctype"])
            for doctype, _action in cells.get("pairs", ()):
                found.add(doctype)
    return found


def _source_doctypes() -> set[str]:
    found: set[str] = set()
    for path in APP_DIR.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        found.update(m.group(1) for m in _LITERAL.finditer(text))
        found.update(m.group(1) for m in _PAIR.finditer(text))
    # ``has_permission(db, user, doctype, "read")`` with the doctype in a variable: the regex
    # then captures the action; the variable's value is covered by the route walk or seed.
    return found - ACTIONS


def _checked_doctypes() -> dict[str, set[str]]:
    sources: dict[str, set[str]] = {}

    def add(doctypes, source: str) -> None:
        for d in doctypes:
            sources.setdefault(d, set()).add(source)

    add(_route_doctypes(), "route")
    add(_source_doctypes(), "source")
    add((d.permission_name for d in REGISTRY.values()), "registry")
    add((r.permission[0] for r in report_registry.all_reports()), "report")
    add((doctype for _role, doctype, _actions in DEFAULT_PERMISSIONS), "seed")
    return sources


def test_every_checked_doctype_is_in_the_catalogue():
    missing = {d: sorted(s) for d, s in _checked_doctypes().items() if d not in CATALOGUE}
    assert not missing, (
        "Doctypes checked by the permission engine but missing from "
        f"app/core/permission_catalogue.py (add them with a module): {missing}"
    )


def test_no_stale_catalogue_entries():
    checked = _checked_doctypes()
    stale = sorted(d for d in CATALOGUE if d not in checked)
    assert not stale, f"Catalogue entries nothing checks any more (remove or wire up): {stale}"


def test_catalogue_entries_are_well_formed():
    for entry in CATALOGUE.values():
        assert entry.module in MODULES, entry
        for prerequisite in entry.needs_read:
            assert prerequisite in CATALOGUE, f"{entry.doctype} needs unknown doctype {prerequisite!r}"
            assert prerequisite != entry.doctype


def test_built_in_roles_can_read_what_their_documents_need():
    gaps: list[str] = []
    for role, grants in seed_permission_matrix().items():
        if role == _SUPERUSER:
            continue
        for doctype, actions in grants.items():
            if not actions & CHANGING_ACTIONS:
                continue
            entry = CATALOGUE.get(doctype)
            for prerequisite in entry.needs_read if entry else ():
                if "read" not in grants.get(prerequisite, set()):
                    gaps.append(f"{role}: changes {doctype} but cannot read {prerequisite}")
    assert not gaps, "Built-in roles missing prerequisite reads (grant them in scripts/seed.py and a migration):\n" + (
        "\n".join(sorted(gaps))
    )


def test_every_assignable_role_has_the_baseline_reads():
    import json  # noqa: PLC0415

    roles = json.loads((APP_DIR.parent / "data/seeds/roles.json").read_text(encoding="utf-8"))
    matrix = seed_permission_matrix()
    gaps = [
        f"{r['name']} cannot read {doctype}"
        for r in roles
        if r["assignable"] and r["kind"] != "owner"
        for doctype in BASELINE_READ
        if "read" not in matrix.get(r["name"], {}).get(doctype, set())
    ]
    assert not gaps, f"Assignable roles missing a baseline read: {gaps}"


def test_document_actions_only_on_submittable_doctypes():
    wrong = [
        f"{role}: {sorted(actions & set(DOCUMENT_ACTIONS))} on {doctype}"
        for role, grants in seed_permission_matrix().items()
        for doctype, actions in grants.items()
        if actions & set(DOCUMENT_ACTIONS) and doctype in CATALOGUE and not CATALOGUE[doctype].submittable
    ]
    assert not wrong, f"submit/cancel/amend granted on a doctype with no document life: {wrong}"
