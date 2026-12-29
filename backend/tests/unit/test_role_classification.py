"""Every built-in role is classified, consistently in roles.json and migrations 0129 / 0130 / 0132.

docs/USER_AND_ACCESS_MANAGEMENT_PLAN.md §7.1. ``data/seeds/roles.json`` classifies roles
for new databases and ``scripts/seed.py`` keeps existing rows in step with it; migration
0129 classified existing databases from a literal copy. The two must not drift, and every
role a service projects must be non-assignable.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

from app.core.permission_catalogue import MODULES
from app.models.core import ROLE_KINDS, ROLE_LEVELS
from app.services.practice.assignments import STAFF_BOOKS_ROLE
from app.services.secretarial.engagement import ALL_DELEGATED_ROLES

BACKEND = Path(__file__).resolve().parents[2]
ROLES = {r["name"]: r for r in json.loads((BACKEND / "data/seeds/roles.json").read_text(encoding="utf-8"))}


def _load_migration(filename: str):
    path = BACKEND / "migrations/versions" / filename
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _migration():
    return _load_migration("0129_role_classification.py")


def _migration_0130():
    return _load_migration("0130_builtin_role_set.py")


def _migration_0132():
    return _load_migration("0132_practice_roles_levels.py")


def _migration_0156():
    return _load_migration("0156_personal_data_access.py")


def _migrated_classification() -> dict[str, tuple]:
    """Every role a migration classified: 0129's existing roles, then the roles 0130 and 0132 added."""
    out = dict(_migration().CLASSIFICATION)
    out.update({name: spec[1:] for name, spec in _migration_0130().ROLES.items()})
    out.update({name: spec[1:] for name, spec in _migration_0132().ROLES.items()})
    return out


def test_every_role_is_classified_with_valid_values():
    for name, row in ROLES.items():
        assert row["kind"] in ROLE_KINDS, name
        assert row["level"] in (None, *ROLE_LEVELS), name
        assert row["module"] is None or row["module"] in MODULES, name
        assert isinstance(row["assignable"], bool), name
        if row["kind"] == "module":
            assert row["module"] and row["level"], f"{name}: a module role needs a module and a level"
        if row["kind"] in ("delegated", "projected", "inactive"):
            assert not row["assignable"], f"{name}: {row['kind']} roles are never assigned by hand"


def test_one_manager_and_one_user_role_per_module_cell():
    cells: dict[tuple[str, str], str] = {}
    for name, row in ROLES.items():
        if row["kind"] == "module":
            key = (row["module"], row["level"])
            assert key not in cells, f"{name} and {cells[key]} both claim {key}"
            cells[key] = name


def test_projected_and_delegated_roles_are_not_assignable():
    for name in (*ALL_DELEGATED_ROLES, STAFF_BOOKS_ROLE):
        assert name in ROLES, name
        assert not ROLES[name]["assignable"], name


def test_migration_0129_grants_the_same_prerequisite_reads_as_the_seed():
    from scripts.seed import _PREREQUISITE_READS  # noqa: PLC0415

    seeded = {(role, doctype) for role, doctype, _actions in _PREREQUISITE_READS}
    migrated = {(role, d) for role, doctypes in _migration().PREREQUISITE_READS.items() for d in doctypes}
    # 0156 added the tax-template and monthly-distribution reads (F3).
    migrated |= {(role, d) for role, d, actions in _migration_0156().grant_rows() if "read" in actions}
    assert seeded == migrated, {"only in seed": seeded - migrated, "only in 0129/0156": migrated - seeded}


def test_migrations_match_roles_json():
    classification = _migrated_classification()
    for name, (kind, module, level, assignable) in classification.items():
        row = ROLES[name]
        assert (row["kind"], row["module"], row["level"], row["assignable"]) == (kind, module, level, assignable), name
    for name, row in ROLES.items():
        if name.startswith("Delegated "):
            assert row["kind"] == "delegated" and not row["assignable"], name
        else:
            assert name in classification, f"{name} is in roles.json but no migration classifies it"


