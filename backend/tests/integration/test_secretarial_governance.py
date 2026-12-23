"""Integration: governance flows end to end, through the public API.

Two workflows, each the kind of thing that fails in the seams between steps rather than
inside any one function:

* **A meeting**, from scheduling through the notice, the papers, the directors' portal
  acknowledgements, attendance and quorum, to signed minutes -- with the minutes-book
  number allocated exactly once, at signing, so an abandoned draft never leaves a gap.
* **A resolution by circulation**: the Rule 5 gate, the s.184 exclusion of an interested
  director, a tally that resolves as early as it can, one immutable vote per director,
  ratification onto a board agenda, and a certified true copy taken from the result.

The directors never log in. Their evidence comes through tokenised portal links, so these
tests capture the raw tokens the service mints (they exist in plaintext nowhere else) and
then call the portal with no Authorization header at all -- which is the whole point of it.
"""

import asyncio
import json
import pathlib
import uuid
from datetime import UTC, date, datetime, timedelta

import pytest
import pytest_asyncio

pytestmark = pytest.mark.asyncio

API = "/api/v1"
NAME = "Harbour Logistics Pvt Ltd"
CIN = "U63090MH2017PTC400001"


@pytest_asyncio.fixture(autouse=True)
async def _schema(ctx):  # noqa: ARG001 — depended on for ordering; it builds the schema
    return None


@pytest.fixture
def tokens(monkeypatch):
    """Capture every portal token the service mints. Only its hash is stored, so the
    plaintext is otherwise unrecoverable -- exactly as for a director reading an email."""
    from app.services.secretarial import circulation

    captured: list[dict] = []
    real = circulation._issue_token

    async def spy(db, **kwargs):
        raw = await real(db, **kwargs)
        captured.append(
            {"purpose": kwargs["purpose"], "person_id": str(kwargs["person_id"]), "token": raw}
        )
        return raw

    monkeypatch.setattr(circulation, "_issue_token", spy)
    return captured


# --- helpers -----------------------------------------------------------------------


async def _publish_packs(*codes: str) -> None:
    """Publish real packs from the shipped catalogue under a loudly placeholder reviewer.

    Rendering needs a *published* pack -- the publish gate of plan section 2.12 doing its
    job. The ctx fixture seeds no content, so the tests publish the actual shipped packs
    rather than hand-made stand-ins that could drift from what production renders."""
    from sqlalchemy import select

    from app.core.database import async_session_factory
    from app.models.secretarial import SecretarialContentPack

    seed = pathlib.Path(__file__).resolve().parents[2] / "data" / "seeds" / "secretarial_content_packs.json"
    catalogue = {p["code"]: p for p in json.loads(seed.read_text(encoding="utf-8"))}
    async with async_session_factory() as db:
        for code in codes:
            if await db.scalar(select(SecretarialContentPack.id).where(SecretarialContentPack.code == code)):
                continue
            pack = catalogue[code]
            db.add(
                SecretarialContentPack(
                    company_id=None,
                    code=pack["code"],
                    version=1,
                    title=pack["title"],
                    event_type=pack["event_type"],
                    applies_to_kinds=pack.get("applies_to_kinds"),
                    fragments=pack["fragments"],
                    variables=pack.get("variables"),
                    compliance_meta=pack.get("compliance_meta"),
                    source_ref=pack.get("source_ref"),
                    review_status="published",
                    reviewer_name="Test Reviewer (placeholder, NOT a real sign-off)",
                    reviewer_credential="ACS 00000",
                    reviewed_on=date(2026, 1, 1),
                    published_at=datetime.now(UTC),
                    effective_from=date(2020, 1, 1),
                    is_system=True,
                )
            )
        await db.commit()


def _when(days: int) -> str:
    return (datetime.now(UTC) + timedelta(days=days)).replace(microsecond=0).isoformat()


