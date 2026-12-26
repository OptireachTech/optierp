"""Integration: data sheets for the event forms (workbench plan 2.2).

Each sheet is read from the record that raised its calendar row: the appointment for DIR-12 (s.170(2),
Rule 18 of the Appointment Rules), the move for INC-22 (s.12(4)), the charge for CHG-1 and CHG-4
(s.77(1), s.82(1)), the resolution for MGT-14 (s.117(1)), and the allotment for PAS-3 (s.39(4), Rule 12;
s.42(8) for a private placement). A value the records do not hold is listed, not guessed.
"""

import uuid
from datetime import date, datetime, timedelta, UTC
from decimal import Decimal

import pytest
import pytest_asyncio

from tests.integration.test_secretarial_compliance import API, _entity, _publish, _rule
from tests.integration.test_secretarial_event_filings import _all_items, _event_rows

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture(autouse=True)
async def _schema(ctx):  # noqa: ARG001
    return None


async def _pack(client, headers, item_id):
    resp = await client.get(f"{API}/secretarial/compliance/items/{item_id}/filing-pack", headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


def _values(sheet: dict) -> dict[str, object]:
    return {f"{s['title']} / {f['label']}": f["value"] for s in sheet["sections"] for f in s["fields"]}


async def test_dir12_reads_the_appointment_and_then_the_cessation(ctx):
    client, company, headers = ctx
    entity_id = await _entity(client, headers)
    await _publish(client, headers, await _rule(company["id"], "DIR-12", due=None, title="Particulars of directors"))
    person = await client.post(
        f"{API}/secretarial/persons",
        json={"full_name": "Meera Nair", "din": "10000001", "fathers_name": "K. Nair", "date_of_birth": "1980-02-01",
              "nationality": "Indian", "email": "meera@example.com", "address": {"line1": "4 Lake Road", "city": "Pune"}},
        headers=headers,
    )
    assert person.status_code == 201, person.text
    seat = await client.post(
        f"{API}/secretarial/appointments",
        json={"entity_id": entity_id, "person_id": person.json()["id"], "role_type": "director",
              "designation": "Non-executive director", "appointed_on": "2026-07-15", "appointment_mode": "additional"},
        headers=headers,
    )
    assert seat.status_code == 201, seat.text

    [row] = _event_rows(await _all_items(client, headers, entity_id), "DIR-12")
    sheet = (await _pack(client, headers, row["id"]))["data_sheet"]
    assert sheet["form"] == "DIR-12"
    v = _values(sheet)
    assert v["The change / Nature of the change"] == "Appointment"
    assert v["The change / Date of appointment"] == "2026-07-15"
    assert v["The person / DIN"] == "10000001" and v["The person / Residential address"] == "4 Lake Road, Pune"
    assert "The change: Date of the resolution" in sheet["to_gather"]
    assert "Consents and declarations: Consent to act (DIR-2) received" in sheet["to_gather"]

    ceased = await client.patch(
        f"{API}/secretarial/appointments/{seat.json()['id']}",
        json={"ceased_on": "2026-11-30", "cessation_reason": "Resignation"},
        headers=headers,
    )
    assert ceased.status_code == 200, ceased.text
    rows = _event_rows(await _all_items(client, headers, entity_id), "DIR-12")
    later = next(r for r in rows if r["id"] != row["id"])
    v = _values((await _pack(client, headers, later["id"]))["data_sheet"])
    assert v["The change / Nature of the change"] == "Cessation"
    assert v["The change / Date of cessation"] == "2026-11-30"
    assert v["The change / Reason for cessation (resignation, death, removal, disqualification)"] == "Resignation"


async def test_inc22_names_the_address_it_moved_from(ctx):
    client, company, headers = ctx
    entity_id = await _entity(client, headers, registered_office={"line1": "12 Old Road", "city": "Pune", "pincode": "411001"})
    await _publish(client, headers, await _rule(company["id"], "INC-22", due=None, title="Change of registered office"))
    moved = await client.patch(
        f"{API}/secretarial/entities/{entity_id}",
        json={"registered_office": {"line1": "9 New Street", "city": "Pune", "pincode": "411002"}},
        headers=headers,
    )
    assert moved.status_code == 200, moved.text
    [row] = _event_rows(await _all_items(client, headers, entity_id), "INC-22")
    v = _values((await _pack(client, headers, row["id"]))["data_sheet"])
    assert v["The new registered office / New address"] == "9 New Street, Pune, 411002"
    assert v["The new registered office / Previous address"] == "12 Old Road, Pune, 411001"


async def test_chg1_and_chg4_read_the_register_of_charges(ctx):
    client, company, headers = ctx
    entity_id = await _entity(client, headers)
    for code in ("CHG-1", "CHG-4"):
        await _publish(client, headers, await _rule(company["id"], code, due=None))
    made = await client.post(
        f"{API}/secretarial/registers/charges",
        json={"entity_id": entity_id, "holder_name": "State Bank", "created_on": "2026-05-01", "charge_type": "Hypothecation",
              "amount_secured": "5000000", "property_description": "Stock and book debts"},
        headers=headers,
    )
    assert made.status_code == 201, made.text
    [chg1] = _event_rows(await _all_items(client, headers, entity_id), "CHG-1")
    sheet = (await _pack(client, headers, chg1["id"]))["data_sheet"]
    v = _values(sheet)
    assert v["The charge / Form"] == "CHG-1" and v["The charge / Amount secured"] == 5000000
    assert v["The charge / Last day on additional fees"] == "2026-06-30", "s.77(1), first proviso (b): sixty days"
    assert v["Charge holder / Name"] == "State Bank"

    await client.patch(
        f"{API}/secretarial/registers/charges/{made.json()['id']}",
        json={"satisfied_on": "2026-11-10", "status": "satisfied"},
        headers=headers,
    )
    [chg4] = _event_rows(await _all_items(client, headers, entity_id), "CHG-4")
    sheet = (await _pack(client, headers, chg4["id"]))["data_sheet"]
    v = _values(sheet)
    assert v["Charge satisfied / Date of payment or satisfaction in full"] == "2026-11-10"
    assert v["Charge satisfied / Last day with the Registrar's leave on additional fees"] == "2027-09-06", "s.82(1) proviso: 300 days"
    assert "Charge satisfied: Charge ID" in sheet["missing"], "the Registrar's charge ID is not on the register yet"


async def test_mgt14_carries_the_resolution_its_votes_and_statement(ctx):
    client, company, headers = ctx
    entity_id = await _entity(client, headers)
    await _publish(client, headers, await _rule(company["id"], "MGT-14", due=None, title="Filing of resolutions"))
    from tests.integration.test_secretarial_event_filings import _person_and_seat

    for i in range(3):
        await _person_and_seat(client, headers, entity_id, din=f"4000000{i + 1}", on="2020-04-01", name=f"Dir {i}")
    meeting = await client.post(
        f"{API}/secretarial/meetings",
        json={"entity_id": entity_id, "meeting_type": "egm",
              "scheduled_at": (datetime.now(UTC) + timedelta(days=40)).replace(microsecond=0).isoformat(), "venue": "Registered office"},
        headers=headers,
    )
    mid = meeting.json()["id"]
    agenda = await client.put(
        f"{API}/secretarial/meetings/{mid}/agenda",
        json=[{"title": "Alter the articles", "resolution_kind": "special", "business": "special",
               "resolution_text": "RESOLVED THAT the articles be altered.", "explanatory_statement": "The articles are out of date.",
               "votes": {"method": "poll", "votes_for": 900, "votes_against": 100}}],
        headers=headers,
    )
    assert agenda.status_code == 200, agenda.text
    for target, extra in (("scheduled", {}), ("held", {"on_date": "2026-11-20"}), ("minutes_draft", {}), ("minutes_signed", {})):
        step = await client.post(f"{API}/secretarial/meetings/{mid}/transition", json={"target": target, **extra}, headers=headers)
        assert step.status_code == 200, step.text
    [row] = _event_rows(await _all_items(client, headers, entity_id), "MGT-14")
    sheet = (await _pack(client, headers, row["id"]))["data_sheet"]
    [section] = [s for s in sheet["sections"] if s["title"].startswith("Resolution 1")]
    v = {f["label"]: f["value"] for f in section["fields"]}
    assert v["Clause of s.117(3)"] == "s.117(3)(a): special resolution"
    assert v["Date of passing"] == "2026-11-20"
    assert v["Text of the resolution"] == "RESOLVED THAT the articles be altered."
    assert v["Explanatory statement (s.102)"] == "The articles are out of date."
    assert (v["Votes for"], v["Votes against"]) == (900, 100)


async def test_pas3_for_a_private_placement_is_due_in_fifteen_days(ctx):
    """s.42(8): "within fifteen days from the date of the allotment"; Rule 12(1) gives thirty for the rest."""
    from app.core.database import async_session_factory, set_company_context
    from app.models.secretarial import SecretarialCapitalEvent, SecretarialMeeting

    client, company, headers = ctx
    entity_id = await _entity(client, headers)
    async with async_session_factory() as db:
        await set_company_context(db, company["id"])
        meeting = SecretarialMeeting(
            company_id=uuid.UUID(company["id"]), entity_id=uuid.UUID(entity_id), meeting_type="board",
            title="Board meeting to allot", fy="2026-27", scheduled_at=date(2026, 6, 1), status="held",
        )
        db.add(meeting)
        await db.flush()
        event = SecretarialCapitalEvent(
            company_id=uuid.UUID(company["id"]), entity_id=uuid.UUID(entity_id), event_type="private_placement",
            title="Private placement of 10,000 equity shares", share_class="Equity", face_value=Decimal("10"),
            price_per_share=Decimal("50"), premium_per_share=Decimal("40"), total_amount=Decimal("500000"),
            status="approved", board_meeting_id=meeting.id, offer_on=date(2026, 6, 5),
            allottees=[{"name": "Arjun Investments LLP", "shares": "10000", "amount": "500000"}],
        )
        db.add(event)
        await db.commit()
        event_id = str(event.id)
    allotted = await client.post(f"{API}/secretarial/capital/events/{event_id}/allot", json={"allotted_on": "2026-06-24"}, headers=headers)
    assert allotted.status_code == 200, allotted.text
    filings = (await client.get(f"{API}/secretarial/filings", params={"entity_id": entity_id}, headers=headers)).json()["items"]
    [pas3] = [f for f in filings if f["form_code"] == "PAS-3"]

    resp = await client.get(f"{API}/secretarial/filings/{pas3['id']}/filing-pack", headers=headers)
    assert resp.status_code == 200, resp.text
    sheet = resp.json()["data_sheet"]
    v = _values(sheet)
    assert v["The allotment / Due date of this return"] == "2026-07-09"
    assert v["The allotment / Basis of the allotment"].startswith("Private placement, s.42")
    assert v["Securities allotted / Number allotted"] == 10000
    assert v["List of allottees (Rule 12(2)) / Allottees"] == ["Arjun Investments LLP: 10,000 shares, 500,000.00; address not recorded"]
    assert "The allotment: Date of the special resolution approving the issue" in sheet["missing"], "Rule 14(1)"

    other = await client.get(f"{API}/secretarial/filings/{uuid.uuid4()}/filing-pack", headers=headers)
    assert other.status_code == 404
