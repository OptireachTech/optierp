"""The block tree — the one interface every document format renders from.

Plan §2.6. A content pack's fragments are **structured blocks**, never HTML strings.
That discipline is the whole reason a Word renderer can be added later without
rewriting every pack: HTML→DOCX conversion produces documents no Company Secretary
can edit cleanly, so the tree has to stay format-neutral from the start.

A block is a plain dict so packs are JSON and reviewable by a non-programmer:

    {"type": "heading", "level": 2, "text": "NOTICE OF BOARD MEETING"}
    {"type": "paragraph", "text": "Notice is hereby given that ..."}
    {"type": "list", "ordered": true, "items": ["To consider ...", "To approve ..."]}
    {"type": "table", "columns": ["Sr.", "Name"], "rows": [["1", "..."]]}
    {"type": "signature_grid", "signatories": [{"name": "...", "designation": "..."}]}
    {"type": "spacer"} · {"type": "page_break"} · {"type": "divider"}

Text carries ``{{ variable }}`` placeholders resolved against a flat context before
rendering, so substitution happens once, here, rather than in each renderer.
"""

from __future__ import annotations

import re
from typing import Any

BLOCK_TYPES = frozenset(
    {
        "heading",
        "paragraph",
        "list",
        "table",
        "signature_grid",
        "key_values",
        "quote",
        "spacer",
        "divider",
        "page_break",
    }
)

# Fragments a pack may define. Notice, minutes and attendance render from the same
# agenda blocks, which is what keeps their numbering and wording identical.
FRAGMENT_NAMES = frozenset(
    {
        "notice",
        "notes_to_agenda",
        "minutes_narration",
        "resolution",
        "ctc",
        "letter",
        "attendance",
        "explanatory_statement",
    }
)

_PLACEHOLDER = re.compile(r"\{\{\s*([a-zA-Z0-9_.]+)\s*\}\}")


class BlockError(ValueError):
    """A pack's block tree is malformed. Raised at load time, never at render time."""


def validate_tree(blocks: Any, *, where: str = "fragment") -> list[dict[str, Any]]:
    """Check a block list and return it. Fails loudly, and only on load.

    A pack with a bad tree must never reach a document; catching it when the pack is
    saved means a reviewer sees the error, not a client.
    """
    if not isinstance(blocks, list):
        raise BlockError(f"{where}: expected a list of blocks, got {type(blocks).__name__}")

    for i, block in enumerate(blocks):
        at = f"{where}[{i}]"
        if not isinstance(block, dict):
            raise BlockError(f"{at}: expected an object, got {type(block).__name__}")
        kind = block.get("type")
        if kind not in BLOCK_TYPES:
            raise BlockError(
                f"{at}: unknown block type {kind!r}. Valid: {', '.join(sorted(BLOCK_TYPES))}"
            )

        if kind == "heading":
            _require(block, "text", at)
            level = block.get("level", 2)
            if not isinstance(level, int) or not 1 <= level <= 4:
                raise BlockError(f"{at}: heading level must be 1-4")
        elif kind in ("paragraph", "quote"):
            _require(block, "text", at)
        elif kind == "list":
            items = block.get("items")
            if not isinstance(items, list) or not all(isinstance(x, str) for x in items):
                raise BlockError(f"{at}: list needs an 'items' array of strings")
        elif kind == "table":
            cols = block.get("columns")
            rows = block.get("rows", [])
            if not isinstance(cols, list) or not cols:
                raise BlockError(f"{at}: table needs a non-empty 'columns' array")
            if not isinstance(rows, list):
                raise BlockError(f"{at}: table 'rows' must be an array")
            for r, row in enumerate(rows):
                if not isinstance(row, list):
                    raise BlockError(f"{at}.rows[{r}]: each row must be an array")
        elif kind == "key_values":
            pairs = block.get("pairs")
            if not isinstance(pairs, list):
                raise BlockError(f"{at}: key_values needs a 'pairs' array of [label, value]")
        elif kind == "signature_grid":
            if not isinstance(block.get("signatories", []), list):
                raise BlockError(f"{at}: signature_grid 'signatories' must be an array")

    return blocks


def _require(block: dict[str, Any], field: str, at: str) -> None:
    if not isinstance(block.get(field), str):
        raise BlockError(f"{at}: '{field}' is required and must be a string")


