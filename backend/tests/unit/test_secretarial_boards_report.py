"""The Board's Report builder (workbench plan 1.5): its catalogue against the law, and the tests that decide
which items a company's report carries.

Law read on 25 December 2026: s.134(3), (3A), (4) and (5), s.177(8)-(10) and s.178(1) of the Companies Act,
2013; Rules 8 and 8A of the Companies (Accounts) Rules, 2014 as amended by G.S.R. 357(E) of 30 May 2025 (in
force 14 July 2025); Rules 6 and 7 of the Companies (Meetings of Board and its Powers) Rules, 2014; Rule 4 of
the Companies (Appointment and Qualification of Directors) Rules, 2014.
"""

import json
import re
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.services.secretarial import blocks as block_lib
from app.services.secretarial import boards_report as br
from app.services.secretarial.applicability import Verdict

SEEDS = Path(__file__).resolve().parents[2] / "data" / "seeds"
PACK = next(p for p in json.loads((SEEDS / "secretarial_content_packs.json").read_text(encoding="utf-8"))
            if p["code"] == "directors-report")
CRORE = 10_000_000


def _bases(regime: str) -> str:
    return " | ".join(i.basis_for(regime) for i in br.ITEMS if i.in_regime(regime))


def test_every_item_cites_the_provision_it_answers():
    for item in br.ITEMS:
        assert re.search(r"s\.\d+|Rules? \d+", item.basis), item.key
        assert item.heading and item.key == item.key.lower()
    assert len(set(br.ITEM_KEYS)) == len(br.ITEM_KEYS)


def test_the_full_report_answers_each_clause_of_s134_3():
    """s.134(3)(a)-(p). Clause (c), the directors' responsibility statement, is in the template's frame in the
    words of s.134(5); clause (q), "such other matters as may be prescribed", is Rule 8."""
    bases = _bases(br.FULL)
    for clause in ("a", "b", "ca", "d", "e", "f)(i", "f)(ii", "g", "h", "i", "j", "k", "l", "m", "n", "o", "p"):
        assert f"s.134(3)({clause})" in bases, clause
    frame = " ".join(b.get("text", "") for b in PACK["fragments"]["letter"])
    assert "section 134(3)(c) read with section 134(5)" in frame


def test_the_full_report_answers_each_matter_of_rule_8():
    """Rule 8(1) subsidiaries, (2) AOC-2, (3) energy, technology and foreign exchange, (4) evaluation, and
    8(5)(i)-(xiii), (iiia) inserted in 2019 and (xiii) by G.S.R. 357(E)."""
    bases = _bases(br.FULL)
    for part in ("Rule 8(1)", "Rule 8(2)", "Rule 8(3)", "Rule 8(4)"):
        assert part in bases, part
    for clause in ("i", "ii", "iii", "iiia", "iv", "v", "vii", "viii", "ix", "x", "xi", "xii", "xiii"):
        assert f"Rule 8(5)({clause})" in bases or f"8(5)({clause})" in bases or (
            clause == "iv" and "8(5)(iv)" in bases
        ), clause
    assert "(v) and (vi)" in br._BY_KEY["deposits"].basis


def test_the_abridged_report_answers_rule_8a_and_no_more_than_the_law_adds():
    """Rule 8A(1)(a)-(j) and 8A(2). Clause (c) is the frame's responsibility statement. The secretarial audit
    report (s.204(1)) and the CSR disclosure (s.135(2)) are annexed to "the Board's report" whatever its form."""
    abridged = [i for i in br.ITEMS if i.in_regime(br.ABRIDGED)]
    bases = " | ".join(i.abridged_basis for i in abridged)
    for clause in "abdefghij":
        assert f"Rule 8A(1)({clause})" in bases, clause
    assert "Rule 8A(2)" in bases
    assert {i.key for i in abridged} == {
        "financial_summary", "state_of_affairs", "material_changes", "related_party", "directors_kmp",
        "board_meetings", "auditors", "secretarial_audit", "fraud", "annual_return", "csr", "orders",
    }
    assert "directors only" in br._BY_KEY["directors_kmp"].abridged_basis, "Rule 8A(1)(i) names directors, not KMP"


