"""Integration: event-driven filings, real AGM dates, the filing lifecycle and the filing pack.

Each test pins a refusal or a guarantee that used to be a documented gap:

* an appointment, an office move, a charge or an auditor now puts its filing on the calendar;
* an AGM that was held changes the AOC-4 / MGT-7 dates instead of leaving them on the last day;
* a filing the Registrar rejected reopens the row it had closed, and the same SRN cannot be recorded twice;
* the filing pack says what is still missing instead of looking complete.

Rules are published through the review endpoint, as in the compliance suite, so the publish gate is
part of what is tested.
"""

from datetime import date, datetime, timedelta, UTC

import pytest
import pytest_asyncio

from tests.integration.test_secretarial_compliance import (
    API,
    _entity,
    _generate,
    _items,
    _publish,
    _rule,
)

pytestmark = pytest.mark.asyncio

FY = "2025-26"


@pytest_asyncio.fixture(autouse=True)
async def _schema(ctx):  # noqa: ARG001
    return None


async def _person_and_seat(client, headers, entity_id, *, din="10000001", on="2026-07-15", name="Meera Nair"):
    person = await client.post(
        f"{API}/secretarial/persons", json={"full_name": name, "din": din}, headers=headers
    )
    assert person.status_code == 201, person.text
    seat = await client.post(
        f"{API}/secretarial/appointments",
        json={
            "entity_id": entity_id,
            "person_id": person.json()["id"],
            "role_type": "director",
            "appointed_on": on,
        },
        headers=headers,
    )
    assert seat.status_code == 201, seat.text
    return person.json()["id"], seat.json()["id"]


def _event_rows(rows: list[dict], code: str) -> list[dict]:
    return [r for r in rows if r["rule_code"].split(":")[0] == code]


