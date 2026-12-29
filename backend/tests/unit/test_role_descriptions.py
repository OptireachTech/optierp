"""Built-in role descriptions are what the New User form and Team show under each role
(docs/USER_AND_ACCESS_MANAGEMENT_PLAN.md §21): migrations 0134 and 0156 and data/seeds/roles.json
must say the same, and every role someone can be given must have one."""

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _migration(filename: str = "0134_role_descriptions.py"):
    path = ROOT / "migrations" / "versions" / filename
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _migrated_descriptions() -> dict[str, str]:
    """0134's text, with what 0156 rewrote (amend gone, personal details said)."""
    later = _migration("0156_personal_data_access.py").DESCRIPTIONS
    return {**_migration().DESCRIPTIONS, **{name: after for name, (after, _before) in later.items()}}


def _seed() -> dict[str, dict]:
    return {r["name"]: r for r in json.loads((ROOT / "data" / "seeds" / "roles.json").read_text(encoding="utf-8"))}


def test_the_migration_and_the_seed_agree():
    seed = _seed()
    m = _migration()
    assert set(m.DESCRIPTIONS) == set(m.PREVIOUS)
    for name, description in _migrated_descriptions().items():
        assert seed[name]["description"] == description, name


def test_0156_rewrites_from_what_was_there():
    # Its "before" text is what 0134 (or the migration that added the role) left, so a downgrade
    # puts back exactly that.
    seed_0134 = _migration().DESCRIPTIONS
    for name, (_after, before) in _migration("0156_personal_data_access.py").DESCRIPTIONS.items():
        if name in seed_0134:
            assert before == seed_0134[name], name


def test_no_description_offers_amend():
    assert not [name for name, row in _seed().items() if "amend" in row["description"].lower()]


def test_every_role_a_person_can_be_given_says_what_it_is_for():
    m = _migration()
    for name, row in _seed().items():
        if row["assignable"] and row["kind"] in ("owner", "module", "extra"):
            assert name in m.DESCRIPTIONS, f"{name} has no reviewed description"
            assert len(row["description"]) > 30, name


def test_cs_trainee_is_not_described_as_drafting():
    # It only reads (seed.py grants it read and report); the old text said "draft entries".
    assert "draft" not in _seed()["CS Trainee"]["description"].lower()
