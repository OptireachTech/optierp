"""Integration: the Board's Report builder (workbench plan 1.5).

The checklist reads the year from the registers (meetings held, directors who came and went, subsidiaries,
loans under s.186, the auditors) and says which items s.134(3), Rule 8 and Rule 8A ask of the company; the
report is assembled from the published template with the blanks the CS typed.

Published under a placeholder reviewer: these tests check the mechanism, not the wording.
"""

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
import pytest_asyncio

from tests.integration.test_secretarial_compliance import API, _entity
from tests.integration.test_secretarial_event_filings import _person_and_seat
from tests.integration.test_secretarial_governance import _publish_packs
from tests.integration.test_secretarial_preceding_year import _facts
from tests.integration.test_secretarial_resolution_library import _texts

pytestmark = pytest.mark.asyncio

FY = "2025-26"
CRORE = 10_000_000


@pytest_asyncio.fixture(autouse=True)
async def _schema(ctx):  # noqa: ARG001
    return None


async def _checklist(client, headers, entity_id, **params):
    resp = await client.get(f"{API}/secretarial/boards-report", params={"entity_id": entity_id, "fy": FY, **params}, headers=headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    return body, {i["key"]: i for i in body["items"]}


async def _year(company_id: str, entity_id: str, director_ids: list[str]) -> None:
    """Two board meetings with attendance, a subsidiary acquired, a loan under s.186 and the statutory auditor."""
    from app.core.database import async_session_factory, set_company_context
    from app.models.secretarial import (
        SecretarialAttendance,
        SecretarialAuditor,
        SecretarialGroupLink,
        SecretarialMeeting,
        SecretarialS186Entry,
    )

    cid, eid = uuid.UUID(company_id), uuid.UUID(entity_id)
    async with async_session_factory() as db:
        await set_company_context(db, company_id)
        for n, held in enumerate((datetime(2025, 5, 10, 5, 30, tzinfo=UTC), datetime(2025, 8, 20, 5, 30, tzinfo=UTC)), start=1):
            meeting = SecretarialMeeting(company_id=cid, entity_id=eid, meeting_type="board", serial_no=n, fy=FY,
                                         scheduled_at=held, held_at=held, status="held")
            db.add(meeting)
            await db.flush()
            for pid in director_ids[: n + 1]:
                db.add(SecretarialAttendance(company_id=cid, meeting_id=meeting.id, person_id=uuid.UUID(pid), status="present"))
        db.add(SecretarialGroupLink(company_id=cid, entity_id=eid, related_entity_name="Kite Tooling Pvt Ltd",
                                    related_cin="U29100MH2020PTC300001", relation="subsidiary",
                                    shareholding_pct=Decimal("60"), valid_from=date(2025, 9, 1)))
        db.add(SecretarialS186Entry(company_id=cid, entity_id=eid, entry_type="loan", fy=FY, party_name="Kite Tooling Pvt Ltd",
                                    amount=Decimal("2500000"), purpose="Working capital", made_on=date(2025, 10, 1)))
        db.add(SecretarialAuditor(company_id=cid, entity_id=eid, auditor_type="statutory", firm_name="Shah & Rao LLP",
                                  registration_no="123456W", appointed_on=date(2022, 9, 30)))
        await db.commit()


async def _public_company(client, company, headers):
    entity_id = await _entity(client, headers, name="Heron Industries Ltd", cin="U29100MH2016PLC500031",
                              entity_class="public", website="https://heron.example")
    old, _ = await _person_and_seat(client, headers, entity_id, din="50000001", on="2019-04-01", name="Arun Mehta")
    second, _ = await _person_and_seat(client, headers, entity_id, din="50000002", on="2019-04-01", name="Bela Shah")
    person = await client.post(f"{API}/secretarial/persons", json={"full_name": "Chitra Iyer", "din": "50000003"}, headers=headers)
    new = person.json()["id"]
    seat = await client.post(f"{API}/secretarial/appointments", json={
        "entity_id": entity_id, "person_id": new, "role_type": "director", "designation": "Independent Director",
        "appointed_on": "2025-07-01"}, headers=headers)
    assert seat.status_code == 201, seat.text
    await _facts(client, headers, entity_id, FY, paid_up_capital=12 * CRORE, turnover=80 * CRORE, net_profit=4 * CRORE,
                 borrowings=10 * CRORE, deposits=0)
    await _facts(client, headers, entity_id, "2024-25", paid_up_capital=12 * CRORE, turnover=70 * CRORE,
                 net_profit=3 * CRORE, borrowings=10 * CRORE, deposits=0)
    await _year(company["id"], entity_id, [old, second, new])
    return entity_id


async def test_the_checklist_reads_the_year_from_the_registers(ctx):
    """A public company that is not listed, with paid-up capital of 12 crore in the preceding year: Rule 4(1)
    of the Appointment Rules (ten crore or more) brings in the committees of Rule 6, so s.134(3)(e) asks for the
    nomination policy; Rule 8(4) asks for the evaluation statement only from 25 crore."""
    client, company, headers = ctx
    entity_id = await _public_company(client, company, headers)
    body, items = await _checklist(client, headers, entity_id)

    assert body["regime"] == "full" and body["regime_choices"] == ["full"]
    assert body["template"]["usable"] is False, "no template is published, and the screen says so"

    meetings = items["board_meetings"]["records"]["board"]
    assert [m["date"] for m in meetings] == ["2025-05-10", "2025-08-20"]
    assert [len(m["present"]) for m in meetings] == [2, 3]
    changes = items["directors_kmp"]["records"]["changes"]
    assert [(c["name"], c["event"]) for c in changes] == [("Chitra Iyer", "appointed")]
    assert items["directors_kmp"]["nil"] is False
    assert items["independent_opinion"]["verdict"] == "applies", "Rule 8(5)(iiia): an independent director appointed in the year"
    assert items["independent_declaration"]["verdict"] == "applies"
    assert items["subsidiaries"]["records"]["became"] == ["Kite Tooling Pvt Ltd"], "Rule 8(5)(iv)"
    assert [r["party"] for r in items["loans_investments"]["records"]["made_in_year"]] == ["Kite Tooling Pvt Ltd"]
    assert items["financial_summary"]["missing"] == []
    assert items["auditors"]["records"]["statutory_auditors"][0]["firm"] == "Shah & Rao LLP"
    assert items["annual_return"]["fields"][0]["value"] == "https://heron.example", "s.92(3): the website on record"
    assert items["deposits"]["nil"] is True, "no deposits recorded: the nil wording is offered"

    assert items["nomination_policy"]["verdict"] == "applies"
    assert "Rule 4(1)" in items["nomination_policy"]["reasons"][0]
    assert items["audit_committee"]["verdict"] == "applies"
    assert items["audit_committee"]["missing"] == ["no audit committee is on the register"]
    assert items["evaluation"]["verdict"] == "not_applicable"
    assert items["csr"]["verdict"] == "unknown" and "not published" in items["csr"]["reasons"][0]
    assert items["state_of_affairs"]["status"] == "to_fill"


async def test_a_small_company_gets_the_abridged_report_and_a_larger_one_cannot(ctx):
    """s.134(3A) and Rule 8A; Rule 8(6): "This rule shall not apply to One Person Company or Small Company".
    s.2(85): paid-up capital of the year and the preceding year's turnover, under the limits of G.S.R. 880(E)."""
    client, _company, headers = ctx
    small = await _entity(client, headers)
    await _facts(client, headers, small, FY, paid_up_capital=1_000_000, turnover=30 * CRORE)
    await _facts(client, headers, small, "2024-25", turnover=5 * CRORE)
    body, items = await _checklist(client, headers, small)
    assert body["regime"] == "abridged" and "small company" in body["regime_reason"]
    assert items["dividend"]["verdict"] == "not_applicable" and "Rule 8A" in items["dividend"]["reasons"][0]
    assert items["directors_kmp"]["basis"] == "Rule 8A(1)(i) (directors only)"
    assert items["board_meetings"]["basis"] == "Rule 8A(1)(b)"
    body, items = await _checklist(client, headers, small, regime="full")
    assert body["regime"] == "full" and items["dividend"]["verdict"] == "applies", "the full report may still be chosen"

    large = await _entity(client, headers, name="Osprey Castings Pvt Ltd", cin="U29100MH2016PTC500077")
    await _facts(client, headers, large, FY, paid_up_capital=20 * CRORE)
    resp = await client.get(f"{API}/secretarial/boards-report", params={"entity_id": large, "fy": FY, "regime": "abridged"}, headers=headers)
    assert resp.status_code == 422, resp.text
    assert "One Person Company or a small company" in resp.text


async def test_the_report_is_drafted_from_the_published_template(ctx):
    client, company, headers = ctx
    entity_id = await _public_company(client, company, headers)
    await _publish_packs("directors-report")
    body, _ = await _checklist(client, headers, entity_id)
    assert body["template"]["usable"] is True

    payload = {
        "entity_id": entity_id, "fy": FY,
        "values": {"state_of_affairs": "Revenue grew by 14 per cent on new export orders.", "report_date": "2026-08-12",
                   "report_place": "Nashik", "posh_received": "0", "posh_disposed": "0", "posh_pending_90": "0"},
        "nil": ["dividend", "auditors", "fraud"],
        "sections": {"energy": False},
    }
    made = await client.post(f"{API}/secretarial/boards-report/generate", json=payload, headers=headers)
    assert made.status_code == 201, made.text
    doc = made.json()
    assert doc["title"] == "Board's Report for FY 2025-26" and doc["status"] == "draft"
    blocks = doc["resolved_blocks"]
    text = " ".join(_texts(blocks))
    cells = " ".join(str(c) for b in blocks for row in b.get("rows", []) for c in row)
    pairs = " ".join(str(v) for b in blocks for pair in b.get("pairs", []) for v in pair)

    assert "Revenue grew by 14 per cent" in text
    assert "The Board does not recommend any dividend for the financial year ended 31 March 2026." in text
    assert "does not contain any qualification" in text and "Shah & Rao LLP are the statutory auditors" in text
    assert "The Board met 2 times during the year, on 10 May 2025 and 20 August 2025." in text
    assert "https://heron.example" in text
    assert "Kite Tooling Pvt Ltd" in cells and "Chitra Iyer" in cells and "Independent Director" in cells
    assert "Conservation of energy" not in text, "a section the CS took out is not printed"
    assert "Nashik" in pairs and "12 August 2026" in pairs
    headings = [b["text"] for b in blocks if b["type"] == "heading"]
    assert headings.index("Directors' responsibility statement") > headings.index("Meetings of the Board"), (
        "the sections go where the frame marks them, before the responsibility statement and the signature"
    )
    assert "[nrc_salient]" in text, "a blank the CS has not filled stays visible"
    assert any(b["type"] == "heading" and b["text"] == "Form No. AOC-2" for b in blocks), "Rule 8(2): AOC-2 is annexed"

    # The next draft for the year starts from what was typed.
    body, items = await _checklist(client, headers, entity_id)
    assert body["saved"]["document_id"] == doc["id"]
    assert items["state_of_affairs"]["fields"][0]["value"].startswith("Revenue grew")
    assert items["dividend"]["nil"] is True and items["energy"]["included"] is False
    assert body["values"]["report_place"] == "Nashik"

    bad = await client.post(f"{API}/secretarial/boards-report/generate",
                            json={**payload, "values": {"chairman_speech": "x"}}, headers=headers)
    assert bad.status_code == 422 and "chairman_speech" in bad.text
    no_nil = await client.post(f"{API}/secretarial/boards-report/generate", json={**payload, "nil": ["energy"]}, headers=headers)
    assert no_nil.status_code == 422 and "no nil wording" in no_nil.text


async def test_a_published_template_without_sections_is_refused(ctx):
    """A CS who published version 2 (the skeleton) cannot get a report that silently leaves the items out."""
    client, company, headers = ctx
    from app.core.database import async_session_factory
    from app.models.secretarial import SecretarialContentPack

    async with async_session_factory() as db:
        db.add(SecretarialContentPack(
            company_id=None, code="directors-report", version=2, title="Board's Report", event_type="DIRECTORS_REPORT",
            applies_to_kinds=["company"], fragments={"letter": [{"type": "paragraph", "text": "To the Members"}]},
            review_status="published", reviewer_name="Test Reviewer (placeholder, NOT a real sign-off)",
            reviewer_credential="ACS 00000", reviewed_on=date(2026, 1, 1), published_at=datetime.now(UTC),
            effective_from=date(2020, 1, 1), is_system=True,
        ))
        await db.commit()
    entity_id = await _entity(client, headers)
    body, _ = await _checklist(client, headers, entity_id)
    assert body["template"]["usable"] is False and "Version 3" in body["template"]["reason"]
    resp = await client.post(f"{API}/secretarial/boards-report/generate", json={"entity_id": entity_id, "fy": FY}, headers=headers)
    assert resp.status_code == 422 and "Version 3" in resp.text


async def test_another_company_cannot_read_the_checklist(ctx):
    client, _company, headers = ctx
    entity_id = await _entity(client, headers)
    other = await client.post(f"{API}/companies", json={"company_name": "Other Practice", "abbr": "OTP",
                                                         "default_currency": "INR", "country_code": "IN"}, headers=headers)
    assert other.status_code == 201, other.text
    switched = await client.post(f"{API}/auth/switch-company", json={"company_id": other.json()["id"]}, headers=headers)
    assert switched.status_code == 200, switched.text
    theirs = {"Authorization": f"Bearer {switched.json()['access_token']}"}
    resp = await client.get(f"{API}/secretarial/boards-report", params={"entity_id": entity_id, "fy": FY}, headers=theirs)
    assert resp.status_code == 404, resp.text
    resp = await client.post(f"{API}/secretarial/boards-report/generate", json={"entity_id": entity_id, "fy": FY}, headers=theirs)
    assert resp.status_code in (404, 422), resp.text
