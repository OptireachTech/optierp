"""Which matters the Board may decide only at a meeting, and so not by circulation.

Section 179(3) of the Companies Act, 2013 lists the powers the Board exercises "by means of resolutions
passed at meetings of the Board", and its clause (k) adds the matters prescribed in Rule 8 of the Companies
(Meetings of Board and its Powers) Rules, 2014: political contributions (8(1)), appointing or removing key
managerial personnel (8(2)) and appointing the internal and secretarial auditors (8(4)). Rule 8's other
clauses were omitted by G.S.R. 206(E) of 18 March 2015. (Rule 5 of those Rules is the one on circulating a
draft resolution; the list is not in it, though earlier versions of this module said so.) For a section 8
company, clauses (d), (e) and (f) may be decided by circulation (G.S.R. 466(E), 5 June 2015). Law read on
25 December 2026.

Trying to pass one of them by circulation produces a resolution that is void, and nobody notices until it
matters. So this is a **blocking** check placed before the irreversible step, not a warning after it (the
plan's guardrail-before-action, §10.2). The same list marks a board resolution that a company other than a
private one files in MGT-14 (s.117(3)(g)), which is why the meeting's compliance panel and the signed
minutes read it too (``board_powers``).

Detection is keyword-based over the resolution text and title. That is deliberately conservative: it errs
towards flagging, because a false flag costs a click and a false pass costs a void resolution. The result
is stored on the circular either way, so the decision is auditable rather than merely obstructive.
"""

from __future__ import annotations

import re
from typing import Any

# (matter, statutory reference, phrases that indicate it)
RESTRICTED_MATTERS: list[tuple[str, str, tuple[str, ...]]] = [
    (
        "Making calls on shareholders in respect of money unpaid on their shares",
        "s.179(3)(a)",
        ("make calls on shareholder", "making calls on shareholder", "call on unpaid", "calls on shares",
         "call on partly paid"),
    ),
    (
        "Authorising the buy-back of securities",
        "s.179(3)(b)",
        ("buy-back", "buyback", "buy back", "repurchase of shares"),
    ),
    (
        "Issuing securities, including debentures, whether in or outside India",
        "s.179(3)(c)",
        ("issue of debenture", "issuing debenture", "issue securities", "issue of securities", "further issue of shares",
         "rights basis", "private placement", "preferential allotment", "allotment of shares", "prospectus", "red herring", "offer document", "letter of offer"),
    ),
    (
        "Borrowing monies",
        "s.179(3)(d)",
        ("borrow monies", "borrowing of monies", "avail credit facility", "sanction of term loan", "borrowing powers",
         "term loan", "working capital facility", "cash credit"),
    ),
    (
        "Investing the funds of the company",
        "s.179(3)(e)",
        ("invest the funds", "investment of funds", "investing the funds of the company", "invest surplus funds"),
    ),
    (
        "Granting loans or giving guarantees or providing security in respect of loans",
        "s.179(3)(f)",
        ("grant a loan", "granting of loan", "give guarantee", "giving guarantee", "corporate guarantee",
         "provide security in respect of", "inter-corporate loan", "inter corporate loan"),
    ),
    (
        "Approving the financial statements and the Board's Report",
        "s.179(3)(g)",
        ("financial statement", "balance sheet", "board's report", "boards report", "directors' report", "annual account"),
    ),
    (
        "Diversifying the business of the company",
        "s.179(3)(h)",
        ("diversify the business", "diversification of business"),
    ),
    (
        "Approving amalgamation, merger or reconstruction",
        "s.179(3)(i)",
        ("amalgamation", "merger", "demerger", "scheme of arrangement", "reconstruction"),
    ),
    (
        "Taking over a company or acquiring a controlling or substantial stake in another company",
        "s.179(3)(j)",
        ("takeover", "take over another company", "take over a company", "controlling interest", "acquisition of control",
         "substantial stake"),
    ),
    (
        "Making political contributions",
        "s.179(3)(k); Rule 8(1)",
        ("political contribution", "political part"),
    ),
    (
        "Appointing or removing key managerial personnel",
        "s.179(3)(k); Rule 8(2)",
        ("appointment of key managerial", "removal of key managerial", "appoint the managing director",
         "appointment of managing director", "appointment of whole-time director", "appointment of whole time director",
         "as whole-time director", "as managing director", "appointment of chief financial officer",
         "as chief financial officer", "appointment of company secretary", "as company secretary",
         "appointment of chief executive officer"),
    ),
    (
        "Appointing the internal auditors and the secretarial auditor",
        "s.179(3)(k); Rule 8(4)",
        ("internal auditor", "secretarial auditor"),
    ),
]

