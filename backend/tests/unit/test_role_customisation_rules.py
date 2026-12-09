"""The rules every customised role must keep (docs/USER_AND_ACCESS_MANAGEMENT_PLAN.md §6.2, §6.4)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.core.exceptions import ValidationError
from app.services.role_customisation import check, editable_actions, summary
from scripts.seed import seed_permission_matrix

MATRIX = seed_permission_matrix()
CUSTOMISABLE = sorted(
    r["name"] for r in json.loads((Path(__file__).resolve().parents[2] / "data/seeds/roles.json").read_text("utf-8"))
    if r["kind"] in ("module", "extra") and r["assignable"]
)


def _default(role: str) -> dict[str, set[str]]:
    return {d: set(a) for d, a in MATRIX[role].items()}


@pytest.mark.parametrize("role", CUSTOMISABLE)
def test_every_default_passes_the_rules_unchanged(role):
    # Otherwise an owner could not save a role without first fixing what we shipped.
    assert check(_default(role), _default(role)) == {d: a | {"read"} for d, a in _default(role).items()}


def test_taking_away_cancel_is_allowed():
    grants = _default("Accounts Manager")
    grants["Sales Invoice"] -= {"cancel", "amend"}
    assert "cancel" not in check(grants, _default("Accounts Manager"))["Sales Invoice"]


def test_a_form_keeps_what_it_picks_from():
    grants = _default("Sales User")
    del grants["Customer"]
    with pytest.raises(ValidationError, match="needs read on Customer"):
        check(grants, _default("Sales User"))


def test_every_role_reads_the_company():
    grants = _default("Viewer")
    del grants["Company"]
    with pytest.raises(ValidationError, match="Every role reads Company"):
        check(grants, _default("Viewer"))


def test_administration_is_never_added():
    grants = _default("Sales User") | {"User": {"read"}}
    with pytest.raises(ValidationError, match="owners only"):
        check(grants, _default("Sales User"))


def test_actions_a_doctype_does_not_have_are_refused():
    grants = _default("Stock User") | {"Warehouse": {"read", "submit"}}  # a master has no submit
    with pytest.raises(ValidationError, match="Warehouse has no submit"):
        check(grants, _default("Stock User"))
    assert "read_pii" in editable_actions("Customer") and "read_pii" not in editable_actions("Warehouse")


def test_any_action_brings_read():
    grants = _default("Sales User") | {"Campaign": {"report"}}
    assert check(grants, _default("Sales User"))["Campaign"] == {"read", "report"}


def test_summary_reads_in_plain_words():
    lines = summary(check(_default("Sales User"), _default("Sales User")))
    assert any(line.startswith("Creates and submits") and "Quotation" in line for line in lines)
    assert "Cannot cancel, amend or delete anything." in lines
    assert lines[-1] == "Personal details stay masked."


def test_practice_clients_come_from_assignments_not_roles():
    grants = _default("Sales User") | {"Practice Client": {"read"}}
    with pytest.raises(ValidationError, match="client assignments"):
        check(grants, _default("Sales User"))
