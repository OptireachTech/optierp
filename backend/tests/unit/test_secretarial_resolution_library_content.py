"""The shipped resolution library: what every entry must carry before a CS is asked to review it."""

import json
from pathlib import Path

import pytest

from app.services.secretarial import blocks as block_lib
from app.services.secretarial.resolution_library import LIBRARY_EVENT, LIBRARY_PREFIX

SEED = Path(__file__).resolve().parents[2] / "data" / "seeds" / "secretarial_resolution_library.json"
ENTRIES = json.loads(SEED.read_text(encoding="utf-8"))
CONTEXT = {"company_name", "registered_office", "cin", "today"}


def test_the_library_has_enough_entries_and_none_claims_a_review():
    assert len(ENTRIES) >= 50
    assert len({e["code"] for e in ENTRIES}) == len(ENTRIES)
    for e in ENTRIES:
        assert e["code"].startswith(LIBRARY_PREFIX) and e["event_type"] == LIBRARY_EVENT
        assert not {"review_status", "reviewer_name", "reviewed_on", "published_at"} & set(e), e["code"]
        assert e["law_as_at"] and e["source_ref"], e["code"]


@pytest.mark.parametrize("entry", ENTRIES, ids=[e["code"] for e in ENTRIES])
def test_each_entry_is_well_formed(entry):
    lib = entry["compliance_meta"]["library"]
    declared = {v["name"] for v in entry["variables"]}
    used = block_lib.placeholders([{"type": "paragraph", "text": lib["agenda_title"]}])
    for name, tree in entry["fragments"].items():
        assert name in block_lib.FRAGMENT_NAMES
        block_lib.validate_tree(tree, where=f"{entry['code']}.{name}")
        used |= block_lib.placeholders(tree)
    assert used - declared - CONTEXT == set(), "every blank is declared or comes from the company record"
    assert declared - used == set(), "no variable is asked for and never used"
    assert "resolution" in entry["fragments"]
    assert lib["resolution_kind"] in ("board", "ordinary", "special")
    assert lib.get("mgt14") in (None, "always", "public_only")
    if set(lib["meeting_types"]) & {"agm", "egm"}:
        assert lib["resolution_kind"] != "board" and lib.get("business") in ("ordinary", "special")
        if lib["business"] == "special":
            assert "explanatory_statement" in entry["fragments"], "special business needs a s.102 statement"
    else:
        assert lib["resolution_kind"] == "board" and lib.get("business") is None


def test_public_company_only_entries_are_not_offered_to_private_companies():
    """s.180 does not apply to private companies (G.S.R. 464(E)); s.197 commission is a public company's."""
    restricted = [e for e in ENTRIES
                  if e["compliance_meta"]["library"]["resolution_kind"] != "board"
                  and (any(s.startswith("180") for s in e["compliance_meta"]["act_sections"]) or e["code"] == "lib-gm-ned-commission")]
    assert len(restricted) == 3
    for e in restricted:
        classes = e["compliance_meta"]["library"].get("classes")
        assert classes and "private" not in classes and "opc" not in classes, e["code"]


def test_ordinary_business_is_only_the_four_s102_matters():
    ordinary = sorted(e["code"] for e in ENTRIES if e["compliance_meta"]["library"].get("business") == "ordinary")
    assert ordinary == ["lib-gm-adopt-accounts", "lib-gm-auditor-five-years", "lib-gm-final-dividend", "lib-gm-retire-rotation"]