def test_the_shipped_template_has_a_section_for_every_item():
    assert PACK["version"] >= br.SECTIONED_VERSION
    assert date.fromisoformat(PACK["law_as_at"]) >= date(2026, 12, 25)
    assert br.required_fragments() <= set(PACK["fragments"])
    for name, tree in PACK["fragments"].items():
        block_lib.validate_tree(tree, where=name)
    slot = [b for b in PACK["fragments"]["letter"] if b.get("slot") == "agenda"]
    assert len(slot) == 1, "the sections go where the frame marks them, before the signature"


def test_every_blank_in_the_template_is_typed_by_the_cs_or_read_from_the_records():
    used = set().union(*(block_lib.placeholders(t) for t in PACK["fragments"].values()))
    master = {"company_name", "cin", "registered_office", "today"}
    assert used <= br.VALUE_NAMES | br.FROM_RECORDS | master, used - br.VALUE_NAMES - br.FROM_RECORDS - master


def test_the_share_capital_disclosures_cite_the_rules_that_ask_for_them():
    """Companies (Share Capital and Debentures) Rules, 2014: Rule 4(4) "The Board of Directors shall, inter alia,
    disclose in the Board's Report for the financial year in which the issue of equity shares with differential
    rights was completed"; Rule 8(13) the same for sweat equity shares; Rule 12(9) for an employees stock option
    scheme ("disclose in the Directors' Report for the year")."""
    basis = br._BY_KEY["share_capital"].basis
    assert "4(4)" in basis and "8(13)" in basis and "12(9)" in basis


def test_gsr_357e_posh_counts_and_maternity_statement():
    """G.S.R. 357(E): Rule 8(5)(x) adds "(a) number of complaints of sexual harassment received in the year;
    (b) number of complaints disposed off during the year; and (c) number of cases pending for more than ninety
    days", and Rule 8(5)(xiii) "a statement by the company with respect to the compliance of the provisions
    relating to the Maternity Benefit Act 1961"."""
    posh = json.dumps(PACK["fragments"]["s_posh"]).lower()
    for words in ("complaints of sexual harassment received in the year", "disposed of during the year",
                  "pending for more than ninety days", "internal complaints committee"):
        assert words in posh, words
    assert "Maternity Benefit Act, 1961" in json.dumps(PACK["fragments"]["s_maternity"])
    assert "AOC-2" in br._BY_KEY["related_party"].basis and "e-Form" in br._BY_KEY["related_party"].basis


# --- which report, and which items -------------------------------------------------------------


def _entity(cls="public", listed=False, wos=False, status="active"):
    return SimpleNamespace(entity_class=cls, is_listed=listed, status=status,
                           demat={"wholly_owned_subsidiary": True} if wos else {})


def _view(facts=None, prev=None, first_year=False, in_group=False):
    return SimpleNamespace(facts=facts or {}, prev_facts=prev or {}, first_year=first_year, in_group=in_group,
                           period_end=date(2026, 3, 31))


def test_an_opc_and_a_small_company_get_the_abridged_report():
    """s.134(3A), Rule 8A; Rule 8(6): "This rule shall not apply to One Person Company or Small Company"."""
    assert br._regime_for(_entity("opc"), _view())[0] == br.ABRIDGED
    small = _view({"paid_up_capital": 50 * 100_000}, {"turnover": 1 * CRORE})
    regime, why, choices = br._regime_for(_entity("private"), small)
    assert regime == br.ABRIDGED and "small company" in why and br.FULL in choices


def test_a_company_not_shown_to_be_small_gets_the_full_report():
    regime, why, choices = br._regime_for(_entity("private"), _view({"paid_up_capital": 50 * 100_000}))
    assert regime == br.FULL and "cannot tell" in why and br.ABRIDGED in choices, "the CS may still choose it"
    big = _view({"paid_up_capital": 20 * CRORE}, {"turnover": 300 * CRORE})
    assert br._regime_for(_entity("private"), big)[2] == [br.FULL], "not small: no abridged report"
    assert br._regime_for(_entity("private"), _view({"paid_up_capital": 1}, {"turnover": 1}, in_group=True))[2] == [br.FULL]
    assert br._regime_for(_entity("public"), _view())[2] == [br.FULL]