def test_migration_0130_grants_match_the_seed():
    from scripts.seed import seed_permission_matrix  # noqa: PLC0415

    matrix = seed_permission_matrix()
    migrated: dict[str, dict[str, set[str]]] = {}
    for role, doctype, actions in _migration_0130().grant_rows():
        migrated.setdefault(role, {})[doctype] = set(actions)
    assert migrated["Manufacturing User"] == matrix["Manufacturing User"]
    # Viewer's seed rows come from the catalogue, so a business doctype added later reaches new
    # databases at once; 0130 must at least hold what it gives, and nothing more.
    for doctype, actions in migrated["Viewer"].items():
        assert actions == matrix["Viewer"].get(doctype), doctype


def test_migration_0132_grants_and_mirrors_match_the_seed():
    from scripts.seed import _ROLE_MIRRORS, seed_permission_matrix  # noqa: PLC0415

    m = _migration_0132()
    matrix = seed_permission_matrix()
    migrated: dict[str, dict[str, set[str]]] = {}
    for role, doctype, actions in m.grant_rows():
        migrated.setdefault(role, {})[doctype] = set(actions)
    for role, doctype, actions in _migration_0156().grant_rows():  # Practice Manager's personal data
        if role in migrated:
            migrated[role][doctype] |= actions
    for role, rows in migrated.items():
        assert rows == matrix[role], role
    seeded = {target: (sources, drop, skip) for target, sources, drop, skip in _ROLE_MIRRORS}
    for target, (drop, skip) in m.MIRRORS.items():
        sources, seed_drop, seed_skip = seeded[target]
        if target == "Practice Viewer":
            # The seed also drops read_pii for it now (0156); no source held read_pii when 0132 ran.
            seed_drop = seed_drop - {"can_read_pii"}
        assert (set(sources), set(seed_drop), set(seed_skip)) == (set(m.SOURCES), set(drop), set(skip)), target


# --- the Manager / User pair rule (plan §5.1) -------------------------------------------------

_UNDO_ACTIONS = {"cancel", "delete"}


def _module_pairs() -> list[tuple[str, str, str]]:
    cells = {(r["module"], r["level"]): n for n, r in ROLES.items() if r["kind"] == "module"}
    return [(m, cells[(m, "manager")], cells[(m, "user")]) for m, lvl in cells if lvl == "manager"
            if (m, "user") in cells]


def test_every_module_with_a_manager_has_a_user_role():
    managers = {r["module"] for r in ROLES.values() if r["kind"] == "module" and r["level"] == "manager"}
    users = {r["module"] for r in ROLES.values() if r["kind"] == "module" and r["level"] == "user"}
    assert managers == users, {"manager only": managers - users, "user only": users - managers}


def test_a_user_role_never_exceeds_its_manager():
    """Moving someone from User to Manager in the grid only ever adds rights."""
    from scripts.seed import seed_permission_matrix  # noqa: PLC0415

    matrix = seed_permission_matrix()
    for module, manager, user in _module_pairs():
        for doctype, actions in matrix.get(user, {}).items():
            extra = actions - matrix.get(manager, {}).get(doctype, set())
            assert not extra, f"{module}: {user} has {sorted(extra)} on {doctype} that {manager} lacks"


def test_a_user_role_cannot_undo_a_submitted_document():
    """Cancel and delete of a submittable document stay with the Manager."""
    from app.core.permission_catalogue import CATALOGUE  # noqa: PLC0415
    from scripts.seed import seed_permission_matrix  # noqa: PLC0415

    matrix = seed_permission_matrix()
    for module, _manager, user in _module_pairs():
        for doctype, actions in matrix.get(user, {}).items():
            entry = CATALOGUE.get(doctype)
            if entry and entry.submittable:
                assert not actions & _UNDO_ACTIONS, f"{module}: {user} can {sorted(actions & _UNDO_ACTIONS)} {doctype}"
