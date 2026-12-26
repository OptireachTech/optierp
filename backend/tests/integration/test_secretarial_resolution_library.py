"""Integration: the resolution and agenda library.

Pins the promises the library makes:

* a draft entry is listed as awaiting review and cannot be put on an agenda;
* a published entry fills its blanks, refuses a missing required one, and is refused where it does not
  fit the meeting or the class of company (s.180 for a private company);
* a general meeting's notice sets out each resolution under Ordinary or Special Business and annexes the
  s.102 statement, with a visible gap where a statement is missing; an EGM is all special business;
* an EGM uses its own template once published, and the AGM's until then;
* signed minutes raise MGT-14 for a library board resolution on the s.179(3) list in a public company,
  and not in a private one (s.117(3)(g), G.S.R. 464(E));
* rewriting the agenda keeps every field (kind, business, statement, library code, result);
* the notice states the meeting's date and time in Indian time, not the stored UTC instant.

Entries are published here under a loudly placeholder reviewer, as the other suites do: the tests check
the mechanism, not the wording, which a named CS signs off.
"""

import json
import pathlib
from datetime import UTC, date, datetime, timedelta

import pytest
import pytest_asyncio

from tests.integration.test_secretarial_compliance import API, _entity, _publish, _rule
from tests.integration.test_secretarial_event_filings import _all_items, _event_rows, _person_and_seat
from tests.integration.test_secretarial_governance import _publish_packs

pytestmark = pytest.mark.asyncio

LIBRARY = pathlib.Path(__file__).resolve().parents[2] / "data" / "seeds" / "secretarial_resolution_library.json"


@pytest_asyncio.fixture(autouse=True)
async def _schema(ctx):  # noqa: ARG001
    return None


async def _library(*codes: str, status: str = "published") -> None:
    from app.core.database import async_session_factory
    from app.models.secretarial import SecretarialContentPack

    catalogue = {p["code"]: p for p in json.loads(LIBRARY.read_text(encoding="utf-8"))}
    async with async_session_factory() as db:
        for code in codes:
            e = catalogue[code]
            published = status == "published"
            db.add(SecretarialContentPack(
                company_id=None, code=code, version=e["version"], title=e["title"], event_type=e["event_type"],
                applies_to_kinds=e["applies_to_kinds"], fragments=e["fragments"], variables=e["variables"],
                compliance_meta=e["compliance_meta"], source_ref=e["source_ref"], law_as_at=date.fromisoformat(e["law_as_at"]),
                review_status=status, is_system=True,
                reviewer_name="Test Reviewer (placeholder, NOT a real sign-off)" if published else None,
                reviewer_credential="ACS 00000" if published else None,
                reviewed_on=date(2026, 1, 1) if published else None,
                published_at=datetime.now(UTC) if published else None,
            ))
        await db.commit()