@pytest.mark.parametrize(
    ("entity", "prev", "verdict"),
    [
        (_entity(listed=True), {}, Verdict.APPLIES),
        (_entity("private"), {"paid_up_capital": 500 * CRORE}, Verdict.NOT_APPLICABLE),
        (_entity(), {"paid_up_capital": 10 * CRORE, "turnover": 0, "borrowings": 0}, Verdict.APPLIES),
        (_entity(), {"paid_up_capital": 1 * CRORE, "turnover": 100 * CRORE, "borrowings": 0}, Verdict.APPLIES),
        (_entity(), {"paid_up_capital": 1 * CRORE, "turnover": 1, "borrowings": 40 * CRORE, "deposits": 11 * CRORE}, Verdict.APPLIES),
        (_entity(), {"paid_up_capital": 1 * CRORE, "turnover": 1, "borrowings": 50 * CRORE}, Verdict.NOT_APPLICABLE),
        (_entity(), {"paid_up_capital": 1 * CRORE}, Verdict.UNKNOWN),
        (_entity(wos=True), {"paid_up_capital": 500 * CRORE}, Verdict.NOT_APPLICABLE),
        (_entity(status="dormant"), {"paid_up_capital": 500 * CRORE}, Verdict.NOT_APPLICABLE),
        (_entity("section8"), {"paid_up_capital": 500 * CRORE}, Verdict.UNKNOWN),
    ],
)
def test_the_committees_follow_rule_6_and_rule_4(entity, prev, verdict):
    """Rule 6 of the Meetings of Board Rules: "every listed public company and a company covered under rule 4
    of the Companies (Appointment and Qualification of Directors) Rules, 2014". Rule 4(1): paid-up capital of
    ten crore or more, turnover of one hundred crore or more, or loans, debentures and deposits "exceeding fifty
    crore rupees", on the latest audited figures; 4(2) leaves out an unlisted JV, WOS or dormant company."""
    assert br._rule6_cover(entity, _view(prev=prev))[0] == verdict


def test_a_first_year_has_no_audited_figures_for_rule_4():
    verdict, reasons = br._rule6_cover(_entity(), _view(first_year=True))
    assert verdict == Verdict.UNKNOWN and "latest audited" in reasons[0]


def test_the_evaluation_statement_follows_rule_8_4():
    """Rule 8(4): "Every listed company and every other public company having a paid up share capital of twenty
    five crore rupees or more calculated at the end of the preceding financial year"."""
    assert br._evaluation_cover(_entity(listed=True), _view())[0] == Verdict.APPLIES
    assert br._evaluation_cover(_entity(), _view(prev={"paid_up_capital": 25 * CRORE}))[0] == Verdict.APPLIES
    assert br._evaluation_cover(_entity(), _view(prev={"paid_up_capital": 25 * CRORE - 1}))[0] == Verdict.NOT_APPLICABLE
    assert br._evaluation_cover(_entity(), _view(facts={"paid_up_capital": 30 * CRORE}))[0] == Verdict.UNKNOWN, (
        "the year's own capital is not the preceding year's"
    )
    assert br._evaluation_cover(_entity("private"), _view(prev={"paid_up_capital": 100 * CRORE}))[0] == Verdict.NOT_APPLICABLE


def test_the_vigil_mechanism_follows_rule_7():
    """s.177(9); Rule 7(1): every listed company, "(a) the Companies which accept deposits from the public; (b)
    the Companies which have borrowed money from banks and public financial institutions in excess of fifty
    crore rupees". The disclosure in the Board's report is the proviso to s.177(10)."""
    assert br._vigil_cover(_entity(listed=True), _view())[0] == Verdict.APPLIES
    assert br._vigil_cover(_entity(), _view({"borrowings": 60 * CRORE}))[0] == Verdict.UNKNOWN, "only bank and PFI borrowings count"
    assert br._vigil_cover(_entity(), _view({"borrowings": 50 * CRORE, "deposits": 0}))[0] == Verdict.NOT_APPLICABLE
    assert br._vigil_cover(_entity(), _view({"borrowings": 1, "deposits": 5 * CRORE}))[0] == Verdict.UNKNOWN
    assert br._vigil_cover(_entity("private"), _view({"borrowings": 1, "deposits": 5 * CRORE}))[0] == Verdict.NOT_APPLICABLE, (
        "a private company takes deposits from members only (s.73(2)), not from the public"
    )
    assert br._vigil_cover(_entity(), _view())[0] == Verdict.UNKNOWN, "borrowings not entered"