def placeholders(blocks: list[dict[str, Any]]) -> set[str]:
    """Every ``{{ name }}`` used anywhere in the tree.

    Used to tell an author which variables a pack actually needs, and to warn when a
    guided form would leave one unfilled.
    """
    found: set[str] = set()

    def walk(value: Any) -> None:
        if isinstance(value, str):
            found.update(_PLACEHOLDER.findall(value))
        elif isinstance(value, list):
            for v in value:
                walk(v)
        elif isinstance(value, dict):
            for v in value.values():
                walk(v)

    walk(blocks)
    return found


def _lookup(context: dict[str, Any], dotted: str) -> Any:
    """Resolve ``entity.name`` style paths against a nested context."""
    node: Any = context
    for part in dotted.split("."):
        if isinstance(node, dict):
            node = node.get(part)
        else:
            node = getattr(node, part, None)
        if node is None:
            return None
    return node


def resolve(blocks: list[dict[str, Any]], context: dict[str, Any], *, strict: bool = False) -> list[dict[str, Any]]:
    """Substitute placeholders throughout the tree, returning a new tree.

    Unresolved names become ``[name]`` rather than an empty gap, so a missing value is
    visible on the page instead of producing a sentence that reads as complete but
    says something false. ``strict`` raises instead, for a pre-issue check.
    """
    missing: set[str] = set()

    def sub(text: str) -> str:
        def one(match: re.Match[str]) -> str:
            name = match.group(1)
            value = _lookup(context, name)
            if value is None or value == "":
                missing.add(name)
                return f"[{name}]"
            return str(value)

        return _PLACEHOLDER.sub(one, text)

    def walk(value: Any) -> Any:
        if isinstance(value, str):
            return sub(value)
        if isinstance(value, list):
            return [walk(v) for v in value]
        if isinstance(value, dict):
            return {k: walk(v) for k, v in value.items()}
        return value

    out = [walk(b) for b in blocks]
    if strict and missing:
        raise BlockError(
            "Cannot issue with unfilled values: " + ", ".join(sorted(missing))
        )
    return out


# The sentinel `resolve()` leaves behind for a value it could not fill. Matching the
# placeholder name grammar rather than any bracket keeps legitimate prose — "[sic]", a
# citation, a bracketed aside — from being mistaken for a hole.
_UNFILLED = re.compile(r"\[([a-zA-Z0-9_.]+)\]")


def unfilled(blocks: list[dict[str, Any]]) -> set[str]:
    """Names still showing as ``[name]`` anywhere in an already-resolved tree.

    ``resolve()`` substitutes at generation time and writes ``[name]`` where it had
    nothing to put, so this reads the result rather than re-resolving: by the time a
    document is being issued the inputs are long gone, and the tree is the record.
    """
    found: set[str] = set()

    def walk(value: Any) -> None:
        if isinstance(value, str):
            found.update(_UNFILLED.findall(value))
        elif isinstance(value, list):
            for v in value:
                walk(v)
        elif isinstance(value, dict):
            for v in value.values():
                walk(v)

    walk(blocks)
    return found


_AS_KIND = {"ordinary": "an Ordinary Resolution", "special": "a Special Resolution"}
# Where a pack wants the agenda: a block carrying ``"slot": "agenda"``. A pack without one gets the
# agenda after its last block, as before.
AGENDA_SLOT = "agenda"


def _paragraphs(text: str) -> list[dict[str, Any]]:
    return [{"type": "paragraph", "text": t.strip()} for t in text.split("\n\n") if t.strip()]


def _names(ids: list[str], people: dict[str, str]) -> str:
    """'A', 'A and B', 'A, B and C'. An id with no name on file shows as a visible gap."""
    names = [people.get(str(i)) or "[director]" for i in ids]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _interest_blocks(item: dict[str, Any], people: dict[str, str], private: bool) -> list[dict[str, Any]]:
    """Who was interested in the item and what they did (s.184(2); SS-1)."""
    out: list[dict[str, Any]] = []
    interests = item.get("interests") or []
    for withdrew in (True, False):
        rows = [r for r in interests if bool(r.get("withdrew", True)) is withdrew]
        if not rows:
            continue
        natures = "; ".join(f"{people.get(str(r['person_id'])) or '[director]'}: {r['nature']}" for r in rows if r.get("nature"))
        who = _names([r["person_id"] for r in rows], people)
        plural = len(rows) > 1
        if withdrew:
            text = (
                f"{who}, being interested in this item, did not participate in the discussion or the voting "
                f"and {'were' if plural else 'was'} not present while it was considered."
            )
        elif private:
            text = (
                f"{who} disclosed {'their interests' if plural else 'an interest'} in this item and, the Company "
                "being a private company, took part in the discussion and the voting after that disclosure "
                "(section 184(2), as it applies to a private company under notification G.S.R. 464(E) of "
                "5 June 2015)."
            )
        else:
            text = f"{who} disclosed {'their interests' if plural else 'an interest'} in this item and remained present."
        out.append({"type": "paragraph", "text": text + (f" Nature of interest: {natures}." if natures else "")})
    return out


