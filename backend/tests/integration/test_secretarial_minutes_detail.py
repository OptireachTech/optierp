"""Integration: what the minutes record about each item (plan item 1.3).

* Each item's outcome: passed, not passed, noted, deferred or withdrawn. ``is_passed`` stays in step for a
  resolution, and a resolution that was never moved is neither quoted in the minutes nor sent to MGT-14.
* Interested directors per item (s.184(2)): who withdrew, and in a private company who took part after
  disclosure (G.S.R. 464(E)). The panel checks the quorum item by item (s.174(3); SS-1).
* Dissent and abstention, named in board minutes (s.118(4)(b)).
* Leave of absence, from the attendance sheet.

The wording is published under a placeholder reviewer, as the other suites do: these tests check the
mechanism; a named CS signs off the words.
"""

from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio

from tests.integration.test_secretarial_compliance import API, _entity, _publish, _rule
from tests.integration.test_secretarial_event_filings import _all_items, _event_rows, _person_and_seat
from tests.integration.test_secretarial_governance import _publish_packs
from tests.integration.test_secretarial_resolution_library import BORROW, _insert, _library, _texts

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture(autouse=True)
async def _schema(ctx):  # noqa: ARG001
    return None


async def _board(client, headers, entity_id, names, din_base):
    people = []
    for i, name in enumerate(names):
        pid, _seat = await _person_and_seat(client, headers, entity_id, din=str(din_base + i), on="2020-04-01", name=name)
        people.append(pid)
    resp = await client.post(
        f"{API}/secretarial/meetings",
        json={"entity_id": entity_id, "meeting_type": "board", "venue": "Registered office",
              "scheduled_at": (datetime.now(UTC) + timedelta(days=40)).replace(microsecond=0).isoformat()},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"], people


async def _attend(client, headers, mid, rows):
    resp = await client.put(f"{API}/secretarial/meetings/{mid}/attendance", json=rows, headers=headers)
    assert resp.status_code == 200, resp.text


async def _agenda(client, headers, mid, rows):
    return await client.put(f"{API}/secretarial/meetings/{mid}/agenda", json=rows, headers=headers)


async def _minutes_text(client, headers, mid):
    made = await client.post(f"{API}/secretarial/meetings/{mid}/generate-pack", json={"fragments": ["minutes_narration"]},
                             headers=headers)
    assert made.status_code in (200, 201), made.text
    doc = await client.get(f"{API}/secretarial/documents/{made.json()[0]['id']}", headers=headers)
    return _texts(doc.json()["resolved_blocks"])


CONTRACT = "RESOLVED THAT the Board approves the supply contract with Alpha Traders Pvt Ltd."


async def test_minutes_name_the_interested_the_dissenting_and_those_on_leave(ctx):
    client, _company, headers = ctx
    await _publish_packs("board-meeting")
    entity_id = await _entity(client, headers, name="Heron Industries Ltd", cin="U29100MH2016PLC500021", entity_class="public")
    mid, (asha, bina, chirag, dev) = await _board(
        client, headers, entity_id, ["Asha Rao", "Bina Shah", "Chirag Mehta", "Dev Kumar"], 40000001
    )
    await _attend(client, headers, mid, [
        {"person_id": asha, "status": "present", "is_chairperson": True},
        {"person_id": bina, "status": "present"},
        {"person_id": chirag, "status": "present"},
        {"person_id": dev, "status": "leave_of_absence"},
    ])
    resp = await _agenda(client, headers, mid, [
        {"title": "Supply contract with Alpha Traders", "resolution_text": CONTRACT, "resolution_kind": "board",
         "outcome": "passed",
         "interests": [{"person_id": bina, "withdrew": True, "nature": "holds 30% of Alpha Traders"}],
         "dissents": [{"person_id": chirag, "kind": "dissent"}]},
        {"title": "Disclosures of interest in MBP-1", "outcome": "noted"},
        {"title": "Term loan from State Bank of India", "resolution_text": "RESOLVED THAT the Company borrow Rs 5 crore.",
         "resolution_kind": "board", "outcome": "deferred"},
    ])
    assert resp.status_code == 200, resp.text
    agenda = resp.json()
    assert [a["outcome"] for a in agenda] == ["passed", "noted", "deferred"]
    assert [a["is_passed"] for a in agenda] == [True, None, None]
    assert agenda[0]["interests"] == [{"person_id": bina, "withdrew": True, "nature": "holds 30% of Alpha Traders"}]

    text = await _minutes_text(client, headers, mid)
    assert "Leave of absence was granted to Dev Kumar, who had sought it." in text
    interest = next(t for t in text if t.startswith("Bina Shah, being interested in this item"))
    assert "Nature of interest: Bina Shah: holds 30% of Alpha Traders." in interest
    assert text.index(interest) < text.index(CONTRACT), "the interested director left before the business"
    assert "Chirag Mehta dissented from the resolution." in text
    assert "The Board noted the same." in text
    assert "Consideration of this item was deferred." in text
    assert "RESOLVED THAT the Company borrow Rs 5 crore." not in text, "a deferred resolution was never moved"


async def test_a_private_company_may_let_an_interested_director_take_part(ctx):
    client, _company, headers = ctx
    await _publish_packs("board-meeting")
    entity_id = await _entity(client, headers, name="Kite Tools Pvt Ltd", cin="U29100MH2016PTC500022")
    mid, (asha, bina) = await _board(client, headers, entity_id, ["Asha Rao", "Bina Shah"], 40000011)
    await _attend(client, headers, mid, [{"person_id": asha, "status": "present", "is_chairperson": True},
                                        {"person_id": bina, "status": "present"}])
    resp = await _agenda(client, headers, mid, [
        {"title": "Lease from Bina Shah", "resolution_text": "RESOLVED THAT the lease be taken.", "resolution_kind": "board",
         "outcome": "passed", "interests": [{"person_id": bina, "withdrew": False}]},
    ])
    assert resp.status_code == 200, resp.text
    text = await _minutes_text(client, headers, mid)
    took_part = next(t for t in text if t.startswith("Bina Shah disclosed an interest"))
    assert "private company" in took_part and "G.S.R. 464(E)" in took_part

    panel = (await client.get(f"{API}/secretarial/meetings/{mid}/compliance", headers=headers)).json()
    [item] = panel["items"]
    assert item["counted_for_quorum"] == 2 and item["quorum_met"] is True and item["warnings"] == []


async def test_the_quorum_is_checked_item_by_item_in_a_public_company(ctx):
    """s.174(3): where the interested directors are two-thirds or more of the board, the quorum for the
    item is the directors present who are not interested, being not less than two."""
    client, _company, headers = ctx
    entity_id = await _entity(client, headers, name="Osprey Ltd", cin="U29100MH2016PLC500023", entity_class="public")
    mid, (asha, bina, chirag) = await _board(client, headers, entity_id, ["Asha Rao", "Bina Shah", "Chirag Mehta"], 40000021)
    await _attend(client, headers, mid, [{"person_id": p, "status": "present", "is_chairperson": p == asha} for p in (asha, bina, chirag)])
    resp = await _agenda(client, headers, mid, [
        {"title": "Contract with the promoters' firm", "resolution_text": CONTRACT, "resolution_kind": "board",
         "interests": [{"person_id": bina}, {"person_id": chirag}]},
        {"title": "Loan to a group company", "resolution_text": "RESOLVED THAT ...", "resolution_kind": "board",
         "interests": [{"person_id": chirag, "withdrew": False}]},
    ])
    assert resp.status_code == 200, resp.text

    panel = (await client.get(f"{API}/secretarial/meetings/{mid}/compliance", headers=headers)).json()
    first, second = panel["items"]
    assert first["quorum_required"] == 2 and first["counted_for_quorum"] == 1 and first["quorum_met"] is False
    assert "s.174(3)" in first["warnings"][0]
    assert second["quorum_met"] is True and "s.184(2)" in second["warnings"][0]


async def test_what_cannot_be_recorded_is_refused(ctx):
    client, _company, headers = ctx
    entity_id = await _entity(client, headers, name="Wren Pvt Ltd", cin="U29100MH2016PTC500024")
    mid, (asha, bina) = await _board(client, headers, entity_id, ["Asha Rao", "Bina Shah"], 40000031)
    outsider, _ = await _person_and_seat(client, headers, await _entity(client, headers, name="Other Pvt Ltd", cin="U29100MH2016PTC500025"),
                                         din="40000039", on="2020-04-01", name="Not On This Board")

    def item(**kw):
        return [{"title": "Item", "resolution_text": "RESOLVED THAT ...", "resolution_kind": "board", **kw}]

    cases = [
        (item(outcome="passed", interests=[{"person_id": bina}], dissents=[{"person_id": bina}]), "withdrew"),
        (item(outcome="noted", dissents=[{"person_id": asha}]), "passed"),
        (item(dissents=[{"person_id": asha, "kind": "abstain"}]), "before an abstention"),
        (item(outcome="passed", dissents=[{"person_id": outsider}]), "not a director"),
        (item(interests=[{"person_id": asha}, {"person_id": asha}]), "twice"),
    ]
    for rows, words in cases:
        resp = await _agenda(client, headers, mid, rows)
        assert resp.status_code == 422, (rows, resp.text)
        assert words in resp.text, (words, resp.text)

    agm = await client.post(
        f"{API}/secretarial/meetings",
        json={"entity_id": entity_id, "meeting_type": "agm", "venue": "Registered office",
              "scheduled_at": (datetime.now(UTC) + timedelta(days=40)).replace(microsecond=0).isoformat()},
        headers=headers,
    )
    resp = await _agenda(client, headers, agm.json()["id"], item(interests=[{"person_id": asha}]))
    assert resp.status_code == 422 and "general meeting" in resp.text


async def test_a_deferred_board_resolution_raises_no_mgt14_and_the_agenda_keeps_its_detail(ctx):
    client, company, headers = ctx
    await _publish(client, headers, await _rule(company["id"], "MGT-14", due=None, title="Filing of resolutions"))
    await _library("lib-borrow", "lib-approve-financial-statements")
    entity_id = await _entity(client, headers, name="Heron Two Ltd", cin="U29100MH2016PLC500026", entity_class="public")
    mid, people = await _board(client, headers, entity_id, ["Asha Rao", "Bina Shah", "Chirag Mehta"], 40000041)
    added = await _insert(client, headers, mid, "lib-borrow", **BORROW)
    assert added.status_code == 200, added.text
    rows = added.json()
    rows[0].update(outcome="deferred", interests=[{"person_id": people[1], "withdrew": True, "nature": None}])
    keep = ("title", "body", "resolution_text", "resolution_kind", "source", "pack_code", "outcome", "interests", "dissents")
    resp = await _agenda(client, headers, mid, [{k: r.get(k) for k in keep if r.get(k) is not None} for r in rows])
    assert resp.status_code == 200, resp.text

    # Adding a second library item rewrites the agenda; the first keeps its outcome and its interest.
    more = await _insert(client, headers, mid, "lib-approve-financial-statements",
                         year_end="31 March 2026", signatories="Asha Rao and Bina Shah")
    assert more.status_code == 200, more.text
    first = more.json()[0]
    assert first["outcome"] == "deferred" and first["interests"][0]["person_id"] == people[1]

    await _attend(client, headers, mid, [{"person_id": p, "status": "present", "is_chairperson": i == 0} for i, p in enumerate(people)])
    for target, extra in (("scheduled", {}), ("held", {"on_date": "2026-11-20"}), ("minutes_draft", {}), ("minutes_signed", {})):
        step = await client.post(f"{API}/secretarial/meetings/{mid}/transition", json={"target": target, **extra}, headers=headers)
        assert step.status_code == 200, step.text
    titles = [r["title"] for r in _event_rows(await _all_items(client, headers, entity_id), "MGT-14")]
    assert not [t for t in titles if "Borrowing" in t], "a borrowing resolution that was deferred was never passed"
    assert [t for t in titles if "financial statements" in t.lower()], "the item that was not deferred still raises MGT-14"
