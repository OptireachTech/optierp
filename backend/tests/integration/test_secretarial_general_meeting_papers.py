"""Integration: the papers of a general meeting (plan item 1.4) and the votes on its resolutions.

The AGM template version 3 (and EGM version 2) adds the proxy form (MGT-11, r.19(3)), an attendance slip,
a route map (SS-2), notes for remote e-voting (s.108, r.20) and for a meeting by video conference, the
scrutinizer's report and the voting results. The proxy form, report and results list the resolutions from
the one agenda, numbered as on the notice; the report, results and minutes read the votes recorded on
each resolution, and an outcome the votes contradict is refused (s.114).

Published under a placeholder reviewer: these tests check the mechanism, not the wording.
"""

from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio

from tests.integration.test_secretarial_compliance import API, _entity
from tests.integration.test_secretarial_governance import _publish_packs
from tests.integration.test_secretarial_resolution_library import _texts

pytestmark = pytest.mark.asyncio

PAPERS = ["proxy_form", "attendance_slip", "route_map", "evoting_notes", "vc_notes", "scrutinizer_report", "voting_results"]


@pytest_asyncio.fixture(autouse=True)
async def _schema(ctx):  # noqa: ARG001
    return None


async def _meeting(client, headers, entity_id, kind, when):
    resp = await client.post(
        f"{API}/secretarial/meetings",
        json={"entity_id": entity_id, "meeting_type": kind, "venue": "Hotel Residency, Nashik", "scheduled_at": when.isoformat()},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def _all(blocks):
    cells = [cell for b in blocks for row in b.get("rows", []) for cell in row]
    pairs = [v for b in blocks for pair in b.get("pairs", []) for v in pair]
    return _texts(blocks) + cells + pairs


def _rows(blocks):
    return [row for b in blocks if b.get("type") == "table" for row in b["rows"]]


async def _papers(client, headers, mid, fragments, **values):
    made = await client.post(f"{API}/secretarial/meetings/{mid}/generate-pack",
                             json={"fragments": fragments, "values": values}, headers=headers)
    assert made.status_code in (200, 201), made.text
    out = {}
    for doc in made.json():
        full = (await client.get(f"{API}/secretarial/documents/{doc['id']}", headers=headers)).json()
        out[full["fragment"]] = full["resolved_blocks"]
    return out


AGENDA = [
    {"title": "Adoption of the financial statements", "business": "ordinary", "resolution_kind": "ordinary",
     "resolution_text": "RESOLVED THAT the audited financial statements for the year ended 31 March 2026 be adopted."},
    {"title": "Alteration of the articles", "business": "special", "resolution_kind": "special",
     "resolution_text": "RESOLVED THAT the articles be altered as set out.", "explanatory_statement": "Material facts."},
    {"title": "Chairperson's address"},
]


async def test_the_agm_papers_render_from_the_agenda(ctx):
    client, _company, headers = ctx
    await _publish_packs("agm")
    entity_id = await _entity(client, headers, name="Heron Industries Ltd", cin="U29100MH2016PLC500031", entity_class="public")
    when = (datetime.now(UTC) + timedelta(days=30)).replace(hour=11, minute=0, second=0, microsecond=0)
    mid = await _meeting(client, headers, entity_id, "agm", when)
    assert (await client.put(f"{API}/secretarial/meetings/{mid}/agenda", json=AGENDA, headers=headers)).status_code == 200

    papers = await _papers(client, headers, mid, PAPERS, landmark="Opposite the City Mall", evoting_agency="NSDL (www.evoting.nsdl.com)",
                           cutoff_date="1 September 2026", scrutinizer_name="R. Iyer, Practising Company Secretary",
                           not_a_paper_value="ignored")
    assert set(papers) == set(PAPERS)

    proxy = _all(papers["proxy_form"])
    assert "Form No. MGT-11" in proxy and any("48 hours" in t for t in proxy)
    assert any("rule 19(3)" in t for t in proxy)
    assert [r[:2] for r in _rows(papers["proxy_form"])] == [
        ["1", "Adoption of the financial statements (ordinary resolution)"],
        ["2", "Alteration of the articles (special resolution)"],
    ], "numbered as on the notice; an item with no resolution is not voted on"

    route = _all(papers["route_map"])
    assert "Opposite the City Mall" in route and "[route_map]" in route, "the map itself is a visible gap"

    evoting = " ".join(_all(papers["evoting_notes"]))
    day_before = (when.date() - timedelta(days=1)).strftime("%d %B %Y")
    assert f"5:00 p.m. on {day_before}" in evoting, "r.20(4): remote e-voting closes at 5 p.m. the day before"
    assert "NSDL" in evoting and "1 September 2026" in evoting and "R. Iyer" in evoting
    assert "[mca_circular]" in " ".join(_all(papers["vc_notes"])), "name the circular that permits a VC meeting"

    results = _rows(papers["voting_results"])
    assert [r[7] for r in results] == ["Not recorded", "Not recorded"]


async def test_votes_decide_the_result_and_reach_the_report_and_the_minutes(ctx):
    client, _company, headers = ctx
    await _publish_packs("agm")
    entity_id = await _entity(client, headers, name="Osprey Ltd", cin="U29100MH2016PLC500032", entity_class="public")
    mid = await _meeting(client, headers, entity_id, "agm", (datetime.now(UTC) + timedelta(days=30)).replace(microsecond=0))

    agenda = [dict(a) for a in AGENDA]
    agenda[0]["votes"] = {"method": "e_voting_and_poll", "votes_for": 900, "votes_against": 100}
    # A special resolution needs three times as many votes for as against (s.114(2)(c)): 700 is not 3 x 300.
    agenda[1]["votes"] = {"method": "e_voting_and_poll", "votes_for": 700, "votes_against": 300, "invalid": 5}
    resp = await client.put(f"{API}/secretarial/meetings/{mid}/agenda", json=agenda, headers=headers)
    assert resp.status_code == 200, resp.text
    assert [(a["outcome"], a["is_passed"]) for a in resp.json()] == [("passed", True), ("not_passed", False), (None, None)]

    papers = await _papers(client, headers, mid, ["scrutinizer_report", "voting_results", "minutes_narration"])
    report = _rows(papers["scrutinizer_report"])
    assert report[0][3:] == ["remote e-voting and voting at the meeting", "900", "100", "0", "Passed"]
    assert report[1][4:] == ["700", "300", "5", "Not passed"]
    minutes = _texts(papers["minutes_narration"])
    assert "On remote e-voting and voting at the meeting, 900 votes were cast for the resolution and 100 against." in minutes
    assert "The resolution was not passed." in minutes

    # An outcome the votes contradict is refused, with the majority it needed.
    agenda[1]["outcome"] = "passed"
    refused = await client.put(f"{API}/secretarial/meetings/{mid}/agenda", json=agenda, headers=headers)
    assert refused.status_code == 422 and "three times" in refused.text and "s.114(2)(c)" in refused.text

    # 900 for and 300 against carries a special resolution.
    agenda[1]["votes"] = {"method": "poll", "votes_for": 900, "votes_against": 300}
    ok = await client.put(f"{API}/secretarial/meetings/{mid}/agenda", json=agenda, headers=headers)
    assert ok.status_code == 200 and ok.json()[1]["outcome"] == "passed"


async def test_board_meetings_take_no_votes_and_have_no_proxy_form(ctx):
    client, _company, headers = ctx
    await _publish_packs("board-meeting")
    entity_id = await _entity(client, headers, name="Wren Pvt Ltd", cin="U29100MH2016PTC500033")
    mid = await _meeting(client, headers, entity_id, "board", (datetime.now(UTC) + timedelta(days=30)).replace(microsecond=0))
    refused = await client.put(
        f"{API}/secretarial/meetings/{mid}/agenda",
        json=[{"title": "Borrowing", "resolution_kind": "board", "resolution_text": "RESOLVED THAT ...",
               "votes": {"method": "show_of_hands", "votes_for": 3, "votes_against": 0}}],
        headers=headers,
    )
    assert refused.status_code == 422 and "general meeting" in refused.text
    assert (await client.put(f"{API}/secretarial/meetings/{mid}/agenda", json=[{"title": "Borrowing"}], headers=headers)).status_code == 200
    resp = await client.post(f"{API}/secretarial/meetings/{mid}/generate-pack", json={"fragments": ["proxy_form"]}, headers=headers)
    assert resp.status_code == 422 and "proxy_form" in resp.text
