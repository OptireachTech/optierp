"""Integration: the secretarial audit workbench (workbench plan 3.1).

The checklist is read from the records: the meetings held, their notice, quorum and minutes; the number of board
meetings against s.173; every calendar row due in the year, with its SRN; circular resolutions; s.186 entries;
the year's figures. The auditor's verdicts survive a rebuild. The report is drafted from the published MR-3 or
MGT-8 template, with the observations where each form asks for them.

Templates are published under a placeholder reviewer: these tests check the mechanism, not the wording.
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


def _at(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, 5, 30, tzinfo=UTC)


async def _records(company_id: str, entity_id: str) -> dict[str, str]:
    """A year of records with something wrong in it, and the ids the checks are keyed by."""
    from app.core.database import async_session_factory, set_company_context
    from app.models.secretarial import (
        SecretarialCircular,
        SecretarialComplianceItem,
        SecretarialMeeting,
        SecretarialS186Entry,
    )

    cid, eid = uuid.UUID(company_id), uuid.UUID(entity_id)
    ids: dict[str, str] = {}
    async with async_session_factory() as db:
        await set_company_context(db, company_id)

        def meeting(key, day, fy=FY, status="held", **extra):
            row = SecretarialMeeting(company_id=cid, entity_id=eid, meeting_type="board", fy=fy, scheduled_at=_at(day),
                                     held_at=_at(day) if status != "scheduled" else None, status=status, **extra)
            db.add(row)
            return key, row

        rows = [
            meeting("previous", date(2025, 2, 1), fy="2024-25", minutes_signed_on=date(2025, 2, 20)),
            # On time throughout.
            meeting("may", date(2025, 5, 10), serial_no=1, notice_due_on=date(2025, 5, 3), notice_sent_on=date(2025, 5, 1),
                    quorum_met=True, minutes_signed_due_on=date(2025, 6, 9), minutes_signed_on=date(2025, 6, 1)),
            # Notice two days late, quorum not recorded, minutes never signed.
            meeting("august", date(2025, 8, 20), serial_no=2, notice_due_on=date(2025, 8, 13),
                    notice_sent_on=date(2025, 8, 15), minutes_signed_due_on=date(2025, 9, 19)),
            # Shorter notice: an open question.
            meeting("december", date(2025, 12, 20), serial_no=3, shorter_notice=True, quorum_met=True,
                    minutes_signed_due_on=date(2026, 1, 19), minutes_signed_on=date(2026, 1, 10)),
            # Not held: not part of the audit.
            meeting("planned", date(2026, 3, 1), status="scheduled"),
        ]
        await db.flush()
        ids.update({key: str(row.id) for key, row in rows})

        def item(key, code, due, status, **extra):
            row = SecretarialComplianceItem(company_id=cid, entity_id=eid, rule_code=code, form_code=code,
                                            title=f"{code} for {FY}", fy=FY, due_on=due, status=status, **extra)
            db.add(row)
            return key, row

        items = [
            item("aoc4", "AOC-4", date(2025, 10, 29), "filed", filed_on=date(2025, 10, 25), srn="AB1234567", act_section="s.137"),
            item("mgt7", "MGT-7", date(2025, 11, 28), "filed", filed_on=date(2025, 12, 10), srn="AB7654321", act_section="s.92(4)"),
            item("dpt3", "DPT-3", date(2025, 6, 30), "overdue", act_section="s.73; Rule 16"),
            item("msme", "MSME-1", date(2025, 10, 31), "not_applicable"),
            item("waived", "BEN-2", date(2025, 7, 15), "waived", waived_reason="no significant beneficial owner"),
        ]
        circular = SecretarialCircular(company_id=cid, entity_id=eid, title="Opening of a bank account",
                                       reference_no="CR-1/2025", resolution_text="RESOLVED THAT ...", status="passed",
                                       eligibility_checked_at=_at(date(2025, 9, 3)), circulated_at=_at(date(2025, 9, 3)),
                                       decided_at=_at(date(2025, 9, 10)))
        db.add(circular)
        loan = SecretarialS186Entry(company_id=cid, entity_id=eid, entry_type="loan", fy=FY, party_name="Kite Tooling Pvt Ltd",
                                    amount=Decimal("2500000"), made_on=date(2025, 10, 1), status="outstanding")
        db.add(loan)
        await db.flush()
        ids.update({key: str(row.id) for key, row in items})
        ids["circular"], ids["loan"] = str(circular.id), str(loan.id)
        await db.commit()
    return ids


async def _company(client, company, headers):
    entity_id = await _entity(client, headers)
    await _person_and_seat(client, headers, entity_id, din="60000001", on="2019-04-01", name="Arun Mehta")
    await _person_and_seat(client, headers, entity_id, din="60000002", on="2019-04-01", name="Bela Shah")
    # Not a small company (s.2(85)): paid-up capital of 20 crore.
    await _facts(client, headers, entity_id, FY, paid_up_capital=20 * CRORE, turnover=80 * CRORE, borrowings=10 * CRORE, deposits=0)
    await _facts(client, headers, entity_id, "2024-25", paid_up_capital=20 * CRORE, turnover=70 * CRORE)
    return entity_id, await _records(company["id"], entity_id)


async def _start(client, headers, entity_id, kind="mr3", **extra):
    resp = await client.post(f"{API}/secretarial/audits", json={"entity_id": entity_id, "fy": FY, "kind": kind, **extra}, headers=headers)
    assert resp.status_code == 201, resp.text
    body = resp.json()
    return body, {c["code"]: c for c in body["checks"]}


async def test_the_checklist_is_read_from_the_years_records(ctx):
    client, company, headers = ctx
    entity_id, ids = await _company(client, company, headers)
    body, checks = await _start(client, headers, entity_id)
    assert body["kind"] == "mr3" and body["status"] == "in_progress"
    assert body["template"]["usable"] is False, "no template is published, and the screen says so"
    assert body["applicability"]["verdict"] in ("applies", "not_applicable", "unknown")

    count = checks["board.count"]
    assert count["records_result"] == "not_complied", "s.173(1): three meetings, and 122 days from August to December"
    assert "3 board meeting(s) held" in count["finding"] and "122 days" in count["finding"]
    assert [e["date"] for e in count["evidence"]] == ["2025-05-10", "2025-08-20", "2025-12-20"], "the planned meeting is not counted"

    assert checks[f"meeting.notice:{ids['may']}"]["records_result"] == "complied"
    assert checks[f"meeting.notice:{ids['august']}"]["records_result"] == "not_complied", "s.173(3)"
    assert checks[f"meeting.notice:{ids['december']}"]["records_result"] == "open", "shorter notice: proviso to s.173(3)"
    assert checks[f"meeting.quorum:{ids['august']}"]["records_result"] == "cannot_tell", "s.174: not recorded"
    assert checks[f"meeting.minutes:{ids['august']}"]["records_result"] == "not_complied", "s.118(1): never signed"
    assert checks[f"meeting.minutes:{ids['may']}"]["records_result"] == "complied"
    assert not any(ids["previous"] in code or ids["planned"] in code for code in checks)

    assert checks[f"circular:{ids['circular']}"]["records_result"] == "not_complied", "s.175(2): not noted at the next meeting"

    aoc4 = checks[f"item:{ids['aoc4']}"]
    assert aoc4["records_result"] == "complied" and "SRN AB1234567" in aoc4["finding"]
    assert {"kind": "srn", "id": None, "label": "AB1234567", "date": "2025-10-25"} in aoc4["evidence"]
    mgt7 = checks[f"item:{ids['mgt7']}"]
    assert mgt7["records_result"] == "not_complied" and "12 days late" in mgt7["finding"] and mgt7["law_ref"] == "s.92(4)"
    assert checks[f"item:{ids['dpt3']}"]["records_result"] == "not_complied"
    assert checks[f"item:{ids['waived']}"]["records_result"] == "not_applicable"
    assert f"item:{ids['msme']}" not in checks, "a row marked not applicable is not an obligation of the year"

    loan = checks[f"s186:{ids['loan']}"]
    assert loan["records_result"] == "cannot_tell" and "s.186(5)" in loan["finding"]
    assert checks["deposits"]["records_result"] == "complied", "nil deposits in the year's figures"
    assert checks["board.size"]["records_result"] == "complied", "s.149(1)(a): two directors for a private company"
    assert checks["manual.other_laws"]["records_result"] == "open"
    assert "manual.closure" not in checks and "auditors" not in checks, "MGT-8 items only"
    areas = [c["area"] for c in body["checks"]]
    assert areas == sorted(areas, key=list(a["code"] for a in body["areas"]).index), "checks read in the report's order"
    assert body["awaiting_auditor"] > 0

    again = await client.post(f"{API}/secretarial/audits", json={"entity_id": entity_id, "fy": FY, "kind": "mr3"}, headers=headers)
    assert again.status_code == 422 and "already" in again.text


async def test_a_rebuild_keeps_what_the_auditor_said(ctx):
    client, company, headers = ctx
    entity_id, ids = await _company(client, company, headers)
    body, checks = await _start(client, headers, entity_id)
    audit = body["id"]

    reviewed = await client.post(f"{API}/secretarial/audits/{audit}/checks/{checks['board.count']['id']}",
                                 json={"result": "complied", "note": "A fourth meeting on 25 March 2026 is in the minute book."},
                                 headers=headers)
    assert reviewed.status_code == 200, reviewed.text
    assert reviewed.json()["effective_result"] == "complied"
    minutes = checks[f"meeting.minutes:{ids['august']}"]
    await client.post(f"{API}/secretarial/audits/{audit}/checks/{minutes['id']}",
                      json={"result": "not_complied", "note": "Signed on 2 November 2025."}, headers=headers)

    from app.core.database import async_session_factory, set_company_context
    from app.models.secretarial import SecretarialMeeting, SecretarialS186Entry

    async with async_session_factory() as db:
        await set_company_context(db, company["id"])
        await db.delete(await db.get(SecretarialMeeting, uuid.UUID(ids["august"])))
        await db.delete(await db.get(SecretarialS186Entry, uuid.UUID(ids["loan"])))
        march = SecretarialMeeting(company_id=uuid.UUID(company["id"]), entity_id=uuid.UUID(entity_id), meeting_type="board",
                                   fy=FY, scheduled_at=_at(date(2026, 3, 25)), held_at=_at(date(2026, 3, 25)), status="held",
                                   quorum_met=True)
        db.add(march)
        await db.commit()
        march_id = str(march.id)

    resp = await client.post(f"{API}/secretarial/audits/{audit}/rebuild", headers=headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["rebuilt"]["dropped"] >= 1
    checks = {c["code"]: c for c in body["checks"]}

    count = checks["board.count"]
    assert count["result"] == "complied" and count["auditor_note"].startswith("A fourth meeting"), "the verdict is kept"
    assert [e["date"] for e in count["evidence"]] == ["2025-05-10", "2025-12-20", "2026-03-25"], "the records are read again"
    gone = checks[f"meeting.minutes:{ids['august']}"]
    assert gone["in_records"] is False and gone["result"] == "not_complied", "a check the auditor spoke to stays"
    assert f"meeting.notice:{ids['august']}" not in checks, "an untouched check the records no longer give is dropped"
    assert f"s186:{ids['loan']}" not in checks and checks["s186.none"]["records_result"] == "open"
    assert f"meeting.quorum:{march_id}" in checks


async def test_the_mgt8_certificate_states_each_remark_at_its_item(ctx):
    """Form MGT-8, note: qualification, reservation or adverse remarks are stated at the relevant place(s)."""
    client, company, headers = ctx
    entity_id, ids = await _company(client, company, headers)
    await _publish_packs("annual-return-certificate-mgt8")
    body, checks = await _start(client, headers, entity_id, kind="mgt8")
    audit = body["id"]
    assert body["template"]["usable"] is True
    assert checks["auditors"]["records_result"] == "cannot_tell", "s.139: no auditor recorded"
    assert checks["manual.closure"]["area"] == "B5"

    late = checks[f"item:{ids['mgt7']}"]
    made = await client.post(f"{API}/secretarial/audits/{audit}/observations",
                             json={"check_id": late["id"], "kind": "qualification",
                                   "management_response": "The delay was due to the auditor's late signature."}, headers=headers)
    assert made.status_code == 201, made.text
    assert made.json()["area"] == "B3" and made.json()["body"].startswith("Filed on 10 Dec 2025, 12 days late")
    await client.post(f"{API}/secretarial/audits/{audit}/observations",
                      json={"area": "A", "body": "The return shows the shareholding as at 31 March 2026 as in the register."},
                      headers=headers)
    await client.post(f"{API}/secretarial/audits/{audit}/observations",
                      json={"area": "B12", "body": "Working note: check the KMP list.", "include_in_report": False}, headers=headers)
    wrong = await client.post(f"{API}/secretarial/audits/{audit}/observations",
                              json={"area": "meetings", "body": "x"}, headers=headers)
    assert wrong.status_code == 422, "an MR-3 area is not an item of MGT-8"

    drafted = await client.post(f"{API}/secretarial/audits/{audit}/generate", headers=headers)
    assert drafted.status_code == 201, drafted.text
    assert drafted.json()["missing"] == ["Name of the signatory", "C.P. No.", "UDIN", "Place", "Date"]
    doc = (await client.get(f"{API}/secretarial/documents/{drafted.json()['document_id']}", headers=headers)).json()
    texts = _texts(doc["resolved_blocks"])
    joined = " ".join(texts)
    assert "I have examined the registers" in joined, "a CS signing alone"

    def at(prefix):
        return next(i for i, t in enumerate(texts) if t.startswith(prefix))

    assert at("A. the Annual Return") < at("The return shows the shareholding") < at("B. during the aforesaid")
    assert at("3. filing of forms") < at("Qualification: Filed on 10 Dec 2025") < at("4. calling/ convening")
    assert "Working note" not in joined and "auditor's late signature" not in joined, (
        "a note kept off the report, and the management's response (for the Board's report, s.134(3)(f))"
    )
    pairs = [v for b in doc["resolved_blocks"] for pair in b.get("pairs", []) for v in pair]
    assert "[place]" in pairs and "[cp_no]" in pairs, "an unfilled particular stays visible and stops issue"

    await client.patch(f"{API}/secretarial/audits/{audit}", json={
        "is_firm": True, "auditor_name": "Rao & Associates", "cp_no": "12345", "udin": "F001234A000123456",
        "place": "Pune", "report_date": "2026-09-15"}, headers=headers)
    drafted = await client.post(f"{API}/secretarial/audits/{audit}/generate", headers=headers)
    assert drafted.json()["missing"] == []
    doc = (await client.get(f"{API}/secretarial/documents/{drafted.json()['document_id']}", headers=headers)).json()
    assert "We have examined the registers" in " ".join(_texts(doc["resolved_blocks"]))
    pairs = [v for b in doc["resolved_blocks"] for pair in b.get("pairs", []) for v in pair]
    assert "Pune" in pairs and "15 September 2026" in pairs
    assert (await client.get(f"{API}/secretarial/audits/{audit}", headers=headers)).json()["document_id"] == doc["id"]


async def test_the_mr3_report_lists_the_observations_or_says_nil(ctx):
    """Form MR-3: the observations follow "subject to the following observations"; with none, Nil."""
    client, company, headers = ctx
    entity_id, ids = await _company(client, company, headers)
    await _publish_packs("secretarial-audit-mr3")
    body, checks = await _start(client, headers, entity_id, auditor_name="Meera Kulkarni", membership_no="A12345",
                                cp_no="9876", place="Nashik", report_date="2026-08-10", other_laws="The Factories Act, 1948",
                                specific_events="no specific events or actions having a major bearing on its affairs.")
    audit = body["id"]

    drafted = await client.post(f"{API}/secretarial/audits/{audit}/generate", headers=headers)
    assert drafted.status_code == 201, drafted.text
    assert drafted.json()["missing"] == ["UDIN"]
    doc = (await client.get(f"{API}/secretarial/documents/{drafted.json()['document_id']}", headers=headers)).json()
    texts = _texts(doc["resolved_blocks"])
    opening = next(i for i, t in enumerate(texts) if t.rstrip().endswith("subject to the following observations:"))
    assert texts[opening + 1] == "Nil."
    assert "(vi) The Factories Act, 1948" in texts
    assert "with no Stock Exchange(s)" in " ".join(texts), "an unlisted company: item (ii) is answered, not left blank"

    count = checks["board.count"]
    await client.post(f"{API}/secretarial/audits/{audit}/observations", json={"check_id": count["id"]}, headers=headers)
    await client.post(f"{API}/secretarial/audits/{audit}/observations",
                      json={"area": "filings", "kind": "qualification", "body": "DPT-3 for the year was not filed.",
                            "law_ref": "Rule 16 of the Acceptance of Deposits Rules"}, headers=headers)
    drafted = await client.post(f"{API}/secretarial/audits/{audit}/generate", headers=headers)
    doc = (await client.get(f"{API}/secretarial/documents/{drafted.json()['document_id']}", headers=headers)).json()
    texts = _texts(doc["resolved_blocks"])
    opening = next(i for i, t in enumerate(texts) if t.rstrip().endswith("subject to the following observations:"))
    assert texts[opening + 1].startswith("1. 3 board meeting(s) held in the year.")
    assert texts[opening + 2] == "2. Qualification: DPT-3 for the year was not filed. (Rule 16 of the Acceptance of Deposits Rules)"
    annex = [b for b in doc["resolved_blocks"] if b["type"] == "table"]
    assert annex and annex[-1]["rows"][1][1] == "Forms and returns"


async def test_a_sole_director_opc_is_not_asked_for_meetings_or_quorum(ctx):
    """Proviso to s.173(5): neither that sub-section nor s.174 applies to a One Person Company with one director;
    s.122(4): the director's resolutions are entered in the minute book, signed and dated."""
    client, company, headers = ctx
    entity_id = await _entity(client, headers, name="Wren Analytics (OPC) Pvt Ltd", cin="U72900MH2020OPC500002",
                              entity_class="opc")
    await _person_and_seat(client, headers, entity_id, din="60000009", on="2020-04-01", name="Dev Patel")
    from app.core.database import async_session_factory, set_company_context
    from app.models.secretarial import SecretarialMeeting

    async with async_session_factory() as db:
        await set_company_context(db, company["id"])
        row = SecretarialMeeting(company_id=uuid.UUID(company["id"]), entity_id=uuid.UUID(entity_id), meeting_type="board",
                                 fy=FY, scheduled_at=_at(date(2025, 9, 1)), held_at=_at(date(2025, 9, 1)), status="held",
                                 minutes_signed_on=date(2025, 9, 1), minutes_signed_due_on=date(2025, 10, 1))
        db.add(row)
        await db.commit()
        meeting_id = str(row.id)
    _body, checks = await _start(client, headers, entity_id)
    assert checks["board.count"]["records_result"] == "not_applicable"
    assert f"meeting.quorum:{meeting_id}" not in checks and f"meeting.notice:{meeting_id}" not in checks
    assert checks[f"meeting.minutes:{meeting_id}"]["records_result"] == "complied"
    assert checks["board.size"]["records_result"] == "complied", "s.149(1)(a): one director for an OPC"


async def test_another_company_cannot_see_the_audit(ctx):
    client, _company, headers = ctx
    entity_id = await _entity(client, headers)
    body, _ = await _start(client, headers, entity_id)
    other = await client.post(f"{API}/companies", json={"company_name": "Other Practice", "abbr": "OTP",
                                                         "default_currency": "INR", "country_code": "IN"}, headers=headers)
    assert other.status_code == 201, other.text
    switched = await client.post(f"{API}/auth/switch-company", json={"company_id": other.json()["id"]}, headers=headers)
    theirs = {"Authorization": f"Bearer {switched.json()['access_token']}"}
    assert (await client.get(f"{API}/secretarial/audits/{body['id']}", headers=theirs)).status_code == 404
    assert (await client.get(f"{API}/secretarial/audits", headers=theirs)).json() == []
    resp = await client.post(f"{API}/secretarial/audits", json={"entity_id": entity_id, "fy": FY, "kind": "mgt8"}, headers=theirs)
    assert resp.status_code == 404, resp.text
