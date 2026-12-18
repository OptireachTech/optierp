"""Built-in role descriptions are what the New User form and Team show under each role
(docs/USER_AND_ACCESS_MANAGEMENT_PLAN.md §21): migration 0134 and data/seeds/roles.json must
say the same, and every role someone can be given must have one."""

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _migration():
    path = ROOT / "migrations" / "versions" / "0134_role_descriptions.py"
    spec = importlib.util.spec_from_file_location("m0134", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _seed() -> dict[str, dict]:
    return {r["name"]: r for r in json.loads((ROOT / "data" / "seeds" / "roles.json").read_text(encoding="utf-8"))}


def test_the_migration_and_the_seed_agree():
    seed = _seed()
    m = _migration()
    assert set(m.DESCRIPTIONS) == set(m.PREVIOUS)
    for name, description in m.DESCRIPTIONS.items():
        assert seed[name]["description"] == description, name


def test_every_role_a_person_can_be_given_says_what_it_is_for():
    m = _migration()
    for name, row in _seed().items():
        if row["assignable"] and row["kind"] in ("owner", "module", "extra"):
            assert name in m.DESCRIPTIONS, f"{name} has no reviewed description"
            assert len(row["description"]) > 30, name


def test_cs_trainee_is_not_described_as_drafting():
    # It only reads (seed.py grants it read and report); the old text said "draft entries".
    assert "draft" not in _seed()["CS Trainee"]["description"].lower()