async def _meeting(client, headers, entity_id, kind):
    resp = await client.post(
        f"{API}/secretarial/meetings",
        json={"entity_id": entity_id, "meeting_type": kind, "venue": "Registered office",
              "scheduled_at": (datetime.now(UTC) + timedelta(days=40)).replace(microsecond=0).isoformat()},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


async def _insert(client, headers, mid, code, **values):
    return await client.post(f"{API}/secretarial/meetings/{mid}/agenda/library",
                             json={"pack_code": code, "values": values}, headers=headers)


def _texts(blocks):
    return [b.get("text", "") for b in blocks] + [i for b in blocks for i in b.get("items", [])]


async def test_a_draft_entry_is_listed_as_awaiting_review_and_cannot_be_used(ctx):
    client, _company, headers = ctx
    entity_id = await _entity(client, headers)
    await _library("lib-additional-director", status="draft")
    mid = await _meeting(client, headers, entity_id, "board")

    listing = (await client.get(f"{API}/secretarial/library", params={"meeting_type": "board"}, headers=headers)).json()
    assert listing["items"] == [] and listing["awaiting_review"] == 1

    refused = await _insert(client, headers, mid, "lib-additional-director", appointee_name="Ravi Menon",
                            appointee_din="10000021", appointment_date="1 January 2027")
    assert refused.status_code == 422 and "reviewed and published" in refused.text


async def test_a_published_entry_fills_its_blanks_and_refuses_what_does_not_fit(ctx):
    client, _company, headers = ctx
    entity_id = await _entity(client, headers)  # a private company
    await _library("lib-additional-director", "lib-gm-borrow-180", "lib-gm-increase-capital")
    board = await _meeting(client, headers, entity_id, "board")

    missing = await _insert(client, headers, board, "lib-additional-director", appointee_name="Ravi Menon")
    assert missing.status_code == 422 and "DIN" in missing.text and "With effect from" in missing.text

    added = await _insert(client, headers, board, "lib-additional-director", appointee_name="Ravi Menon",
                          appointee_din="10000021", appointment_date="1 January 2027")
    assert added.status_code == 200, added.text
    [item] = added.json()
    assert item["title"] == "Appointment of Ravi Menon as an Additional Director"
    assert item["source"] == "library" and item["pack_code"] == "lib-additional-director"
    assert item["resolution_kind"] == "board" and item["business"] is None
    assert "section 161(1)" in item["resolution_text"] and "(DIN: 10000021)" in item["resolution_text"]
    assert "DIR-12" in item["body"], "the note on agenda says what to file"

    # A members' resolution is not for a board meeting, and s.180 is not for a private company.
    wrong_meeting = await _insert(client, headers, board, "lib-gm-increase-capital")
    assert wrong_meeting.status_code == 422 and "not this meeting" in wrong_meeting.text
    egm = await _meeting(client, headers, entity_id, "egm")
    wrong_class = await _insert(client, headers, egm, "lib-gm-borrow-180", limit="50,00,00,000", purpose="expansion",
                                present_aggregate="12,00,00,000")
    assert wrong_class.status_code == 422 and "private companies" in wrong_class.text
    listing = (await client.get(f"{API}/secretarial/library", params={"meeting_type": "egm", "entity_id": entity_id},
                                headers=headers)).json()
    [s180] = [i for i in listing["items"] if i["code"] == "lib-gm-borrow-180"]
    assert "G.S.R. 464(E)" in s180["does_not_fit"]
    assert listing["items"][-1]["code"] == "lib-gm-borrow-180", "what does not fit is listed last"


async def test_a_general_meeting_notice_sets_out_the_resolutions_and_annexes_the_statement(ctx):
    client, _company, headers = ctx
    entity_id = await _entity(client, headers)
    await _publish_packs("agm")
    await _library("lib-gm-increase-capital", "lib-gm-alter-articles")
    mid = await _meeting(client, headers, entity_id, "egm")

    ok = await _insert(client, headers, mid, "lib-gm-increase-capital", old_capital="10,00,000", old_shares="1,00,000",
                       new_capital="50,00,000", new_shares="5,00,000", face_value="10", purpose="for the rights issue")
    assert ok.status_code == 200, ok.text
    assert "is not sufficient. The increase is needed for the rights issue." in ok.json()[0]["explanatory_statement"]
    ok = await _insert(client, headers, mid, "lib-gm-alter-articles", alteration="substituting article 12",
                       purpose="allow meetings by video conference", interested=", except Anita Rao as a member")
    assert ok.status_code == 200, ok.text
    agenda = ok.json()
    assert [a["business"] for a in agenda] == ["special", "special"], "everything at an EGM is special business"
    # The optional blank, filled, lands in the text; left empty, it disappears instead of showing [interested].
    assert "except Anita Rao" in agenda[1]["explanatory_statement"]
    assert "[interested]" not in agenda[0]["explanatory_statement"]

    # A hand-typed special resolution with no statement leaves a visible gap on the notice.
    rows = [{k: a[k] for k in ("title", "body", "resolution_text", "resolution_kind", "business",
                               "explanatory_statement", "source", "pack_code")} for a in agenda]
    rows.append({"title": "Change of name", "resolution_kind": "special", "resolution_text": "RESOLVED THAT the name be changed."})
    assert (await client.put(f"{API}/secretarial/meetings/{mid}/agenda", json=rows, headers=headers)).status_code == 200

    made = await client.post(f"{API}/secretarial/meetings/{mid}/generate-pack", json={"fragments": ["notice"]}, headers=headers)
    assert made.status_code in (200, 201), made.text
    doc_id = made.json()[0]["id"]
    blocks = (await client.get(f"{API}/secretarial/documents/{doc_id}", headers=headers)).json()["resolved_blocks"]
    text = _texts(blocks)
    assert "Notice of Annual General Meeting" in text, "until the EGM template is published, the AGM one is used"
    assert "Special Business" in text and "Ordinary Business" not in text
    assert text.count("To consider and, if thought fit, to pass, with or without modification(s), the following resolution as an Ordinary Resolution:") == 1
    assert text.count("To consider and, if thought fit, to pass, with or without modification(s), the following resolution as a Special Resolution:") == 2
    assert "Explanatory statement under section 102 of the Companies Act, 2013" in text
    statement_at = text.index("Explanatory statement under section 102 of the Companies Act, 2013")
    assert text.index("By order of the Board") < statement_at, "the statement is annexed after the notice"
    assert any(t.startswith("Item No. 3: Change of name") for t in text) and "[explanatory_statement]" in text

    # Once the EGM template is published, an EGM's notice says so.
    await _publish_packs("egm")
    again = await client.post(f"{API}/secretarial/meetings/{mid}/generate-pack", json={"fragments": ["notice"]}, headers=headers)
    blocks = (await client.get(f"{API}/secretarial/documents/{again.json()[0]['id']}", headers=headers)).json()["resolved_blocks"]
    assert "Notice of Extraordinary General Meeting" in _texts(blocks)


@pytest.mark.parametrize(("at", "says"), [
    ("2027-02-10T11:00:00+05:30", "10 February 2027 at 11:00 AM"),
    # 1:30 a.m. in India is still the previous day in UTC: the date must not slip back.
    ("2027-02-10T01:30:00+05:30", "10 February 2027 at 1:30 AM"),
])
async def test_the_notice_states_the_meeting_time_in_indian_time(ctx, at, says):
    client, _company, headers = ctx
    entity_id = await _entity(client, headers)
    await _publish_packs("agm")
    await _publish_packs("egm")
    await _library("lib-gm-increase-capital")
    resp = await client.post(f"{API}/secretarial/meetings",
                             json={"entity_id": entity_id, "meeting_type": "egm", "venue": "Registered office",
                                   "scheduled_at": at}, headers=headers)
    assert resp.status_code == 201, resp.text
    mid = resp.json()["id"]
    ok = await _insert(client, headers, mid, "lib-gm-increase-capital", old_capital="10,00,000", old_shares="1,00,000",
                       new_capital="50,00,000", new_shares="5,00,000", face_value="10", purpose="for the rights issue")
    assert ok.status_code == 200, ok.text

    made = await client.post(f"{API}/secretarial/meetings/{mid}/generate-pack", json={"fragments": ["notice"]}, headers=headers)
    assert made.status_code in (200, 201), made.text
    blocks = (await client.get(f"{API}/secretarial/documents/{made.json()[0]['id']}", headers=headers)).json()["resolved_blocks"]
    assert any(says in t for t in _texts(blocks)), [t for t in _texts(blocks) if "will be held" in t]


async def _sign_board_minutes(client, headers, entity_id, code, din_base, **values):
    persons = [await _person_and_seat(client, headers, entity_id, din=f"{din_base + i}", on="2020-04-01", name=f"Dir {din_base + i}")
               for i in range(3)]
    mid = await _meeting(client, headers, entity_id, "board")
    added = await _insert(client, headers, mid, code, **values)
    assert added.status_code == 200, added.text
    att = await client.put(f"{API}/secretarial/meetings/{mid}/attendance",
                           json=[{"person_id": p, "status": "present", "is_chairperson": i == 0} for i, (p, _s) in enumerate(persons)],
                           headers=headers)
    assert att.status_code == 200, att.text
    for target, extra in (("scheduled", {}), ("held", {"on_date": "2026-11-20"}), ("minutes_draft", {}), ("minutes_signed", {})):
        step = await client.post(f"{API}/secretarial/meetings/{mid}/transition", json={"target": target, **extra}, headers=headers)
        assert step.status_code == 200, step.text
    return _event_rows(await _all_items(client, headers, entity_id), "MGT-14")


BORROW = dict(lender="State Bank of India", amount="5,00,00,000", facility="a term loan", sanction_date="1 November 2026",
              authorised_person="the Managing Director")


async def test_signed_minutes_raise_mgt14_for_a_s179_board_resolution_in_a_public_company_only(ctx):
    client, company, headers = ctx
    await _publish(client, headers, await _rule(company["id"], "MGT-14", due=None, title="Filing of resolutions"))
    await _library("lib-borrow")

    public = await _entity(client, headers, name="Heron Industries Ltd", cin="U29100MH2016PLC500002", entity_class="public")
    [row] = await _sign_board_minutes(client, headers, public, "lib-borrow", 30000001, **BORROW)
    assert "s.117(3)(g)" in row["title"] and "Borrowing of Rs 5,00,00,000" in row["title"]
    assert row["due_on"] == "2026-12-20"

    private = await _entity(client, headers, name="Kite Tools Pvt Ltd", cin="U29100MH2016PTC500003")
    assert await _sign_board_minutes(client, headers, private, "lib-borrow", 30000011, **BORROW) == [], \
        "private companies are exempt from s.117(3)(g)"


async def test_rewriting_the_agenda_keeps_every_field(ctx):
    client, _company, headers = ctx
    entity_id = await _entity(client, headers)
    mid = await _meeting(client, headers, entity_id, "agm")
    rows = [{"title": "Adopt the accounts", "resolution_kind": "ordinary", "business": "ordinary", "resolution_text": "RESOLVED THAT...",
             "source": "library", "pack_code": "lib-gm-adopt-accounts", "is_passed": True},
            {"title": "Increase the capital", "resolution_kind": "ordinary", "business": "special",
             "explanatory_statement": "The capital is not enough.", "is_passed": False}]
    assert (await client.put(f"{API}/secretarial/meetings/{mid}/agenda", json=rows, headers=headers)).status_code == 200
    # "Add the usual items" rewrites the agenda: what was there must come back whole.
    assert (await client.post(f"{API}/secretarial/meetings/{mid}/suggest-agenda", json={}, headers=headers)).status_code == 200
    agenda = (await client.get(f"{API}/secretarial/meetings/{mid}/agenda", headers=headers)).json()
    kept = {a["title"]: a for a in agenda}
    first, second = kept["Adopt the accounts"], kept["Increase the capital"]
    assert (first["business"], first["pack_code"], first["source"], first["is_passed"]) == ("ordinary", "lib-gm-adopt-accounts", "library", True)
    assert (second["business"], second["explanatory_statement"], second["is_passed"]) == ("special", "The capital is not enough.", False)
    suggested = [a for a in agenda if a["source"] == "predefined"]
    assert suggested and all(a["business"] == "ordinary" for a in suggested)


async def test_a_circular_can_be_drafted_from_the_library_but_not_for_a_meeting_only_matter(ctx):
    """s.175 lets the Board pass a resolution by circulation, but not the s.179(3) list (borrowing, for one)."""
    client, _company, headers = ctx
    entity_id = await _entity(client, headers)
    await _library("lib-bank-account", "lib-borrow")

    ok = await client.post(f"{API}/secretarial/circulars/from-library", json={
        "entity_id": entity_id, "pack_code": "lib-bank-account",
        "values": {"account_type": "current", "bank_name": "HDFC Bank", "branch": "Baner, Pune",
                   "signatories": "any two directors", "mode_of_operation": "jointly"},
    }, headers=headers)
    assert ok.status_code == 201, ok.text
    body = ok.json()
    assert body["title"] == "Opening an account with HDFC Bank" and "HDFC Bank, Baner, Pune" in body["resolution_text"]

    refused = await client.post(f"{API}/secretarial/circulars/from-library", json={
        "entity_id": entity_id, "pack_code": "lib-borrow", "values": BORROW}, headers=headers)
    assert refused.status_code == 422 and "must be passed at a meeting of the Board" in refused.text
    assert "s.179(3)(d)" in refused.text