VOTING_METHODS = {
    "show_of_hands": "a show of hands",
    "poll": "a poll",
    "e_voting": "remote e-voting",
    "e_voting_and_poll": "remote e-voting and voting at the meeting",
    "postal_ballot": "a postal ballot",
}


def votes_sentence(votes: dict[str, Any]) -> str:
    method = VOTING_METHODS.get(votes.get("method") or "", "the vote")
    for_, against = int(votes.get("votes_for") or 0), int(votes.get("votes_against") or 0)
    if votes.get("method") == "show_of_hands":
        text = f"On {method}, {for_:,} members voted for the resolution and {against:,} against"
    else:
        text = f"On {method}, {for_:,} votes were cast for the resolution and {against:,} against"
    if votes.get("invalid"):
        text += f"; {int(votes['invalid']):,} were invalid"
    return text + "."


def _result_blocks(item: dict[str, Any], people: dict[str, str], body: str) -> list[dict[str, Any]]:
    """What became of the item, and who dissented or abstained (s.118(4)(b))."""
    outcome = item.get("outcome")
    if outcome is None and item.get("is_passed") is not None:
        outcome = "passed" if item["is_passed"] else "not_passed"
    kind = item.get("resolution_kind")
    out: list[dict[str, Any]] = []
    resolution = bool(item.get("resolution_text"))
    if outcome == "passed" and resolution:
        out.append({"type": "paragraph", "text": "The resolution was passed" + (" with the requisite majority." if kind in _AS_KIND else ".")})
    elif outcome == "passed":
        out.append({"type": "paragraph", "text": f"The {body} approved the same."})
    elif outcome == "not_passed" and resolution:
        out.append({"type": "paragraph", "text": "The resolution was not passed."})
    elif outcome == "not_passed":
        out.append({"type": "paragraph", "text": f"The {body} did not approve it."})
    elif outcome == "noted":
        out.append({"type": "paragraph", "text": f"The {body} noted the same."})
    elif outcome == "deferred":
        out.append({"type": "paragraph", "text": "Consideration of this item was deferred."})
    elif outcome == "withdrawn":
        out.append({"type": "paragraph", "text": "This item was withdrawn."})
    votes = item.get("votes")
    if votes and outcome in ("passed", "not_passed"):
        out.append({"type": "paragraph", "text": votes_sentence(votes)})
    dissents = item.get("dissents") or []
    against = [d["person_id"] for d in dissents if (d.get("kind") or "dissent") == "dissent"]
    abstained = [d["person_id"] for d in dissents if d.get("kind") == "abstain"]
    if against:
        out.append({"type": "paragraph", "text": f"{_names(against, people)} dissented from the resolution."})
    if abstained:
        out.append({"type": "paragraph", "text": f"{_names(abstained, people)} abstained from voting."})
    return out


def attendance_note_blocks(attendance: list[tuple[str, str]]) -> list[dict[str, Any]]:
    """Leave of absence and absence, for the minutes of a board or committee meeting (SS-1).

    ``attendance`` is (name, status) for each row of the attendance sheet."""
    leave = [n for n, st in attendance if st == "leave_of_absence"]
    absent = [n for n, st in attendance if st == "absent"]
    out: list[dict[str, Any]] = []
    if leave:
        names = leave[0] if len(leave) == 1 else ", ".join(leave[:-1]) + " and " + leave[-1]
        out.append({"type": "paragraph", "text": f"Leave of absence was granted to {names}, who had sought it."})
    if absent:
        names = absent[0] if len(absent) == 1 else ", ".join(absent[:-1]) + " and " + absent[-1]
        out.append({"type": "paragraph", "text": f"{names} {'were' if len(absent) > 1 else 'was'} absent."})
    return out


