"""MGT-14 for the special resolution behind a capital event.

Every special resolution is filed in MGT-14 within thirty days of its passing (s.117(1), s.117(3)(a)).
A preferential allotment (s.62(1)(c)), a private placement (rule 14(1) of the Prospectus and Allotment
Rules), an ESOP scheme (s.62(1)(b), rule 12(1)) and a buy-back above ten per cent (s.68(2)(b)) each rest
on one. A private company may approve an ESOP scheme by ordinary resolution (G.S.R. 464(E)), which is not
filed; a buy-back within ten per cent is the board's (the proviso to s.68(2)(b)).

Signing the general meeting's minutes also puts each special resolution on the calendar as an MGT-14 row.
The filing the capital event prepares is linked to that row, whichever comes first, so recording it as
filed closes the row and leaves no twin.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
import pytest_asyncio

from tests.integration.test_secretarial_compliance import API, _entity, _publish, _rule
from tests.integration.test_secretarial_event_filings import _all_items, _event_rows, _person_and_seat

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture(autouse=True)
async def _schema(ctx):  # noqa: ARG001
    return None


async def _egm(client, headers, entity_id: str, agenda: list[dict], *, held_on: str = "2026-05-10", sign: bool) -> str:
    """A general meeting with this agenda, held on ``held_on``, its minutes signed if ``sign``."""
    resp = await client.post(
        f"{API}/secretarial/meetings",
        json={
            "entity_id": entity_id,
            "meeting_type": "egm",
            "scheduled_at": (datetime.now(UTC) + timedelta(days=40)).replace(microsecond=0).isoformat(),
            "venue": "Registered office",
        },
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    mid = resp.json()["id"]
    resp = await client.put(f"{API}/secretarial/meetings/{mid}/agenda", json=agenda, headers=headers)
    assert resp.status_code == 200, resp.text
    for target, extra in (("scheduled", {}), ("held", {"on_date": held_on}), ("minutes_draft", {})):
        resp = await client.post(f"{API}/secretarial/meetings/{mid}/transition", json={"target": target, **extra}, headers=headers)
        assert resp.status_code == 200, resp.text
    if sign:
        await _sign(client, headers, mid)
    return mid


async def _sign(client, headers, meeting_id: str) -> None:
    resp = await client.post(
        f"{API}/secretarial/meetings/{meeting_id}/transition", json={"target": "minutes_signed"}, headers=headers
    )
    assert resp.status_code == 200, resp.text


async def _event(company, entity_id: str, event_type: str, title: str, *, general_meeting_id: str | None,
                 board_meeting_id: str | None = None) -> str:
    from app.core.database import async_session_factory, set_company_context
    from app.models.secretarial import SecretarialCapitalEvent

    async with async_session_factory() as db:
        await set_company_context(db, company["id"])
        event = SecretarialCapitalEvent(
            company_id=uuid.UUID(company["id"]), entity_id=uuid.UUID(entity_id), event_type=event_type,
            title=title, share_class="Equity", face_value=Decimal("10"), price_per_share=Decimal("50"),
            shares_offered=Decimal("4000"), status="draft",
            general_meeting_id=uuid.UUID(general_meeting_id) if general_meeting_id else None,
            board_meeting_id=uuid.UUID(board_meeting_id) if board_meeting_id else None,
            allottees=[{"name": "Seed Fund LLP", "shares": "4000", "amount": "200000"}],
        )
        db.add(event)
        await db.commit()
        return str(event.id)


async def _board(company, entity_id: str) -> str:
    from app.core.database import async_session_factory, set_company_context
    from app.models.secretarial import SecretarialMeeting

    async with async_session_factory() as db:
        await set_company_context(db, company["id"])
        at = datetime(2026, 4, 20, 5, 30, tzinfo=UTC)
        board = SecretarialMeeting(
            company_id=uuid.UUID(company["id"]), entity_id=uuid.UUID(entity_id), meeting_type="board",
            title="Board meeting", fy="2026-27", scheduled_at=at, held_at=at, status="held",
        )
        db.add(board)
        await db.commit()
        return str(board.id)


async def _approve(client, headers, event_id: str) -> None:
    resp = await client.post(f"{API}/secretarial/capital/events/{event_id}/approve", json={}, headers=headers)
    assert resp.status_code == 200, resp.text


async def _allot(client, headers, event_id: str, on: str = "2026-07-20") -> None:
    resp = await client.post(f"{API}/secretarial/capital/events/{event_id}/allot", json={"allotted_on": on}, headers=headers)
    assert resp.status_code == 200, resp.text


async def _filings(client, headers, entity_id: str, event_id: str | None = None, form: str = "MGT-14") -> list[dict]:
    resp = await client.get(f"{API}/secretarial/filings", params={"entity_id": entity_id}, headers=headers)
    assert resp.status_code == 200, resp.text
    return [
        f for f in resp.json()["items"]
        if f["form_code"] == form and (event_id is None or f["capital_event_id"] == event_id)
    ]


async def _mgt14_rows(client, headers, entity_id: str) -> list[dict]:
    return _event_rows(await _all_items(client, headers, entity_id), "MGT-14")


async def _setup(client, headers, company, **entity) -> str:
    entity_id = await _entity(client, headers, **entity)
    await _publish(client, headers, await _rule(company["id"], "MGT-14", due=None, title="Filing of resolutions"))
    for i in range(3):
        await _person_and_seat(client, headers, entity_id, din=f"3000000{i + 1}", on="2020-04-01", name=f"Dir {i}")
    return entity_id


async def test_a_preferential_issues_mgt14_is_linked_to_the_minutes_row_and_filing_it_closes_that_row(ctx):
    """Approved after the meeting but before its minutes are signed: the filing is prepared first, and
    signing links it to the calendar row raised for its own resolution, not to the meeting's other one."""
    client, company, headers = ctx
    entity_id = await _setup(client, headers, company)
    egm = await _egm(client, headers, entity_id, [
        {"title": "Alter the articles of association", "resolution_kind": "special", "resolution_text": "RESOLVED THAT the articles..."},
        {"title": "Preferential issue of 4,000 equity shares to Seed Fund LLP", "resolution_kind": "special",
         "resolution_text": "RESOLVED THAT pursuant to section 62(1)(c)..."},
        {"title": "Appoint the statutory auditor", "resolution_kind": "ordinary"},
    ], sign=False)
    event_id = await _event(company, entity_id, "preferential_allotment", "Preferential issue to Seed Fund", general_meeting_id=egm)

    await _approve(client, headers, event_id)
    [filing] = await _filings(client, headers, entity_id, event_id)
    assert filing["due_on"] == "2026-06-09" and filing["compliance_item_id"] is None, filing  # 10 May + 30
    assert "item 2 (Preferential issue" in filing["notes"] and "signing the minutes links" in filing["notes"]

    await _sign(client, headers, egm)
    rows = {r["title"]: r for r in await _mgt14_rows(client, headers, entity_id)}
    assert len(rows) == 2, rows  # one per special resolution
    [pref_row] = [r for t, r in rows.items() if "Preferential" in t]
    [articles_row] = [r for t, r in rows.items() if "articles" in t]
    [filing] = await _filings(client, headers, entity_id, event_id)
    assert filing["compliance_item_id"] == pref_row["id"], (filing, pref_row)
    assert pref_row["due_on"] == filing["due_on"] == "2026-06-09"
    assert "Linked to the calendar row" in filing["notes"]

    resp = await client.patch(
        f"{API}/secretarial/filings/{filing['id']}",
        json={"status": "filed", "srn": "AB1234567", "filed_on": "2026-06-01"},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    rows = {r["id"]: r for r in await _mgt14_rows(client, headers, entity_id)}
    assert rows[pref_row["id"]]["status"] == "filed"
    assert rows[articles_row["id"]]["status"] != "filed", "the other special resolution still has to be filed"

    await _allot(client, headers, event_id)
    assert len(await _filings(client, headers, entity_id, event_id)) == 1, "the allotment raises no second MGT-14"


async def test_a_private_placement_approved_after_its_minutes_are_signed_is_prepared_already_linked(ctx):
    client, company, headers = ctx
    entity_id = await _setup(client, headers, company)
    egm = await _egm(client, headers, entity_id, [
        {"title": "Offer of equity shares on a private placement basis", "resolution_kind": "special",
         "resolution_text": "RESOLVED THAT pursuant to sections 42 and 62(1)(c)..."},
    ], held_on="2026-06-02", sign=True)
    [row] = await _mgt14_rows(client, headers, entity_id)
    event_id = await _event(company, entity_id, "private_placement", "Private placement to Seed Fund", general_meeting_id=egm)

    await _approve(client, headers, event_id)
    [filing] = await _filings(client, headers, entity_id, event_id)
    assert filing["compliance_item_id"] == row["id"] and filing["due_on"] == "2026-07-02" == row["due_on"], filing
    assert "rule 14(1)" in filing["notes"]

    await _allot(client, headers, event_id)
    assert len(await _filings(client, headers, entity_id, event_id)) == 1
    [pas3] = await _filings(client, headers, entity_id, event_id, form="PAS-3")
    assert pas3["due_on"] == "2026-08-04"  # fifteen days from the allotment, s.42(8)


async def test_a_private_placement_allotted_with_no_meeting_linked_asks_for_it_and_takes_its_date_when_linked(ctx):
    """No general meeting at approval: nothing yet. The allotment prepares it with no due date. Linking
    the meeting and signing its minutes then dates it and links the row."""
    client, company, headers = ctx
    entity_id = await _setup(client, headers, company)
    board = await _board(company, entity_id)
    event_id = await _event(company, entity_id, "private_placement", "Private placement, meeting not linked",
                            general_meeting_id=None, board_meeting_id=board)
    await _approve(client, headers, event_id)
    assert await _filings(client, headers, entity_id, event_id) == []
    await _allot(client, headers, event_id)
    [filing] = await _filings(client, headers, entity_id, event_id)
    assert filing["due_on"] is None and "link the meeting" in filing["notes"], filing

    egm = await _egm(client, headers, entity_id, [
        {"title": "Private placement of equity shares", "resolution_kind": "special", "resolution_text": "RESOLVED THAT..."},
    ], held_on="2026-06-02", sign=False)
    from app.core.database import async_session_factory, set_company_context
    from app.models.secretarial import SecretarialCapitalEvent

    async with async_session_factory() as db:  # an allotted event is closed to editing; the record is fixed by hand
        await set_company_context(db, company["id"])
        event = await db.get(SecretarialCapitalEvent, uuid.UUID(event_id))
        event.general_meeting_id = uuid.UUID(egm)
        await db.commit()
    await _sign(client, headers, egm)
    [row] = await _mgt14_rows(client, headers, entity_id)
    [filing] = await _filings(client, headers, entity_id, event_id)
    assert filing["due_on"] == "2026-07-02" and filing["compliance_item_id"] == row["id"], filing


async def test_an_esop_scheme_is_filed_once_and_only_as_a_special_resolution(ctx):
    """A public company's scheme: MGT-14 once for the meeting, however many grants rest on it. A private
    company's scheme passed as an ordinary resolution: none, and the meeting's unrelated special resolution
    is not taken for it."""
    client, company, headers = ctx
    public = await _setup(client, headers, company, name="Kestrel Systems Ltd", cin="U29100MH2016PLC500002",
                          entity_class="public")
    egm = await _egm(client, headers, public, [
        {"title": "Approve the Employee Stock Option Scheme 2026", "resolution_kind": "special",
         "resolution_text": "RESOLVED THAT pursuant to section 62(1)(b)..."},
    ], sign=False)
    first = await _event(company, public, "esop_grant", "ESOP 2026 - first grant", general_meeting_id=egm)
    second = await _event(company, public, "esop_grant", "ESOP 2026 - second grant", general_meeting_id=egm)
    await _approve(client, headers, first)
    await _approve(client, headers, second)
    filings = await _filings(client, headers, public)
    assert [f["capital_event_id"] for f in filings] == [first], filings
    assert filings[0]["due_on"] == "2026-06-09" and "s.62(1)(b)" in filings[0]["notes"]
    await _sign(client, headers, egm)
    [row] = await _mgt14_rows(client, headers, public)
    [filing] = await _filings(client, headers, public)
    assert filing["compliance_item_id"] == row["id"]

    private = await _entity(client, headers, name="Kestrel Labs Pvt Ltd", cin="U29100MH2016PTC500003")
    egm = await _egm(client, headers, private, [
        {"title": "Alter the articles of association", "resolution_kind": "special", "resolution_text": "RESOLVED THAT..."},
        {"title": "Approve the ESOP 2026 scheme", "resolution_kind": "ordinary", "resolution_text": "RESOLVED THAT..."},
    ], sign=True)
    grant = await _event(company, private, "esop_grant", "ESOP 2026 - grant", general_meeting_id=egm)
    await _approve(client, headers, grant)
    assert await _filings(client, headers, private, grant) == []


async def test_a_buyback_files_mgt14_only_when_the_members_passed_it(ctx):
    client, company, headers = ctx
    entity_id = await _setup(client, headers, company)
    board = await _board(company, entity_id)
    by_board = await _event(company, entity_id, "buyback", "Buy-back within ten per cent",
                            general_meeting_id=None, board_meeting_id=board)
    await _approve(client, headers, by_board)
    assert await _filings(client, headers, entity_id, by_board) == []
    assert {f["form_code"] for f in await _filings(client, headers, entity_id, by_board, form="SH-9")} == {"SH-9"}

    egm = await _egm(client, headers, entity_id, [
        {"title": "Buy-back of equity shares", "resolution_kind": "special", "resolution_text": "RESOLVED THAT pursuant to section 68..."},
    ], sign=False)
    by_members = await _event(company, entity_id, "buyback", "Buy-back above ten per cent",
                              general_meeting_id=egm, board_meeting_id=board)
    await _approve(client, headers, by_members)
    [filing] = await _filings(client, headers, entity_id, by_members)
    assert filing["due_on"] == "2026-06-09" and "s.68(2)(b)" in filing["notes"]


async def test_an_event_is_linked_only_to_its_own_companys_meetings_of_the_right_kind(ctx):
    """The general meeting's date is what MGT-14 counts from, so a board meeting, or another company's
    meeting, cannot stand in for it."""
    client, company, headers = ctx
    entity_id = await _setup(client, headers, company)
    other = await _entity(client, headers, name="Kestrel Labs Pvt Ltd", cin="U29100MH2016PTC500003")
    board = await _board(company, entity_id)
    egm = await _egm(client, headers, entity_id, [
        {"title": "Preferential issue of equity shares", "resolution_kind": "special", "resolution_text": "RESOLVED THAT..."},
    ], sign=False)
    others_egm = await _egm(client, headers, other, [
        {"title": "Preferential issue of equity shares", "resolution_kind": "special", "resolution_text": "RESOLVED THAT..."},
    ], sign=False)
    body = {"entity_id": entity_id, "event_type": "preferential_allotment", "title": "Preferential issue", "share_class": "Equity"}

    resp = await client.post(f"{API}/secretarial/capital/events", json={**body, "general_meeting_id": board}, headers=headers)
    assert resp.status_code == 422 and "AGM or EGM" in resp.text, resp.text
    resp = await client.post(f"{API}/secretarial/capital/events", json={**body, "general_meeting_id": others_egm}, headers=headers)
    assert resp.status_code == 422 and "not one of this company's" in resp.text, resp.text
    resp = await client.post(f"{API}/secretarial/capital/events", json={**body, "board_meeting_id": egm}, headers=headers)
    assert resp.status_code == 422 and "board or committee" in resp.text, resp.text

    resp = await client.post(
        f"{API}/secretarial/capital/events", json={**body, "board_meeting_id": board, "general_meeting_id": egm}, headers=headers
    )
    assert resp.status_code == 201, resp.text
    event_id = resp.json()["id"]
    resp = await client.patch(f"{API}/secretarial/capital/events/{event_id}", json={"general_meeting_id": others_egm}, headers=headers)
    assert resp.status_code == 422, resp.text
    await _approve(client, headers, event_id)
    [filing] = await _filings(client, headers, entity_id, event_id)
    assert filing["due_on"] == "2026-06-09"


async def test_the_tables_say_which_events_rest_on_a_special_resolution():
    from app.services.secretarial.capital import _ALLOTMENT_FILINGS, _SPECIAL_RESOLUTION_EVENTS

    assert set(_SPECIAL_RESOLUTION_EVENTS) == {"preferential_allotment", "private_placement", "esop_grant", "buyback"}
    # The exercise rests on the scheme's resolution; a rights or bonus issue on the board's.
    assert not {"esop_exercise", "right_issue", "bonus_issue"} & set(_SPECIAL_RESOLUTION_EVENTS)
    assert "MGT-14" not in {f for forms in _ALLOTMENT_FILINGS.values() for f in forms}