async def _all_items(client, headers, entity_id):
    resp = await client.get(
        f"{API}/secretarial/compliance/items",
        params={"entity_id": entity_id, "page_size": 200},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["items"]


# --- Event-driven filings ---------------------------------------------------------


async def test_appointing_and_removing_a_director_puts_dir12_on_the_calendar(ctx):
    client, company, headers = ctx
    entity_id = await _entity(client, headers)
    await _publish(client, headers, await _rule(company["id"], "DIR-12", due=None, title="Particulars of directors"))

    person_id, seat_id = await _person_and_seat(client, headers, entity_id, on="2026-07-15")
    [row] = _event_rows(await _all_items(client, headers, entity_id), "DIR-12")
    assert row["due_on"] == "2026-08-14", "thirty days from the appointment"
    assert "Meera Nair appointed as director" in row["title"]

    ended = await client.post(
        f"{API}/secretarial/appointments/{seat_id}/cease",
        json={"ceased_on": "2026-10-01", "cessation_reason": "resigned"},
        headers=headers,
    )
    assert ended.status_code == 200, ended.text
    rows = _event_rows(await _all_items(client, headers, entity_id), "DIR-12")
    assert sorted(r["due_on"] for r in rows) == ["2026-08-14", "2026-10-31"], "one row per event"
    assert person_id


async def test_an_unpublished_event_rule_raises_nothing_and_says_why_when_asked(ctx):
    client, company, headers = ctx
    entity_id = await _entity(client, headers)
    await _rule(company["id"], "DIR-12", due=None)  # left as a draft

    await _person_and_seat(client, headers, entity_id)
    assert _event_rows(await _all_items(client, headers, entity_id), "DIR-12") == []

    refused = await client.post(
        f"{API}/secretarial/compliance/event-items",
        json={"entity_id": entity_id, "rule_code": "DIR-12", "event_on": "2026-07-15"},
        headers=headers,
    )
    assert refused.status_code == 422, refused.text
    assert "has not been reviewed and published" in refused.text


async def test_a_manual_event_item_is_idempotent_per_event(ctx):
    client, company, headers = ctx
    entity_id = await _entity(client, headers)
    await _publish(client, headers, await _rule(company["id"], "MGT-14", due=None, title="Filing of resolutions"))

    body = {"entity_id": entity_id, "rule_code": "MGT-14", "event_on": "2026-06-01", "detail": "Special resolution"}
    first = await client.post(f"{API}/secretarial/compliance/event-items", json=body, headers=headers)
    assert first.status_code == 201, first.text
    assert first.json()["due_on"] == "2026-07-01"
    # A second request for the same event finds the first rather than adding a duplicate.
    again = await client.post(f"{API}/secretarial/compliance/event-items", json=body, headers=headers)
    assert again.status_code == 201, again.text
    assert again.json()["id"] == first.json()["id"]
    # A different event is a different row.
    other = await client.post(
        f"{API}/secretarial/compliance/event-items", json={**body, "event_on": "2026-09-01"}, headers=headers
    )
    assert other.json()["id"] != first.json()["id"]


async def test_a_charge_and_its_satisfaction_raise_chg1_and_chg4(ctx):
    client, company, headers = ctx
    entity_id = await _entity(client, headers)
    await _publish(client, headers, await _rule(company["id"], "CHG-1", due=None))
    await _publish(client, headers, await _rule(company["id"], "CHG-4", due=None))

    made = await client.post(
        f"{API}/secretarial/registers/charges",
        json={"entity_id": entity_id, "holder_name": "State Bank", "created_on": "2026-05-01"},
        headers=headers,
    )
    assert made.status_code == 201, made.text
    rows = await _all_items(client, headers, entity_id)
    assert [r["due_on"] for r in _event_rows(rows, "CHG-1")] == ["2026-05-31"]
    assert _event_rows(rows, "CHG-4") == []

    satisfied = await client.patch(
        f"{API}/secretarial/registers/charges/{made.json()['id']}",
        json={"satisfied_on": "2026-11-10", "status": "satisfied"},
        headers=headers,
    )
    assert satisfied.status_code == 200, satisfied.text
    rows = await _all_items(client, headers, entity_id)
    assert [r["due_on"] for r in _event_rows(rows, "CHG-4")] == ["2026-12-10"]
    assert len(_event_rows(rows, "CHG-1")) == 1, "editing the charge does not raise CHG-1 again"


async def test_the_yearly_sweep_leaves_event_rules_alone(ctx):
    """ADT-1 used to be added every year and waived in most. It follows an appointment now."""
    client, company, headers = ctx
    entity_id = await _entity(client, headers)
    await _publish(client, headers, await _rule(company["id"], "ADT-1", due={"anchor": "agm_due", "offset_days": 15}))
    result = await _generate(client, headers, entity_id)
    assert result["items_created"] == 0


# --- The real AGM date ------------------------------------------------------------


async def test_an_agm_that_was_held_moves_the_agm_linked_deadlines(ctx):
    client, company, headers = ctx
    entity_id = await _entity(client, headers)
    await _publish(client, headers, await _rule(company["id"], "T-AOC4", due={"anchor": "agm_due", "offset_days": 30}, title="AOC-4"))

    await _generate(client, headers, entity_id)
    [before] = await _items(client, headers, entity_id)
    assert before["due_on"] == "2026-10-30", "assumes the AGM is held on its last day, 30 Sep 2026"

    people = []
    for i in range(3):
        people.append(await _person_and_seat(client, headers, entity_id, din=f"1000000{i + 1}", on="2020-04-01", name=f"Director {i}"))
    meeting = await client.post(
        f"{API}/secretarial/meetings",
        json={
            "entity_id": entity_id,
            "meeting_type": "agm",
            "scheduled_at": (datetime.now(UTC) + timedelta(days=60)).replace(microsecond=0).isoformat(),
            "venue": "Registered office",
        },
        headers=headers,
    )
    assert meeting.status_code == 201, meeting.text
    mid = meeting.json()["id"]
    for target, extra in (("scheduled", {}), ("held", {"on_date": "2026-08-10"})):
        step = await client.post(
            f"{API}/secretarial/meetings/{mid}/transition", json={"target": target, **extra}, headers=headers
        )
        assert step.status_code == 200, step.text

    [after] = await _items(client, headers, entity_id)
    assert after["due_on"] == "2026-09-09", "thirty days from the AGM actually held on 10 Aug 2026"


async def test_the_agm_date_is_the_day_in_india_not_in_utc(ctx):
    """An AGM at 1 am IST on 11 Aug is stored as 7:30 pm UTC on 10 Aug. The deadlines run from the day the
    meeting was held in India (s.137(1): "within thirty days of the date of annual general meeting")."""
    from app.core.database import async_session_factory, set_company_context
    from app.models.secretarial import SecretarialMeeting

    client, company, headers = ctx
    entity_id = await _entity(client, headers)
    await _publish(client, headers, await _rule(company["id"], "T-AOC4", due={"anchor": "agm_due", "offset_days": 30}, title="AOC-4"))
    held_at = datetime(2026, 8, 10, 19, 30, tzinfo=UTC)  # 01:00 IST on 11 Aug 2026
    async with async_session_factory() as db:
        await set_company_context(db, company["id"])
        db.add(SecretarialMeeting(
            company_id=uuid.UUID(company["id"]), entity_id=uuid.UUID(entity_id), meeting_type="agm",
            title="AGM", fy=FY, scheduled_at=held_at, held_at=held_at, status="held",
        ))
        await db.commit()

    await _generate(client, headers, entity_id)
    [row] = await _items(client, headers, entity_id)
    assert row["due_on"] == "2026-09-10", "thirty days from 11 Aug 2026, the day in India"


# --- Filing lifecycle -------------------------------------------------------------


async def _record(client, headers, entity_id, item_id, **extra):
    return await client.post(
        f"{API}/secretarial/filings",
        json={
            "entity_id": entity_id,
            "form_code": "AOC-4",
            "compliance_item_id": item_id,
            "fy": FY,
            "status": "filed",
            "srn": "T11111111",
            "filed_on": "2026-10-01",
            **extra,
        },
        headers=headers,
    )


async def test_a_rejected_filing_reopens_the_row_and_a_duplicate_is_refused(ctx):
    client, company, headers = ctx
    entity_id = await _entity(client, headers)
    await _publish(client, headers, await _rule(company["id"], "T-AOC4", due={"anchor": "fy_end", "offset_months": 7}))
    await _generate(client, headers, entity_id)
    [item] = await _items(client, headers, entity_id)

    first = await _record(client, headers, entity_id, item["id"])
    assert first.status_code == 201, first.text
    [closed] = await _items(client, headers, entity_id)
    assert closed["status"] == "filed" and closed["srn"] == "T11111111"

    # The same SRN again, or a second "filed" record on a row already closed, is the duplicate.
    same_srn = await _record(client, headers, entity_id, None)
    assert same_srn.status_code == 422 and "already recorded" in same_srn.text
    second = await _record(client, headers, entity_id, item["id"], srn="T22222222")
    assert second.status_code == 422 and "already recorded as filed" in second.text

    # The Registrar rejected it: the row goes back to work and stops claiming the SRN.
    rejected = await client.patch(
        f"{API}/secretarial/filings/{first.json()['id']}", json={"status": "rejected"}, headers=headers
    )
    assert rejected.status_code == 200, rejected.text
    [reopened] = await _items(client, headers, entity_id)
    assert reopened["status"] in ("in_progress", "overdue")
    assert reopened["srn"] is None and reopened["filed_on"] is None

    # And it can now be filed again, under a new SRN.
    refiled = await _record(client, headers, entity_id, item["id"], srn="T33333333")
    assert refiled.status_code == 201, refiled.text
    [done] = await _items(client, headers, entity_id)
    assert done["status"] == "filed" and done["srn"] == "T33333333"


# --- The filing pack --------------------------------------------------------------


async def test_the_filing_pack_lists_what_is_missing_instead_of_looking_complete(ctx):
    client, company, headers = ctx
    entity_id = await _entity(client, headers)  # no e-mail, no registered office
    await _publish(client, headers, await _rule(company["id"], "T-AOC4", due={"anchor": "fy_end"}))
    await _generate(client, headers, entity_id)
    [item] = await _items(client, headers, entity_id)

    pack = await client.get(f"{API}/secretarial/compliance/items/{item['id']}/filing-pack", headers=headers)
    assert pack.status_code == 200, pack.text
    body = pack.json()
    assert body["ready"] is False
    assert "Registered e-mail address" in body["missing"]
    assert "Registered office address" in body["missing"]
    assert body["attachments"], "a form with no specific list still gets the generic one"
    assert body["company"]["cin"] == "U29100MH2016PTC500001"
    assert "nothing here is submitted" in body["reminder"]


# --- The remaining automatic triggers ----------------------------------------------


async def test_a_special_resolution_in_signed_minutes_raises_mgt14(ctx):
    client, company, headers = ctx
    entity_id = await _entity(client, headers)
    await _publish(client, headers, await _rule(company["id"], "MGT-14", due=None, title="Filing of resolutions"))
    for i in range(3):
        await _person_and_seat(client, headers, entity_id, din=f"2000000{i + 1}", on="2020-04-01", name=f"Dir {i}")

    meeting = await client.post(
        f"{API}/secretarial/meetings",
        json={
            "entity_id": entity_id,
            "meeting_type": "egm",
            "scheduled_at": (datetime.now(UTC) + timedelta(days=40)).replace(microsecond=0).isoformat(),
            "venue": "Registered office",
        },
        headers=headers,
    )
    assert meeting.status_code == 201, meeting.text
    mid = meeting.json()["id"]
    agenda = await client.put(
        f"{API}/secretarial/meetings/{mid}/agenda",
        json=[
            {"title": "Alter the articles", "resolution_kind": "special", "resolution_text": "RESOLVED THAT..."},
            {"title": "Approve the minutes", "resolution_kind": "ordinary"},
        ],
        headers=headers,
    )
    assert agenda.status_code == 200, agenda.text
    for target, extra in (("scheduled", {}), ("held", {"on_date": "2026-11-20"}), ("minutes_draft", {}), ("minutes_signed", {})):
        step = await client.post(f"{API}/secretarial/meetings/{mid}/transition", json={"target": target, **extra}, headers=headers)
        assert step.status_code == 200, step.text

    rows = _event_rows(await _all_items(client, headers, entity_id), "MGT-14")
    assert [r["due_on"] for r in rows] == ["2026-12-20"], "one row, for the special resolution only"
    assert "Alter the articles" in rows[0]["title"]


async def _held_meeting_and_event(company, entity_id, **event):
    from decimal import Decimal

    from app.core.database import async_session_factory, set_company_context
    from app.models.secretarial import SecretarialCapitalEvent, SecretarialMeeting

    async with async_session_factory() as db:
        await set_company_context(db, company["id"])
        meeting = SecretarialMeeting(
            company_id=uuid.UUID(company["id"]), entity_id=uuid.UUID(entity_id), meeting_type="egm",
            title="EGM", fy="2025-26", scheduled_at=datetime(2026, 6, 1, 10, 0, tzinfo=UTC),
            held_at=datetime(2026, 6, 1, 10, 0, tzinfo=UTC), status="held",
        )
        db.add(meeting)
        await db.flush()
        row = SecretarialCapitalEvent(
            company_id=uuid.UUID(company["id"]), entity_id=uuid.UUID(entity_id),
            general_meeting_id=meeting.id, status="draft", face_value=Decimal("10"), **event,
        )
        db.add(row)
        await db.commit()
        return str(row.id)


import uuid  # noqa: E402


async def test_increasing_authorised_capital_prepares_sh7_and_cannot_be_allotted(ctx):
    client, company, headers = ctx
    entity_id = await _entity(client, headers)
    event_id = await _held_meeting_and_event(
        company, entity_id, event_type="capital_increase", title="Raise authorised capital to 5 crore"
    )
    approved = await client.post(f"{API}/secretarial/capital/events/{event_id}/approve", headers=headers)
    assert approved.status_code == 200, approved.text

    filings = (await client.get(f"{API}/secretarial/filings", params={"entity_id": entity_id}, headers=headers)).json()["items"]
    [sh7] = [f for f in filings if f["form_code"] == "SH-7"]
    assert sh7["status"] == "prepared" and sh7["due_on"] == "2026-07-01", "thirty days from the 1 June resolution"

    again = await client.post(f"{API}/secretarial/capital/events/{event_id}/approve", headers=headers)
    assert again.status_code == 422, "an approved event cannot be approved twice, so no duplicate SH-7"
    allot = await client.post(
        f"{API}/secretarial/capital/events/{event_id}/allot", json={"allotted_on": "2026-06-10"}, headers=headers
    )
    assert allot.status_code == 422 and "nothing to allot" in allot.text


async def test_approving_a_buyback_prepares_sh9_and_sh8_before_the_offer(ctx):
    client, company, headers = ctx
    entity_id = await _entity(client, headers)
    event_id = await _held_meeting_and_event(
        company, entity_id, event_type="buyback", title="Buy-back of 10,000 shares", offer_on=date(2026, 7, 15)
    )
    approved = await client.post(f"{API}/secretarial/capital/events/{event_id}/approve", headers=headers)
    assert approved.status_code == 200, approved.text
    filings = (await client.get(f"{API}/secretarial/filings", params={"entity_id": entity_id}, headers=headers)).json()["items"]
    due = {f["form_code"]: f["due_on"] for f in filings}
    # SH-9 and SH-8 both before the letter of offer goes out. Authorised by the members (an EGM), so above
    # ten per cent: a special resolution under s.68(2)(b), filed in MGT-14 within thirty days (s.117(1)).
    assert due == {"SH-9": "2026-07-15", "SH-8": "2026-07-15", "MGT-14": "2026-07-01"}, due


async def test_a_group_link_takes_a_small_looking_company_out_of_mgt7a(ctx):
    client, company, headers = ctx
    entity_id = await _entity(client, headers)
    await _publish(client, headers, await _rule(company["id"], "MGT-7", due={"anchor": "fy_end"}, title="MGT-7"))
    await _publish(client, headers, await _rule(company["id"], "MGT-7A", due={"anchor": "fy_end"}, title="MGT-7A"))
    await _set_small_facts(client, headers, entity_id)

    await _generate(client, headers, entity_id)
    assert {r["rule_code"] for r in await _items(client, headers, entity_id)} == {"MGT-7A"}, "small and ungrouped"

    link = await client.post(
        f"{API}/secretarial/registers/group-links",
        json={"entity_id": entity_id, "related_entity_name": "Parent Holdings Ltd", "relation": "holding", "valid_from": "2020-01-01"},
        headers=headers,
    )
    assert link.status_code == 201, link.text
    # Regenerating adds MGT-7. The MGT-7A row, untouched, is closed as replaced by MGT-7 - one annual
    # return on the calendar, never none, and nothing deleted on the strength of a register entry.
    await _generate(client, headers, entity_id)
    rows = {r["rule_code"]: r for r in await _items(client, headers, entity_id)}
    assert rows["MGT-7"]["status"] != "not_applicable"
    assert rows["MGT-7A"]["status"] == "not_applicable" and rows["MGT-7A"]["notes"].startswith("Replaced by MGT-7")


async def _set_small_facts(client, headers, entity_id):
    # s.2(85)(ii) reads the preceding year's turnover, so both years are entered.
    from app.services.secretarial.common import fy_label, parse_fy

    for fy in (fy_label(parse_fy(FY) - 1), FY):
        resp = await client.put(
            f"{API}/secretarial/entities/{entity_id}/facts",
            json={"fy": fy, "paid_up_capital": 1000000, "turnover": 20000000},
            headers=headers,
        )
        assert resp.status_code == 200, resp.text


async def test_moving_the_registered_office_raises_inc22_but_a_correction_does_not(ctx):
    client, company, headers = ctx
    entity_id = await _entity(client, headers, registered_office={"line1": "12 Old Road", "city": "Pune", "pincode": "411001"})
    await _publish(client, headers, await _rule(company["id"], "INC-22", due=None, title="Change of registered office"))

    async def move(office, **extra):
        resp = await client.patch(f"{API}/secretarial/entities/{entity_id}", json={"registered_office": office, **extra}, headers=headers)
        assert resp.status_code == 200, resp.text

    await move({"line1": "12 old road", "city": "PUNE", "pincode": "411001"})  # case only
    assert _event_rows(await _all_items(client, headers, entity_id), "INC-22") == []
    await move({"line1": "12 Old Rd.", "city": "Pune", "pincode": "411001"}, office_is_correction=True)
    assert _event_rows(await _all_items(client, headers, entity_id), "INC-22") == []
    await move({"line1": "9 New Street", "city": "Pune", "pincode": "411002"})
    assert len(_event_rows(await _all_items(client, headers, entity_id), "INC-22")) == 1
