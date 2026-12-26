"""Workbench plan 1.1: the library past 120 entries, and the s.179(3) check that reads a hand-typed board item.

Law read on 25 December 2026: s.179(3) of the Companies Act, 2013 ("The Board of Directors of a company shall
exercise the following powers on behalf of the company by means of resolutions passed at meetings of the
Board"); Rule 8 of the Companies (Meetings of Board and its Powers) Rules, 2014, whose clauses (3) and (5) to
(9) were omitted by G.S.R. 206(E) of 18 March 2015; G.S.R. 466(E) of 5 June 2015 for section 8 companies;
s.177(4), s.178(2), (3), (6), s.135(3), (6); the LLP Act, 2008 s.7(4), 13(3), 23(2), 25(2), 34(2), 35(1) and
the First Schedule, paragraphs 7 and 8.
"""

import json
from collections import Counter
from pathlib import Path

import pytest

from app.services.secretarial import eligibility

SEED = Path(__file__).resolve().parents[2] / "data" / "seeds" / "secretarial_resolution_library.json"
ENTRIES = {e["code"]: e for e in json.loads(SEED.read_text(encoding="utf-8"))}


def _lib(code):
    return ENTRIES[code]["compliance_meta"]["library"]


def test_the_library_reaches_the_size_the_audit_asked_for():
    assert len(ENTRIES) >= 120
    where = Counter(m for e in ENTRIES.values() for m in e["compliance_meta"]["library"]["meeting_types"])
    assert where["committee"] >= 20, "committee resolutions"
    assert where["partners"] >= 12, "LLP partners' resolutions"
    assert sum(1 for e in ENTRIES.values() if _lib(e["code"]).get("circulation") and "board" in _lib(e["code"])["meeting_types"]) >= 30


def test_partners_resolutions_are_for_llps_and_committee_ones_for_companies():
    for e in ENTRIES.values():
        types = e["compliance_meta"]["library"]["meeting_types"]
        if "partners" in types:
            assert e["applies_to_kinds"] == ["llp"] and types == ["partners"], e["code"]
            assert "Limited Liability Partnership Act, 2008" in e["source_ref"], e["code"]
        else:
            assert "llp" not in e["applies_to_kinds"], e["code"]


def test_llp_decisions_follow_the_first_schedule():
    """First Schedule, paragraph 7: "No person may be introduced as a partner without the consent of all the existing
    partners"; paragraph 8: "no change may be made in the nature of business ... without the consent of all the
    partners"."""
    for code in ("lib-llp-admit-partner", "lib-llp-nature-of-business"):
        text = json.dumps(ENTRIES[code]["fragments"])
        assert "consent of all" in text, code
    assert "thirty days" in json.dumps(ENTRIES["lib-llp-admit-partner"]["fragments"]), "s.25(2)(a)"
    assert "sixty days" in json.dumps(ENTRIES["lib-llp-annual-return"]["fragments"]), "s.35(1)"
    assert "six months" in json.dumps(ENTRIES["lib-llp-soas"]["fragments"]), "s.34(2)"
    assert "only when the notice is filed" in json.dumps(ENTRIES["lib-llp-registered-office"]["fragments"]), "s.13(3)"


def test_committee_entries_cite_the_clause_of_their_terms_of_reference():
    """s.177(4)(i)-(viii) for the audit committee, s.178(2), (3) and (6), and s.135(3)(a)-(c) and (6)."""
    clauses = {code: ENTRIES[code]["compliance_meta"]["act_sections"] for code in ENTRIES if code.startswith(("lib-ac-", "lib-nrc-", "lib-csrc-", "lib-src-"))}
    cited = {s for v in clauses.values() for s in v}
    for c in ("177(4)(i)", "177(4)(ii)", "177(4)(iii)", "177(4)(iv)", "177(4)(v)", "177(4)(vi)", "177(4)(vii)",
              "177(4)(viii)", "178(2)", "178(3)", "178(6)", "135(3)(a)", "135(3)(b)", "135(3)(c)", "135(6)"):
        assert c in cited, c
    assert _lib("lib-ac-review-financials")["circulation"] is False, (
        "s.177(7): the auditors have a right to be heard when the committee considers their report"
    )


def test_the_matters_kept_to_a_meeting_are_not_offered_for_circulation():
    """An entry under s.179(3) or Rule 8 says so: circulation False, and MGT-14 for a company that is not private."""
    for code in ("lib-delegate-179-3", "lib-wtd-appointment", "lib-rights-offer", "lib-private-placement-offer",
                 "lib-call-on-shares", "lib-buyback-board"):
        lib = _lib(code)
        assert lib["circulation"] is False and lib.get("mgt14") == "public_only", code


# --- the s.179(3) check -------------------------------------------------------------------------


def test_the_check_cites_s179_3_and_rule_8_not_rule_5():
    """Rule 5 of the Meetings of Board Rules is about circulating a draft resolution; the list is s.179(3), with
    Rule 8 under its clause (k)."""
    refs = [ref for _, ref, _ in eligibility.RESTRICTED_MATTERS]
    assert not any("Rule 5" in r for r in refs)
    for clause in "abcdefghij":
        assert f"s.179(3)({clause})" in refs, clause
    assert {"s.179(3)(k); Rule 8(1)", "s.179(3)(k); Rule 8(2)", "s.179(3)(k); Rule 8(4)"} <= set(refs)


@pytest.mark.parametrize(
    ("title", "text", "reference"),
    [
        ("Term loan from State Bank", "RESOLVED THAT the Company avail a term loan of Rs 5 crore.", "s.179(3)(d)"),
        ("Rights issue", "RESOLVED THAT 10,000 equity shares be offered on a rights basis.", "s.179(3)(c)"),
        ("Secretarial auditor", "RESOLVED THAT R. Iyer be appointed as secretarial auditor for 2026-27.", "s.179(3)(k); Rule 8(4)"),
        ("CFO", "RESOLVED THAT Asha Rao be appointed as Chief Financial Officer.", "s.179(3)(k); Rule 8(2)"),
        ("Accounts", "RESOLVED THAT the audited financial statements be approved.", "s.179(3)(g)"),
    ],
)
def test_the_check_reads_the_matter_from_the_words(title, text, reference):
    assert reference in [h["reference"] for h in eligibility.matters(title, text)]


def test_a_cost_auditor_is_not_a_rule_8_matter():
    """Rule 8(4) names the internal auditors and the secretarial auditor only."""
    assert eligibility.matters("Cost auditor", "RESOLVED THAT X be appointed as cost auditor for 2026-27.") == []


def test_a_section_8_company_may_borrow_invest_or_lend_by_circulation():
    """G.S.R. 466(E): for a section 8 company, the matters in s.179(3)(d), (e) and (f) may be decided by circulation."""
    text = "RESOLVED THAT the Company avail a term loan of Rs 50 lakh."
    assert eligibility.check("Loan", text)["eligible"] is False
    allowed = eligibility.check("Loan", text, entity_class="section8")
    assert allowed["eligible"] is True and allowed["noted_matters"] and "466(E)" in allowed["message"]
    assert eligibility.check("Accounts", "RESOLVED THAT the financial statements be approved.", entity_class="section8")["eligible"] is False