async def _board(client, headers, directors: int = 3) -> dict:
    """A private company with a serving board."""
    resp = await client.post(
        f"{API}/secretarial/entities",
        json={"entity_name": NAME, "kind": "company", "entity_class": "private", "cin": CIN},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    entity_id = resp.json()["id"]
    people: list[str] = []
    for i in range(directors):
        person = await client.post(
            f"{API}/secretarial/persons",
            json={"full_name": f"Director {chr(65 + i)}", "din": f"1000000{i + 1}"},
            headers=headers,
        )
        assert person.status_code == 201, person.text
        appointed = await client.post(
            f"{API}/secretarial/appointments",
            json={
                "entity_id": entity_id,
                "person_id": person.json()["id"],
                "role_type": "director",
                "appointed_on": "2020-04-01",
            },
            headers=headers,
        )
        assert appointed.status_code == 201, appointed.text
        people.append(person.json()["id"])
    return {"entity_id": entity_id, "people": people}


async def _meeting(client, headers, entity_id: str, days: int, **extra) -> dict:
    resp = await client.post(
        f"{API}/secretarial/meetings",
        json={
            "entity_id": entity_id,
            "meeting_type": "board",
            "scheduled_at": _when(days),
            "venue": "Registered office",
            **extra,
        },
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _move(client, headers, meeting_id: str, target: str, **extra):
    return await client.post(
        f"{API}/secretarial/meetings/{meeting_id}/transition",
        json={"target": target, **extra},
        headers=headers,
    )


async def _ok(resp, code: int = 200) -> dict:
    assert resp.status_code == code, resp.text
    return resp.json()


async def _sign(client, headers, meeting: dict, pages: int = 1) -> dict:
    """Walk a meeting to signed minutes, as the minute book would see it."""
    on = meeting["scheduled_at"][:10]
    await _ok(await _move(client, headers, meeting["id"], "scheduled"))
    await _ok(await _move(client, headers, meeting["id"], "held", on_date=on))
    await _ok(await _move(client, headers, meeting["id"], "minutes_draft"))
    return await _ok(await _move(client, headers, meeting["id"], "minutes_signed", pages=pages))


# --- A meeting, notice to signed minutes -------------------------------------------


async def test_a_board_meeting_runs_from_notice_to_signed_minutes(ctx, tokens):
    client, _company, headers = ctx
    await _publish_packs("board-meeting")
    board = await _board(client, headers)
    entity_id, people = board["entity_id"], board["people"]

    meeting = await _meeting(client, headers, entity_id, days=14, chairperson_id=people[0])
    assert meeting["status"] == "draft"
    assert meeting["serial_no"] == 1

    # Participants come from the register, not from whoever is typed in: a board meeting is
    # every serving director, which is what makes a wrong-recipient pack impossible.
    attendance = await _ok(
        await client.get(f"{API}/secretarial/meetings/{meeting['id']}/attendance", headers=headers)
    )
    assert {a["person_id"] for a in attendance} == set(people)

    agenda = await _ok(
        await client.put(
            f"{API}/secretarial/meetings/{meeting['id']}/agenda",
            json=[
                {"title": "Approve the minutes of the last meeting"},
                {
                    "title": "Open a current account",
                    "resolution_text": "RESOLVED THAT a current account be opened with the Bank.",
                },
            ],
            headers=headers,
        )
    )
    assert [a["seq"] for a in agenda] == [1, 2]

    # Notice, minutes and attendance all render from the one agenda.
    docs = await _ok(
        await client.post(
            f"{API}/secretarial/meetings/{meeting['id']}/generate-pack", json={}, headers=headers
        ),
    )
    assert len(docs) == 3

    # The state machine refuses a jump, and names the way forward.
    skipped = await _move(client, headers, meeting["id"], "minutes_draft")
    assert skipped.status_code == 422, skipped.text
    assert "Next:" in skipped.text
    await _ok(await _move(client, headers, meeting["id"], "scheduled"))

    # --- circulation: each director gets a personal link and their own timeline ----------
    circ = await _ok(
        await client.post(
            f"{API}/secretarial/meetings/{meeting['id']}/circulate",
            json={"send_email": False},
            headers=headers,
        )
    )
    view_tokens = [t for t in tokens if t["purpose"] == "circulation_view"]
    assert len(view_tokens) == 3
    assert (await _ok(await client.get(f"{API}/secretarial/meetings/{meeting['id']}", headers=headers)))[
        "status"
    ] == "circulated"

    first = next(t for t in view_tokens if t["person_id"] == people[0])
    second = next(t for t in view_tokens if t["person_id"] == people[1])

    # No Authorization header anywhere in the portal calls below. That is the point.
    opened = await _ok(await client.get(f"{API}/portal/c/{first['token']}"))
    assert opened["entity_name"] == NAME
    assert opened["recipient_name"] == "Director A"
    assert len(opened["documents"]) == 3
    acknowledged = await _ok(await client.post(f"{API}/portal/c/{first['token']}/acknowledge"))
    assert acknowledged["status"] == "acknowledged"
    await _ok(await client.get(f"{API}/portal/c/{second['token']}"))  # opened, not acknowledged

    timeline = {
        r["person_id"]: r["status"]
        for r in await _ok(
            await client.get(
                f"{API}/secretarial/meetings/circulations/{circ['id']}/recipients", headers=headers
            )
        )
    }
    assert timeline == {people[0]: "acknowledged", people[1]: "viewed", people[2]: "pending"}

    # A director's link opens *their* papers and nothing else.
    stray = await client.get(f"{API}/portal/c/{first['token']}/documents/{uuid.uuid4()}")
    assert stray.status_code in (401, 403, 404), stray.text
    # ...and it is single-purpose: a papers link cannot be used to cast a vote.
    wrong_door = await client.post(
        f"{API}/portal/r/{first['token']}/respond", json={"decision": "consented"}
    )
    assert wrong_door.status_code in (401, 403, 404), wrong_door.text

    evidence = await client.get(
        f"{API}/secretarial/meetings/circulations/{circ['id']}/audit-export", headers=headers
    )
    assert evidence.status_code == 200, evidence.text
    assert evidence.headers["content-type"].startswith("text/csv")
    assert "Director A" in evidence.text

    # --- attendance and quorum (s.174: one third of *total strength*, minimum two) -------
    def sheet(*present: int) -> list[dict]:
        return [
            {"person_id": p, "status": "present" if i in present else "absent"}
            for i, p in enumerate(people)
        ]

    await _ok(
        await client.put(
            f"{API}/secretarial/meetings/{meeting['id']}/attendance", json=sheet(0), headers=headers
        )
    )
    alone = await _ok(await client.get(f"{API}/secretarial/meetings/{meeting['id']}/compliance", headers=headers))
    assert alone["quorum"]["met"] is False, "one director of three is not a quorum"
    await _ok(
        await client.put(
            f"{API}/secretarial/meetings/{meeting['id']}/attendance", json=sheet(0, 1), headers=headers
        )
    )
    enough = await _ok(await client.get(f"{API}/secretarial/meetings/{meeting['id']}/compliance", headers=headers))
    assert enough["quorum"]["met"] is True

    # --- held, minutes drafted, minutes signed: the book number is taken here and only here
    on = meeting["scheduled_at"][:10]
    held = await _ok(await _move(client, headers, meeting["id"], "held", on_date=on))
    assert held["held_at"].startswith(on)
    assert held["minutes_entry_no"] is None, "nothing is numbered before signing"
    await _ok(await _move(client, headers, meeting["id"], "minutes_draft"))
    signed = await _ok(await _move(client, headers, meeting["id"], "minutes_signed", pages=3))
    assert signed["minutes_entry_no"] == 1
    assert (signed["minutes_page_from"], signed["minutes_page_to"]) == (1, 3)

    # The row *is* the minute book now: nothing about it may quietly change.
    for attempt in (
        client.patch(f"{API}/secretarial/meetings/{meeting['id']}", json={"venue": "Elsewhere"}, headers=headers),
        client.put(f"{API}/secretarial/meetings/{meeting['id']}/agenda", json=[{"title": "New"}], headers=headers),
        client.put(f"{API}/secretarial/meetings/{meeting['id']}/attendance", json=sheet(0, 1, 2), headers=headers),
    ):
        refused = await attempt
        assert refused.status_code == 422, refused.text

    closed = await _ok(await _move(client, headers, meeting["id"], "closed"))
    assert closed["status"] == "closed"
    assert (await _move(client, headers, meeting["id"], "minutes_draft")).status_code == 422


async def test_a_draft_agenda_can_be_sent_for_comments_without_starting_the_notice(ctx, tokens):
    client, _company, headers = ctx
    await _publish_packs("board-meeting")
    board = await _board(client, headers)
    entity_id, people = board["entity_id"], board["people"]
    meeting = await _meeting(client, headers, entity_id, days=14, chairperson_id=people[0])
    await _ok(
        await client.put(
            f"{API}/secretarial/meetings/{meeting['id']}/agenda",
            json=[{"title": "Open a current account"}],
            headers=headers,
        )
    )
    await _ok(
        await client.post(
            f"{API}/secretarial/meetings/{meeting['id']}/generate-pack", json={}, headers=headers
        )
    )
    await _ok(await _move(client, headers, meeting["id"], "scheduled"))
    stamped = (
        await _ok(await client.get(f"{API}/secretarial/meetings/{meeting['id']}", headers=headers))
    )["notice_sent_on"]

    draft = await _ok(
        await client.post(
            f"{API}/secretarial/meetings/{meeting['id']}/circulate",
            json={"send_email": False, "invites_comments": True},
            headers=headers,
        )
    )
    assert draft["invites_comments"] is True
    assert "Draft agenda" in draft["subject"]

    # A draft is not the notice: the meeting is not moved on and the notice date is untouched.
    after = await _ok(await client.get(f"{API}/secretarial/meetings/{meeting['id']}", headers=headers))
    assert after["status"] == "scheduled"
    assert after["notice_sent_on"] == stamped

    link = next(t for t in tokens if t["person_id"] == people[0])["token"]
    opened = await _ok(await client.get(f"{API}/portal/c/{link}"))
    assert opened["invites_comments"] is True
    assert opened["comments"] == []

    sent = await _ok(
        await client.post(f"{API}/portal/c/{link}/comments", json={"comment": "Move item 1 to the end."})
    )
    assert [c["comment"] for c in sent] == ["Move item 1 to the end."]
    blank = await client.post(f"{API}/portal/c/{link}/comments", json={"comment": "   "})
    assert blank.status_code == 422, blank.text

    # The sender sees who said what; another director's link shows only their own.
    seen = await _ok(
        await client.get(
            f"{API}/secretarial/meetings/circulations/{draft['id']}/comments", headers=headers
        )
    )
    assert [(c["person_name"], c["comment"]) for c in seen] == [
        ("Director A", "Move item 1 to the end.")
    ]
    other = next(t for t in tokens if t["person_id"] == people[1])["token"]
    assert (await _ok(await client.get(f"{API}/portal/c/{other}")))["comments"] == []

    # The formal circulation takes no comments, and it is the one that moves the meeting on.
    formal = await _ok(
        await client.post(
            f"{API}/secretarial/meetings/{meeting['id']}/circulate",
            json={"send_email": False},
            headers=headers,
        )
    )
    assert formal["invites_comments"] is False
    formal_link = [t for t in tokens if t["person_id"] == people[0]][-1]["token"]
    refused = await client.post(f"{API}/portal/c/{formal_link}/comments", json={"comment": "x"})
    assert refused.status_code == 422, refused.text
    after = await _ok(await client.get(f"{API}/secretarial/meetings/{meeting['id']}", headers=headers))
    assert after["status"] == "circulated"


async def test_the_minutes_book_is_gap_free_even_when_a_draft_is_abandoned(ctx):
    """Consecutive numbering exists to make a missing entry visible, so a number must never
    be burned by a meeting that did not happen."""
    client, _company, headers = ctx
    board = await _board(client, headers)
    entity_id = board["entity_id"]

    first = await _sign(client, headers, await _meeting(client, headers, entity_id, days=10), pages=3)
    assert (first["minutes_entry_no"], first["minutes_page_from"], first["minutes_page_to"]) == (1, 1, 3)

    abandoned = await _meeting(client, headers, entity_id, days=20)
    cancelled = await _ok(await _move(client, headers, abandoned["id"], "cancelled"))
    assert cancelled["status"] == "cancelled"
    assert cancelled["minutes_entry_no"] is None

    second = await _sign(client, headers, await _meeting(client, headers, entity_id, days=30), pages=2)
    assert (second["minutes_entry_no"], second["minutes_page_from"], second["minutes_page_to"]) == (2, 4, 5)
    third = await _sign(client, headers, await _meeting(client, headers, entity_id, days=40))
    assert (third["minutes_entry_no"], third["minutes_page_from"], third["minutes_page_to"]) == (3, 6, 6)

    # A cancelled meeting keeps its serial: its notice went out under that number, so the
    # next meeting must not reuse it.
    listing = await _ok(await client.get(f"{API}/secretarial/meetings", params={"entity_id": entity_id}, headers=headers))
    assert sorted(m["serial_no"] for m in listing["items"]) == [1, 2, 3, 4]


async def test_two_meetings_signed_at_once_get_different_book_numbers(ctx):
    """The counter is taken with SELECT ... FOR UPDATE. Two people signing at the same
    moment must never both read the same next entry number."""
    client, _company, headers = ctx
    board = await _board(client, headers)
    entity_id = board["entity_id"]

    # Establish the book, so the counter row already exists and only the lock is under test.
    await _sign(client, headers, await _meeting(client, headers, entity_id, days=10))

    meetings = [await _meeting(client, headers, entity_id, days=20 + i) for i in range(2)]
    for m in meetings:
        on = m["scheduled_at"][:10]
        await _ok(await _move(client, headers, m["id"], "scheduled"))
        await _ok(await _move(client, headers, m["id"], "held", on_date=on))
        await _ok(await _move(client, headers, m["id"], "minutes_draft"))

    results = await asyncio.gather(
        *[_move(client, headers, m["id"], "minutes_signed", pages=2) for m in meetings]
    )
    bodies = [await _ok(r) for r in results]
    assert sorted(b["minutes_entry_no"] for b in bodies) == [2, 3]
    assert sorted(b["minutes_page_from"] for b in bodies) == [2, 4]


async def test_a_notice_that_is_too_short_is_refused_unless_shorter_notice_is_consented(ctx):
    """SS-1: seven days for a board meeting. Shorter notice is lawful with the directors'
    consent, so it is a flag to set deliberately -- not a silent pass."""
    client, _company, headers = ctx
    board = await _board(client, headers)
    meeting = await _meeting(client, headers, board["entity_id"], days=3)

    short = await _move(client, headers, meeting["id"], "scheduled")
    assert short.status_code == 422, short.text
    assert "notice" in short.text.lower()

    await _ok(
        await client.patch(
            f"{API}/secretarial/meetings/{meeting['id']}", json={"shorter_notice": True}, headers=headers
        )
    )
    assert (await _ok(await _move(client, headers, meeting["id"], "scheduled")))["status"] == "scheduled"


async def test_moving_the_date_moves_the_statutory_clock_with_it(ctx):
    client, _company, headers = ctx
    board = await _board(client, headers)
    meeting = await _meeting(client, headers, board["entity_id"], days=14)
    before = meeting["notice_due_on"]

    moved = await _ok(
        await client.patch(
            f"{API}/secretarial/meetings/{meeting['id']}",
            json={"scheduled_at": _when(30)},
            headers=headers,
        )
    )
    assert moved["notice_due_on"] != before, "the notice deadline must follow the new date"
    panel = await _ok(await client.get(f"{API}/secretarial/meetings/{meeting['id']}/compliance", headers=headers))
    assert panel["notice"]["due_on"] == moved["notice_due_on"]


async def test_a_partners_meeting_belongs_to_an_llp_and_a_board_meeting_to_a_company(ctx):
    client, _company, headers = ctx
    board = await _board(client, headers)
    wrong = await client.post(
        f"{API}/secretarial/meetings",
        json={"entity_id": board["entity_id"], "meeting_type": "partners", "scheduled_at": _when(14)},
        headers=headers,
    )
    assert wrong.status_code == 422, wrong.text


# --- A resolution by circulation ---------------------------------------------------


async def _circular(client, headers, entity_id: str, *, title: str, text: str, rule="majority") -> dict:
    return await _ok(
        await client.post(
            f"{API}/secretarial/circulars",
            json={"entity_id": entity_id, "title": title, "resolution_text": text, "consent_rule": rule},
            headers=headers,
        ),
        201,
    )


async def _send(client, headers, circular_id: str, **extra):
    return await client.post(
        f"{API}/secretarial/circulars/{circular_id}/circulate", json=extra, headers=headers
    )


def _consent_tokens(tokens) -> dict[str, str]:
    return {t["person_id"]: t["token"] for t in tokens if t["purpose"] == "consent_respond"}


async def _vote(client, token: str, decision: str):
    return await client.post(f"{API}/portal/r/{token}/respond", json={"decision": decision})


async def test_a_circular_passes_the_moment_the_rule_is_met_then_is_ratified_and_certified(ctx, tokens):
    client, _company, headers = ctx
    await _publish_packs("certified-true-copy")
    board = await _board(client, headers)
    entity_id, people = board["entity_id"], board["people"]

    circular = await _circular(
        client,
        headers,
        entity_id,
        title="Approve opening of a current account",
        text="RESOLVED THAT a current account be opened with the Bank.",
    )
    assert circular["status"] == "draft"
    assert circular["eligibility_result"]["eligible"] is True
    assert circular["reference_no"].startswith("CR/")

    sent = await _ok(await _send(client, headers, circular["id"]))
    assert sent["status"] == "circulating"
    links = _consent_tokens(tokens)
    assert set(links) == set(people)

    # A director opens the link: the response moves pending -> viewed.
    assert (await _ok(await client.get(f"{API}/portal/r/{links[people[0]]}")))["status"] == "viewed"

    # Majority of three is two. One consent is not enough...
    assert (await _ok(await _vote(client, links[people[0]], "consented")))["circular_status"] == "circulating"
    mid = await _ok(await client.get(f"{API}/secretarial/circulars/{circular['id']}/tally", headers=headers))
    assert (mid["consented"], mid["needed"], mid["reached"]) == (1, 2, False)

    # ...the second one passes it at once, without waiting for the third or the clock.
    assert (await _ok(await _vote(client, links[people[1]], "consented")))["circular_status"] == "passed"
    late = await _vote(client, links[people[2]], "consented")
    assert late.status_code == 422, "a decided resolution takes no further votes"
    assert "no longer open" in late.text

    # --- ratification: put it on a board agenda so it is not forgotten -------------------
    ratified = await _ok(
        await client.post(f"{API}/secretarial/circulars/{circular['id']}/ratify", json={}, headers=headers)
    )
    assert ratified["circular"]["status"] == "ratified"
    assert ratified["created_meeting"] is True, "no meeting existed, so one is created"
    meeting_id = ratified["meeting_id"]
    again = await client.post(f"{API}/secretarial/circulars/{circular['id']}/ratify", json={}, headers=headers)
    assert again.status_code == 422, again.text

    agenda = await _ok(await client.get(f"{API}/secretarial/meetings/{meeting_id}/agenda", headers=headers))
    assert [a["source"] for a in agenda] == ["ratification"]

    # An agenda rewrite must not lose an item that was not typed by hand.
    rewritten = await _ok(
        await client.put(
            f"{API}/secretarial/meetings/{meeting_id}/agenda",
            json=[{"title": "Any other business"}],
            headers=headers,
        )
    )
    assert [a["source"] for a in rewritten] == ["ratification", "manual"]
    assert [a["seq"] for a in rewritten] == [1, 2]
    # ...and hand-typing an item cannot award itself the ratification badge.
    forged = await _ok(
        await client.put(
            f"{API}/secretarial/meetings/{meeting_id}/agenda",
            json=[{"title": "Sneaky", "source": "ratification"}],
            headers=headers,
        )
    )
    assert [a["source"] for a in forged] == ["ratification", "manual"]

    # --- a certified true copy, prefilled from the passed resolution ---------------------
    prefill = await _ok(
        await client.get(
            f"{API}/secretarial/ctcs/prefill",
            params={"passage_mode": "circular", "circular_id": circular["id"]},
            headers=headers,
        )
    )
    assert prefill["resolution_text"] == circular["resolution_text"]
    assert {s["name"] for s in prefill["available_signatories"]} == {"Director A", "Director B", "Director C"}

    ctc = await _ok(
        await client.post(
            f"{API}/secretarial/ctcs",
            json={
                "entity_id": entity_id,
                "passage_mode": "circular",
                "circular_id": circular["id"],
                "resolution_text": prefill["resolution_text"],
                "passed_on": prefill["passed_on"],
                "signatories": [{"name": "Director A", "designation": "Director", "din": "10000001"}],
                "issued_to": "The Bank",
            },
            headers=headers,
        ),
        201,
    )
    assert ctc["issuance_no"] == 1
    log = await _ok(await client.get(f"{API}/secretarial/ctcs", params={"entity_id": entity_id}, headers=headers))
    assert [c["id"] for c in log["items"]] == [ctc["id"]]


async def test_a_resolution_on_a_restricted_matter_is_blocked_until_a_professional_overrides_with_a_reason(ctx, tokens):
    """Rule 5: passing one of these by circulation produces a void resolution, and nobody
    notices until it matters -- so it is a block before the irreversible step."""
    client, _company, headers = ctx
    board = await _board(client, headers)
    entity_id = board["entity_id"]

    circular = await _circular(
        client,
        headers,
        entity_id,
        title="Approve the financial statements for FY 2025-26",
        text="RESOLVED THAT the financial statements and the Board's Report be approved.",
    )
    verdict = circular["eligibility_result"]
    assert verdict["eligible"] is False
    assert any("179" in m["reference"] or "Rule 5" in m["reference"] for m in verdict["blocked_matters"])

    blocked = await _send(client, headers, circular["id"])
    assert blocked.status_code == 422, blocked.text
    assert "void" in blocked.text
    assert not [t for t in tokens if t["purpose"] == "consent_respond"], "nothing went out"
    still = await _ok(await client.get(f"{API}/secretarial/circulars/{circular['id']}", headers=headers))
    assert still["status"] == "draft"

    no_reason = await _send(client, headers, circular["id"], override_rule5=True)
    assert no_reason.status_code == 422, no_reason.text
    assert "reason" in no_reason.text

    overridden = await _ok(
        await _send(
            client,
            headers,
            circular["id"],
            override_rule5=True,
            override_reason="Merely notes the statements already approved at the board meeting",
        )
    )
    assert overridden["status"] == "circulating"
    recorded = overridden["eligibility_result"]
    assert recorded["overridden"] is True
    assert "already approved" in recorded["override_reason"]
    assert recorded["override_note"], "the override is written into the record, attributably"


async def test_an_interested_director_is_excluded_from_the_denominator_not_just_asked_to_abstain(ctx, tokens):
    """s.184: a director interested in the contract does not vote. That changes how many
    consents the rule needs, so it has to be structural. Unanimity of the two who *can*
    vote passes a resolution that unanimity of three never would."""
    client, _company, headers = ctx
    board = await _board(client, headers)
    entity_id, people = board["entity_id"], board["people"]

    circular = await _circular(
        client,
        headers,
        entity_id,
        title="Approve a contract with a director's relative",
        text="RESOLVED THAT the contract with the supplier be entered into.",
        rule="unanimous",
    )
    await _ok(await _send(client, headers, circular["id"], interested_person_ids=[people[2]]))

    links = _consent_tokens(tokens)
    assert set(links) == {people[0], people[1]}, "an interested director is not asked to vote at all"

    tally = await _ok(await client.get(f"{API}/secretarial/circulars/{circular['id']}/tally", headers=headers))
    assert (tally["entitled"], tally["interested_excluded"], tally["needed"]) == (2, 1, 2)

    await _ok(await _vote(client, links[people[0]], "consented"))
    passed = await _ok(await _vote(client, links[people[1]], "consented"))
    assert passed["circular_status"] == "passed"


async def test_a_circular_fails_the_moment_it_cannot_succeed(ctx, tokens):
    """Waiting out the clock for a foregone conclusion helps nobody."""
    client, _company, headers = ctx
    board = await _board(client, headers)
    circular = await _circular(
        client, headers, board["entity_id"], title="Appoint a signatory", text="RESOLVED THAT a signatory be authorised."
    )
    await _ok(await _send(client, headers, circular["id"]))
    links = _consent_tokens(tokens)
    a, b, _c = board["people"]

    assert (await _ok(await _vote(client, links[a], "declined")))["circular_status"] == "circulating"
    failed = await _ok(await _vote(client, links[b], "declined"))
    assert failed["circular_status"] == "failed", "one director left, two consents needed: it cannot pass"

    unratifiable = await client.post(f"{API}/secretarial/circulars/{circular['id']}/ratify", json={}, headers=headers)
    assert unratifiable.status_code == 422, "only a passed resolution is ratified"
    uncertifiable = await client.get(
        f"{API}/secretarial/ctcs/prefill",
        params={"passage_mode": "circular", "circular_id": circular["id"]},
        headers=headers,
    )
    assert uncertifiable.status_code == 422, "only a passed resolution can be certified"


async def test_a_cast_vote_cannot_be_changed(ctx, tokens):
    """Changing a cast vote would make the audit trail a fiction."""
    client, _company, headers = ctx
    board = await _board(client, headers)
    circular = await _circular(
        client,
        headers,
        board["entity_id"],
        title="Authorise a bank mandate",
        text="RESOLVED THAT the bank mandate be updated.",
        rule="unanimous",
    )
    await _ok(await _send(client, headers, circular["id"]))
    token = _consent_tokens(tokens)[board["people"][0]]

    await _ok(await _vote(client, token, "consented"))
    flip = await _vote(client, token, "declined")
    assert flip.status_code == 422, flip.text
    assert "already been recorded" in flip.text

    rows = await _ok(await client.get(f"{API}/secretarial/circulars/{circular['id']}/responses", headers=headers))
    mine = next(r for r in rows if r["person_id"] == board["people"][0])
    assert mine["status"] == "consented"


async def test_the_deciding_vote_on_a_circular_with_a_deadline_is_recorded(ctx, tokens):
    """Regression. Settling a circular logs its tally, and the tally carries the deadline as a
    datetime -- which the audit log could not store, so the vote that decided any circular
    *with an expiry date* (which is nearly all of them) failed with a 500."""
    client, _company, headers = ctx
    board = await _board(client, headers)
    circular = await _circular(
        client, headers, board["entity_id"], title="Note a routine matter", text="RESOLVED THAT the matter be noted."
    )
    await _ok(await _send(client, headers, circular["id"], expires_at=_when(7)))
    links = _consent_tokens(tokens)
    a, b, _c = board["people"]

    await _ok(await _vote(client, links[a], "consented"))
    decided = await _ok(await _vote(client, links[b], "consented"))
    assert decided["circular_status"] == "passed"
    stored = await _ok(await client.get(f"{API}/secretarial/circulars/{circular['id']}", headers=headers))
    assert stored["status"] == "passed"


async def test_an_unanswered_circular_expires_and_is_not_left_hanging(ctx, tokens):
    client, _company, headers = ctx
    board = await _board(client, headers)
    circular = await _circular(
        client, headers, board["entity_id"], title="Note a routine matter", text="RESOLVED THAT the matter be noted."
    )
    await _ok(await _send(client, headers, circular["id"], expires_at=_when(-1)))

    refreshed = await _ok(await client.post(f"{API}/secretarial/circulars/{circular['id']}/refresh", headers=headers))
    assert refreshed["status"] == "expired"
    late = await _vote(client, _consent_tokens(tokens)[board["people"][0]], "consented")
    assert late.status_code == 422, late.text


async def test_the_nightly_sweep_expires_a_circular_whose_deadline_has_passed(ctx, tokens):  # noqa: ARG001
    """A resolution that quietly stays "circulating" forever is worse than one marked expired:
    somebody eventually acts on it believing it is still live. The sweep runs with no request
    and no tenant, so it has to discover tenants and scope itself -- which is what tests/rls
    checks by running this file against a database with real row-level security."""
    from app.jobs.secretarial_reminders import sweep_circular_expiry

    client, _company, headers = ctx
    # The sweep walks tenants that have opened the module; the first screen creates the row.
    assert (await client.get(f"{API}/secretarial/settings", headers=headers)).status_code == 200
    board = await _board(client, headers)
    lapsed = await _circular(
        client, headers, board["entity_id"], title="Note a routine matter", text="RESOLVED THAT the matter be noted."
    )
    live = await _circular(
        client, headers, board["entity_id"], title="Note another matter", text="RESOLVED THAT the other matter be noted."
    )
    await _ok(await _send(client, headers, lapsed["id"], expires_at=_when(-1)))
    await _ok(await _send(client, headers, live["id"], expires_at=_when(7)))

    assert await sweep_circular_expiry() == 1

    statuses = {
        c["id"]: c["status"]
        for c in (await _ok(await client.get(f"{API}/secretarial/circulars", headers=headers)))["items"]
    }
    assert statuses[lapsed["id"]] == "expired"
    assert statuses[live["id"]] == "circulating", "a circular still inside its deadline is left alone"
    assert await sweep_circular_expiry() == 0, "and a second run has nothing left to do"


async def test_a_circular_is_refused_for_an_llp(ctx):
    """Resolutions by circulation under s.175 are a company mechanism; an LLP follows its
    LLP Agreement."""
    client, _company, headers = ctx
    llp = await client.post(
        f"{API}/secretarial/entities",
        json={"entity_name": "Harbour Advisors LLP", "kind": "llp", "entity_class": "llp", "llpin": "AAB-1234"},
        headers=headers,
    )
    assert llp.status_code == 201, llp.text
    resp = await client.post(
        f"{API}/secretarial/circulars",
        json={"entity_id": llp.json()["id"], "title": "Anything", "resolution_text": "RESOLVED THAT anything."},
        headers=headers,
    )
    assert resp.status_code == 422, resp.text