# G.S.R. 466(E), 5 June 2015: a section 8 company may decide these by circulation.
SECTION8_CIRCULATION = ("s.179(3)(d)", "s.179(3)(e)", "s.179(3)(f)")


def _normalise(text: str) -> str:
    """Lower-case and collapse whitespace so phrase matching is not defeated by
    line breaks in a pasted resolution."""
    return re.sub(r"\s+", " ", (text or "").lower())


def matters(title: str, resolution_text: str | None, description: str | None = None) -> list[dict[str, str]]:
    """The s.179(3) and Rule 8 matters the text reads as: one hit per matter, with the phrase that matched."""
    haystack = " ".join(_normalise(t) for t in (title, description or "", resolution_text or ""))
    hits: list[dict[str, str]] = []
    for matter, reference, phrases in RESTRICTED_MATTERS:
        for phrase in phrases:
            if phrase in haystack:
                hits.append({"matter": matter, "reference": reference, "matched": phrase.strip()})
                break
    return hits


def check(
    title: str, resolution_text: str, description: str | None = None, *, entity_class: str | None = None
) -> dict[str, Any]:
    """Evaluate a proposed circular. Returns the stored eligibility result.

    ``eligible`` False means the caller must refuse to circulate. A section 8 company may pass clauses (d),
    (e) and (f) by circulation (G.S.R. 466(E)), so for one those are noted, not blocked.
    """
    hits = matters(title, resolution_text, description)
    noted: list[dict[str, str]] = []
    if entity_class == "section8":
        noted = [h for h in hits if h["reference"] in SECTION8_CIRCULATION]
        hits = [h for h in hits if h["reference"] not in SECTION8_CIRCULATION]

    if not hits:
        message = "No restricted matter detected. This resolution may be passed by circulation."
        if noted:
            message = (
                "This resolution reads as " + "; ".join(f"{h['matter']} ({h['reference']})" for h in noted)
                + ", which a section 8 company may decide by circulation (G.S.R. 466(E), 5 June 2015)."
            )
        return {"eligible": True, "blocked_matters": [], "noted_matters": noted, "message": message}

    listed = "; ".join(f"{h['matter']} ({h['reference']})" for h in hits)
    return {
        "eligible": False,
        "blocked_matters": hits,
        "noted_matters": noted,
        "message": (
            "This resolution appears to concern a matter the Board may only decide at a meeting: "
            f"{listed}. Section 179(3) of the Companies Act, 2013 keeps it to a meeting of the Board, so "
            "passing it by circulation would make the resolution void. Convene a board meeting instead."
        ),
    }


def override_note(hits: list[dict[str, str]]) -> str:
    """Wording recorded when a user insists the flag is wrong.

    The check is keyword-based and will sometimes be wrong — a resolution can mention
    "merger" in passing without being about one. A professional can proceed, but the
    override is written into the record with what was flagged, so the judgement is
    attributable rather than invisible.
    """
    flagged = ", ".join(h["matter"] for h in hits)
    return (
        f"Section 179(3) check flagged: {flagged}. Overridden on the user's judgement that the "
        f"resolution does not in substance concern a restricted matter."
    )
