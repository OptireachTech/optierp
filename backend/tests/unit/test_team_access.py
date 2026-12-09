"""Team presets and the "what can they do" levels (docs/USER_AND_ACCESS_MANAGEMENT_PLAN.md §5)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.schemas.organisation import TeamMemberIn, TeamMemberUpdate
from app.services.organisation import (
    BUSINESS_PROFILES,
    CUSTOM,
    PRACTICE_PROFILES,
    module_level,
    preset_key,
)
from scripts.seed import seed_permission_matrix

ROLES = {r["name"]: r for r in json.loads(
    (Path(__file__).resolve().parents[2] / "data/seeds/roles.json").read_text(encoding="utf-8"))}


def test_every_preset_gives_only_roles_the_grid_can_give():
    for profile in BUSINESS_PROFILES:
        for role in profile.roles:
            assert ROLES[role]["assignable"] and ROLES[role]["kind"] in ("owner", "module", "extra"), (profile.key, role)
    for profile in PRACTICE_PROFILES:
        for role in profile.roles:
            assert ROLES[role]["assignable"], (profile.key, role)


def test_presets_are_distinct():
    seen: dict[frozenset[str], str] = {}
    for profile in BUSINESS_PROFILES:
        key = frozenset(profile.roles)
        assert key not in seen, f"{profile.key} gives the same roles as {seen[key]}"
        seen[key] = profile.key


@pytest.mark.parametrize(("roles", "expected"), [
    ({"Stock User"}, "store_keeper"),
    ({"Accounts User", "Sales User", "Purchase User", "Stock User"}, "data_entry"),
    ({"Manufacturing Manager", "Stock User"}, "production_supervisor"),
    ({"Viewer"}, "viewer"),
    ({"System Manager", "Stock User"}, "owner"),  # owner covers everything
    ({"Stock User", "Sales User"}, CUSTOM),
    ({"Sales Manager"}, CUSTOM),
    (set(), None),
])
def test_business_preset_is_an_exact_match(roles, expected):
    assert preset_key("business", roles) == expected


def test_practice_keeps_its_profiles():
    assert preset_key("ca", {"Practice Staff"}) == "staff"
    assert preset_key("ca", {"System Manager"}) == "partner"


def test_team_payload_takes_a_profile_or_roles_never_both():
    TeamMemberIn(first_name="A", email="a@example.com", profile="store_keeper")
    TeamMemberIn(first_name="A", email="a@example.com", roles=["Stock User"])
    TeamMemberUpdate(roles=["Sales User", "Stock User"])
    for bad in ({}, {"profile": "viewer", "roles": ["Viewer"]}, {"roles": []}):
        with pytest.raises(ValidationError):
            TeamMemberUpdate(**bad)


def _levels(role: str) -> dict[str, str]:
    perms = seed_permission_matrix()[role]
    return {m: module_level(m, perms) for m in ("selling", "buying", "stock", "manufacturing", "accounting")}


def test_levels_read_like_the_grid():
    # A store keeper raises Material Requests, which the catalogue files under Purchase.
    assert _levels("Stock User") == {
        "selling": "lookup", "buying": "enter", "stock": "enter", "manufacturing": "none", "accounting": "none",
    }
    assert _levels("Stock Manager")["stock"] == "manage"
    assert _levels("Manufacturing User")["manufacturing"] == "enter"
    assert _levels("Manufacturing Manager")["manufacturing"] == "manage"
    assert set(_levels("Viewer").values()) == {"view"}