def agenda_blocks(
    items: list[dict[str, Any]],
    *,
    style: str = "notice",
    general: bool = False,
    people: dict[str, str] | None = None,
    private: bool = False,
    body: str = "Board",
) -> list[dict[str, Any]]:
    """Render agenda items as blocks — the shared source for notice and minutes.

    ``style='notice'`` lists the business to be transacted; ``style='minutes'`` narrates
    each item followed by its resolution. Both walk the same ordered list, which is what
    guarantees item 4 in the notice is item 4 in the minutes.

    A general meeting's notice sets out each resolution and the kind it is proposed as, under
    Ordinary or Special Business headings in agenda order (the numbering never changes to group
    them). A board meeting's notice adds the notes on agenda (SS-1). The s.102 statement is not
    here: it is annexed after the notice (``explanatory_statement_blocks``).
    """
    blocks: list[dict[str, Any]] = []

    if style == "notice":
        if general and any(i.get("resolution_text") or i.get("business") for i in items):
            current = None
            for idx, item in enumerate(items, start=1):
                business = item.get("business") or "special"
                if business != current:
                    blocks.append({"type": "heading", "level": 3, "text": f"{business.capitalize()} Business"})
                    current = business
                blocks.append({"type": "paragraph", "text": f"{idx}. {item.get('title', '')}"})
                if item.get("resolution_text"):
                    kind = _AS_KIND.get(item.get("resolution_kind") or "", "a Resolution")
                    blocks.append({"type": "paragraph", "text": f"To consider and, if thought fit, to pass, with or without modification(s), the following resolution as {kind}:"})
                    blocks.extend({"type": "quote", "text": t["text"]} for t in _paragraphs(item["resolution_text"]))
            return blocks
        blocks.append(
            {
                "type": "list",
                "ordered": True,
                "items": [item.get("title", "") for item in items],
            }
        )
        notes = [(idx, item) for idx, item in enumerate(items, start=1) if item.get("body")]
        if notes and not general:
            blocks.append({"type": "heading", "level": 3, "text": "Notes on agenda"})
            for idx, item in notes:
                blocks.append({"type": "heading", "level": 4, "text": f"Item {idx}: {item.get('title', '')}"})
                blocks.extend(_paragraphs(item["body"]))
        return blocks

    people = people or {}
    for idx, item in enumerate(items, start=1):
        blocks.append({"type": "heading", "level": 3, "text": f"{idx}. {item.get('title', '')}"})
        # Interested directors are recorded before the business, because they left before it.
        blocks.extend(_interest_blocks(item, people, private))
        if item.get("body"):
            blocks.extend(_paragraphs(item["body"]))
        # A resolution that was never moved (the item was noted, deferred or withdrawn) is not quoted.
        moved = item.get("outcome") not in ("noted", "deferred", "withdrawn")
        if item.get("resolution_text") and moved:
            kind = item.get("resolution_kind")
            if kind in _AS_KIND:
                blocks.append({"type": "paragraph", "text": f"The following resolution was proposed as {_AS_KIND[kind]}:"})
            blocks.extend({"type": "quote", "text": t["text"]} for t in _paragraphs(item["resolution_text"]))
        blocks.extend(_result_blocks(item, people, body))
    return blocks


def explanatory_statement_blocks(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The statement annexed to a general meeting's notice under s.102(1), one part per item of
    special business, numbered as on the notice. An item with no statement shows a visible gap
    (``[explanatory_statement]``) so the notice cannot be issued as if it were complete."""
    special = [(idx, i) for idx, i in enumerate(items, start=1) if (i.get("business") or "special") == "special"]
    if not special:
        return []
    blocks: list[dict[str, Any]] = [
        {"type": "page_break"},
        {"type": "heading", "level": 3, "text": "Explanatory statement under section 102 of the Companies Act, 2013"},
        {"type": "paragraph", "text": "The following statement sets out the material facts relating to the special business in the notice."},
    ]
    for idx, item in special:
        blocks.append({"type": "heading", "level": 4, "text": f"Item No. {idx}: {item.get('title', '')}"})
        text = item.get("explanatory_statement")
        blocks.extend(_paragraphs(text) if text else [{"type": "paragraph", "text": "[explanatory_statement]"}])
    return blocks
