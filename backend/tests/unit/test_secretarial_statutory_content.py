"""The shipped statutory catalogue: what it says, and when that was last checked against the law.

The calendar engine is tested elsewhere against made-up rules, on purpose. These tests are about the
content a client actually sees, and each one names the notification it was checked against. When the
law changes, the fix is a new *version* of the rule (the old one stays, for documents and calendars
made under it) and a new date in ``law_as_at``.
"""

import json
from collections import Counter
from datetime import date
from pathlib import Path

import pytest

SEEDS = Path(__file__).resolve().parents[2] / "data" / "seeds"
RULES = {r["code"]: r for r in json.loads((SEEDS / "secretarial_compliance_rules.json").read_text(encoding="utf-8"))}
PACKS = {p["code"]: p for p in json.loads((SEEDS / "secretarial_content_packs.json").read_text(encoding="utf-8"))}


def _text(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)


@pytest.mark.parametrize("code", sorted(RULES))
def test_every_rule_says_when_its_law_was_last_checked(code):
    rule = RULES[code]
    assert rule.get("source_ref"), f"{code} has no source reference"
    checked = date.fromisoformat(rule["law_as_at"])
    assert date(2026, 1, 1) <= checked <= date.today()


@pytest.mark.parametrize("code", sorted(PACKS))
def test_every_template_says_when_its_law_was_last_checked(code):
    checked = date.fromisoformat(PACKS[code]["law_as_at"])
    assert date(2026, 1, 1) <= checked <= date.today()


def test_codes_are_unique_in_each_catalogue():
    for path in ("secretarial_compliance_rules.json", "secretarial_content_packs.json"):
        codes = Counter(r["code"] for r in json.loads((SEEDS / path).read_text(encoding="utf-8")))
        assert [c for c, n in codes.items() if n > 1] == [], path


@pytest.mark.parametrize("code", ["DIR-3-KYC", "LLP-KYC"])
def test_dir3_kyc_is_triennial_and_due_30_june(code):
    """Rule 12A as amended by G.S.R. 943(E) of 31 December 2025, from 31 March 2026: DIR-3 KYC Web,
    once every three consecutive financial years, on or before 30 June."""
    rule = RULES[code]
    assert rule["version"] >= 2, "an amendment is a new version, so earlier calendars keep their basis"
    assert rule["due_formula"] == {"anchor": "fy_end", "month": 6, "day": 30}
    assert rule["form_code"] == "DIR-3 KYC Web"
    assert "943(E)" in rule["source_ref"]
    assert "30 September" not in _text(rule)
    assert rule["law_as_at"] >= "2026-12-25"


def test_mr3_is_not_limited_to_listed_companies():
    """Rule 9(1) of the Managerial Personnel Rules: listed companies, public companies with paid-up
    capital of Rs 50 cr or turnover of Rs 250 cr, and any company with Rs 100 cr of bank borrowings."""
    rule = RULES["MR-3"]
    assert rule["version"] >= 2
    assert "listed" not in rule["applicability"]
    assert "9(1)" in rule["source_ref"]


def test_a_small_company_is_offered_the_two_meeting_rule():
    """s.173(5): the half-yearly relief reaches small companies, not only OPCs. Which one applies to a
    private company is decided from its figures (see the size-rule tests)."""
    two, four = RULES["BOARD-MEETINGS-2"], RULES["BOARD-MEETINGS-4"]
    assert two["version"] >= 2 and four["version"] >= 2
    assert "private" in two["applicability"]["classes"]
    assert "173(5)" in two["source_ref"]


def test_share_transfer_notes_give_the_current_stamp_duty():
    """Indian Stamp Act, 1899 as amended by the Finance Act, 2019, from 1 July 2020: 0.015 per cent of
    the consideration on a transfer of shares. The pre-2020 rate of 0.25 per cent must not be printed."""
    pack = PACKS["share-transfer-sh4"]
    assert pack["version"] >= 2
    text = _text(pack["fragments"])
    assert "0.25%" not in text and "0.25 per cent" not in text
    assert "0.015 per cent" in text and "1 July 2020" in text


def test_the_boards_report_states_every_s134_5_clause():
    """s.134(5)(a)-(f): the directors' responsibility statement, which version 1 paraphrased and cut short."""
    pack = PACKS["directors-report"]
    assert pack["version"] >= 2
    text = " ".join(b.get("text", "") for b in pack["fragments"]["letter"])
    for phrase in ("material departures", "true and fair view", "safeguarding the assets of the company",
                   "preventing and detecting fraud and other irregularities", "going concern basis",
                   "internal financial controls", "compliance with the provisions of all applicable laws"):
        assert phrase in text, phrase
    assert all(f"({c}) " in text for c in "abcdef")


def test_meeting_templates_put_the_agenda_before_the_signature():
    """Version 1 of the board and AGM notices printed the business after 'By order of the Board'."""
    for code in ("board-meeting", "agm", "egm"):
        notice = PACKS[code]["fragments"]["notice"]
        slot = next(n for n, b in enumerate(notice) if b.get("slot") == "agenda")
        sign = next(n for n, b in enumerate(notice) if b.get("text") == "By order of the Board")
        assert slot < sign, code
    assert "Ordinary Business" not in json.dumps(PACKS["agm"]["fragments"]["notice"]), "the business comes from the agenda"
