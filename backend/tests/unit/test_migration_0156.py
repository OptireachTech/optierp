"""Migration 0156 gives existing databases what scripts/seed.py now gives a new one
(docs/RBAC_SIMULATION_2026-12-29.md, F2 to F6). Its GRANTS are the difference between the old and
the new seed matrix; these tests keep the two in step and pin the decisions of 2026-12-29."""

from __future__ import annotations

import importlib.util
from pathlib import Path

from scripts.seed import (
    PERSONAL_DATA_ROLES,
    RESTRICTED_DATA_ROLES,
    _base_matrix,
    _field_gate_grants,
    seed_permission_matrix,
)

BACKEND = Path(__file__).resolve().parents[2]
GATES = {"read_pii", "read_restricted"}


def _migration():
    path = BACKEND / "migrations/versions/0156_personal_data_access.py"
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_every_grant_is_in_the_seed():
    matrix = seed_permission_matrix()
    missing = [
        (role, doctype, sorted(actions - matrix.get(role, {}).get(doctype, set())))
        for role, doctype, actions in _migration().grant_rows()
        if not actions <= matrix.get(role, {}).get(doctype, set())
    ]
    assert not missing


def test_every_personal_data_grant_in_the_seed_comes_from_0156():
    # No role held read_pii / read_restricted before 0156, so the migration must carry all of them.
    granted = {(role, doctype, a) for role, doctype, actions in _migration().grant_rows() for a in actions & GATES}
    seeded = {
        (role, doctype, a)
        for role, rows in seed_permission_matrix().items()
        for doctype, actions in rows.items()
        for a in actions & GATES
    }
    assert seeded == granted, {"only in seed": seeded - granted, "only in 0156": granted - seeded}


def test_the_personal_data_roles_get_exactly_the_field_gates():
    expected = {(role, doctype, frozenset(gates)) for role, doctype, gates in _field_gate_grants(_base_matrix())}
    migrated = {
        (role, doctype, frozenset(actions & GATES))
        for role, doctype, actions in _migration().grant_rows()
        if role in PERSONAL_DATA_ROLES and actions & GATES
    }
    assert migrated == expected


def test_who_sees_personal_details():
    """The decisions of 2026-12-29: managers of sales and accounts, the company secretary and the
    CS a business appoints, the practice manager, and the CA roles that mirror the managers
    (Practice Viewer excepted)."""
    matrix = seed_permission_matrix()

    def sees(role: str, gate: str = "read_pii") -> bool:
        return any(gate in actions for actions in matrix.get(role, {}).values())

    for role in (*PERSONAL_DATA_ROLES, "Practice Accountant", "Practice Preparer", "Delegated CA Bookkeeping",
                 "Delegated CA Preparer"):
        assert sees(role), role
    for role in ("Sales User", "Accounts User", "Purchase Manager", "Purchase User", "Stock Manager", "Stock User",
                 "Practice Viewer", "Practice Staff", "Practice Article", "CS Associate", "CS Trainee",
                 "Compliance Reviewer", "Delegated CS Observer", "Viewer"):
        assert not sees(role), role
    for role in RESTRICTED_DATA_ROLES:
        assert sees(role, "read_restricted"), role
    restricted = {role for role in matrix if sees(role, "read_restricted")}
    assert restricted == set(RESTRICTED_DATA_ROLES)
    assert "read_pii" in matrix["Sales Manager"]["Customer"]
    assert "read_restricted" in matrix["Company Secretary"]["Secretarial Person"]


def test_amend_is_gone_from_the_seed():
    holders = [(role, doctype) for role, rows in seed_permission_matrix().items()
               for doctype, actions in rows.items() if "amend" in actions]
    assert not holders


def test_amend_rows_name_rows_the_seed_still_has():
    # Downgrade sets can_amend back on these; each must still be a row the role holds.
    matrix = seed_permission_matrix()
    for role, doctypes in _migration().AMEND_ROWS.items():
        for doctype in doctypes:
            assert doctype in matrix.get(role, {}), (role, doctype)


def test_delete_goes_only_with_cancel():
    """F4: a role given delete by 0156 already cancels that doctype (a manager), and Data
    Migration's delete stays with System Manager."""
    matrix = seed_permission_matrix()
    for role, doctype, actions in _migration().grant_rows():
        if "delete" in actions:
            assert "cancel" in matrix[role][doctype], (role, doctype)
    assert not [role for role, rows in matrix.items() if "delete" in rows.get("Data Migration", set())]


def test_new_rows_are_reads():
    # Only the F3 reads add a row; everything else turns a flag on in a row the role has.
    reads = {(role, doctype) for role, doctype, actions in _migration().grant_rows() if "read" in actions}
    assert reads == {
        ("Accounts Manager", "Monthly Distribution"), ("Accounts User", "Monthly Distribution"),
        ("Sales Manager", "Tax Template"), ("Sales User", "Tax Template"),
        ("Purchase Manager", "Tax Template"), ("Purchase User", "Tax Template"),
    }
    assert all(actions == {"read"} for _r, _d, actions in _migration().grant_rows() if "read" in actions)
