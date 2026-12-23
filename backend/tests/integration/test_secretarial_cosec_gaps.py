"""Integration: the annual review sheet, appointment document bundle, meeting extras, KYC tracker,
KMP-vacancy / rotation rules, the year-end capital position, letterhead choice and Excel exports.

Each test pins something a Company Secretary does by hand today.
"""

import io
import uuid
import zipfile
from datetime import UTC, date, datetime, timedelta

import pytest
import pytest_asyncio

from tests.integration.test_secretarial_compliance import API, _entity, _publish, _rule
from tests.integration.test_secretarial_event_filings import (
    _all_items,
    _event_rows,
    _held_meeting_and_event,
    _person_and_seat,
)
from tests.integration.test_secretarial_governance import _publish_packs, _when

pytestmark = pytest.mark.asyncio

FY = "2025-26"
DOCX = b"PK"


@pytest_asyncio.fixture(autouse=True)
async def _schema(ctx):  # noqa: ARG001
    return None


async def _meeting(client, headers, entity_id, *, kind="board", days=-30, items=None, final="held"):
    scheduled = (datetime.now(UTC) + timedelta(days=days)).replace(microsecond=0)
    resp = await client.post(
        f"{API}/secretarial/meetings",
        json={"entity_id": entity_id, "meeting_type": kind, "scheduled_at": scheduled.isoformat(), "venue": "Registered office"},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    mid = resp.json()["id"]
    if items is not None:
        put = await client.put(f"{API}/secretarial/meetings/{mid}/agenda", json=items, headers=headers)
        assert put.status_code == 200, put.text
    return mid


# --- Review sheet ----------------------------------------------------------------------


async def test_the_review_sheet_gathers_the_year_and_says_what_looks_wrong(ctx):
    client, company, headers = ctx
    entity_id = await _entity(client, headers)
    await _person_and_seat(client, headers, entity_id, din="30000001", on="2020-04-01", name="Old Hand")
    await _person_and_seat(client, headers, entity_id, din="30000002", on="2025-08-01", name="New Face")

    resp = await client.get(
        f"{API}/secretarial/compliance/review-sheet", params={"entity_id": entity_id, "fy": FY}, headers=headers
    )
    assert resp.status_code == 200, resp.text
    sheet = resp.json()
    assert {d["name"] for d in sheet["directors"]} == {"Old Hand", "New Face"}
    assert [d["name"] for d in sheet["appointed_in_year"]] == ["New Face"], "only the one appointed in the year"
    assert any("DIR-12" == t["form"] for t in sheet["timeline"]), "the timeline names the form a change may need"
    texts = " ".join(c["text"] for c in sheet["checks"])
    assert "board meeting" in texts and "No AGM" in texts and "No statutory auditor" in texts
    assert "No financial figures" in texts, "a missing number is called out, not left blank"

    docx = await client.get(
        f"{API}/secretarial/compliance/review-sheet/download",
        params={"entity_id": entity_id, "fy": FY, "fmt": "docx"},
        headers=headers,
    )
    assert docx.status_code == 200 and docx.content[:2] == DOCX
    assert 'filename="' in docx.headers["content-disposition"]


async def test_the_review_sheet_counts_board_meetings_and_the_gap_between_them(ctx):
    client, company, headers = ctx
    entity_id = await _entity(client, headers)
    for i in range(3):
        await _person_and_seat(client, headers, entity_id, din=f"3100000{i}", on="2019-04-01", name=f"Dir {i}")
    from app.core.database import async_session_factory, set_company_context
    from app.models.secretarial import SecretarialMeeting

    async with async_session_factory() as db:
        await set_company_context(db, company["id"])
        for n, held in enumerate((datetime(2025, 5, 10, 11, tzinfo=UTC), datetime(2025, 11, 20, 11, tzinfo=UTC)), start=1):
            db.add(
                SecretarialMeeting(
                    company_id=uuid.UUID(company["id"]), entity_id=uuid.UUID(entity_id), meeting_type="board",
                    serial_no=n, fy=FY, scheduled_at=held, held_at=held, status="held",
                )
            )
        await db.commit()
    sheet = (
        await client.get(f"{API}/secretarial/compliance/review-sheet", params={"entity_id": entity_id, "fy": FY}, headers=headers)
    ).json()
    assert len(sheet["board_meetings"]) == 2 and sheet["board_meeting_gaps_days"] == [194]
    texts = " ".join(c["text"] for c in sheet["checks"])
    assert "Only 2 board meeting" in texts and "194 days apart" in texts


# --- Appointment bundle ------------------------------------------------------------------


async def test_appointing_a_director_can_generate_every_paper_from_the_one_record(ctx):
    client, company, headers = ctx
    entity_id = await _entity(client, headers)
    await _publish_packs("director-appointment", "dir-2-consent", "dir-8", "mbp-1")
    _, seat_id = await _person_and_seat(client, headers, entity_id, din="40000001", on="2026-07-15", name="Asha Rao")

    resp = await client.post(f"{API}/secretarial/appointments/{seat_id}/document-bundle", headers=headers)
    assert resp.status_code == 201, resp.text
    body = resp.json()
    titles = sorted(d["title"] for d in body["documents"])
    assert len(titles) == 6 and body["skipped"] == []
    assert any("DIR-2 consent" in t for t in titles) and any("MBP-1" in t for t in titles) and any("DIR-8" in t for t in titles)
    assert all("Asha Rao" in t for t in titles)

    doc = body["documents"][0]["id"]
    html = await client.get(f"{API}/secretarial/documents/{doc}/download", params={"fmt": "html"}, headers=headers)
    assert html.status_code == 200 and "Asha Rao" in html.text and "40000001" in html.text


async def test_a_template_not_yet_published_is_skipped_with_the_reason_not_fatal(ctx):
    client, company, headers = ctx
    entity_id = await _entity(client, headers)
    await _publish_packs("director-appointment")  # the others are left unpublished
    _, seat_id = await _person_and_seat(client, headers, entity_id, din="40000002", on="2026-07-15")
    resp = await client.post(f"{API}/secretarial/appointments/{seat_id}/document-bundle", headers=headers)
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert len(body["documents"]) == 3
    assert {s["pack"] for s in body["skipped"]} >= {"dir-2-consent", "dir-8", "mbp-1"}


# --- Letterhead --------------------------------------------------------------------------


async def test_the_letterhead_can_be_the_company_the_firm_or_blank(ctx):
    client, company, headers = ctx
    entity_id = await _entity(client, headers, name="Kestrel Components Pvt Ltd")
    await _publish_packs("director-appointment")
    _, seat_id = await _person_and_seat(client, headers, entity_id, din="40000003", on="2026-07-15")
    bundle = (await client.post(f"{API}/secretarial/appointments/{seat_id}/document-bundle", headers=headers)).json()
    doc = bundle["documents"][0]["id"]

    async def page(mode: str) -> str:
        r = await client.get(f"{API}/secretarial/documents/{doc}/download", params={"fmt": "html", "letterhead": mode}, headers=headers)
        assert r.status_code == 200, r.text
        return r.text

    company_page = await page("company")
    assert "Kestrel Components Pvt Ltd" in company_page.split("<h1>")[0]
    assert "Kestrel Components Pvt Ltd" not in (await page("none")).split("<h1>")[0], "blank for pre-printed paper"
    assert "Company Secretaries" in await page("firm")


# --- Meeting extras ----------------------------------------------------------------------


async def test_the_usual_items_are_suggested_once_and_not_repeated(ctx):
    client, company, headers = ctx
    entity_id = await _entity(client, headers)
    first = await _meeting(client, headers, entity_id, days=20)
    added = await client.post(f"{API}/secretarial/meetings/{first}/suggest-agenda", headers=headers)
    assert added.status_code == 200, added.text
    titles = [i["title"] for i in added.json()]
    assert any("MBP-1" in t for t in titles) and any("DIR-8" in t for t in titles), "first meeting of the year"
    assert not any("previous meeting" in t for t in titles), "nothing to confirm yet"
    assert all(i["source"] == "predefined" for i in added.json())

    again = await client.post(f"{API}/secretarial/meetings/{first}/suggest-agenda", headers=headers)
    assert again.json() == [], "a second press adds nothing"
    agenda = (await client.get(f"{API}/secretarial/meetings/{first}/agenda", headers=headers)).json()
    assert [a["seq"] for a in agenda] == list(range(1, len(agenda) + 1))

    agm = await _meeting(client, headers, entity_id, kind="agm", days=60)
    agm_titles = [i["title"] for i in (await client.post(f"{API}/secretarial/meetings/{agm}/suggest-agenda", headers=headers)).json()]
    assert any("financial statements" in t for t in agm_titles) and any("Auditors" in t for t in agm_titles)


async def test_shorter_notice_consent_summary_and_one_zip(ctx):
    client, company, headers = ctx
    entity_id = await _entity(client, headers)
    await _publish_packs("board-meeting", "shorter-notice-consent")
    for i in range(2):
        await _person_and_seat(client, headers, entity_id, din=f"5000000{i}", on="2019-04-01", name=f"Dir {i}")
    mid = await _meeting(client, headers, entity_id, days=3, items=[{"title": "Approve the budget", "resolution_kind": "ordinary"}])

    consent = await client.post(f"{API}/secretarial/meetings/{mid}/shorter-notice-consent", headers=headers)
    assert consent.status_code == 201, consent.text
    assert "shorter notice" in consent.json()["title"].lower()

    pack = await client.post(f"{API}/secretarial/meetings/{mid}/generate-pack", json={}, headers=headers)
    assert pack.status_code == 200, pack.text

    summary = await client.get(f"{API}/secretarial/meetings/{mid}/summary", headers=headers)
    assert summary.status_code == 200 and summary.content[:2] == DOCX

    bundle = await client.get(f"{API}/secretarial/meetings/{mid}/papers.zip", params={"letterhead": "none"}, headers=headers)
    assert bundle.status_code == 200 and bundle.headers["content-type"] == "application/zip"
    names = zipfile.ZipFile(io.BytesIO(bundle.content)).namelist()
    assert names[0].startswith("00-meeting-summary") and len(names) >= 5, names
    assert all(n.endswith(".docx") for n in names)


async def test_a_zip_with_no_papers_says_so(ctx):
    client, company, headers = ctx
    entity_id = await _entity(client, headers)
    mid = await _meeting(client, headers, entity_id, days=10)
    resp = await client.get(f"{API}/secretarial/meetings/{mid}/papers.zip", headers=headers)
    assert resp.status_code == 422 and "No papers" in resp.text


# --- KYC tracker ---------------------------------------------------------------------------


async def test_the_kyc_tracker_lists_each_director_once_across_companies(ctx):
    client, company, headers = ctx
    first = await _entity(client, headers, name="Alpha Pvt Ltd", cin="U29100MH2016PTC500001")
    second = await _entity(client, headers, name="Beta Pvt Ltd", cin="U29100MH2016PTC500002")
    person_id, _ = await _person_and_seat(client, headers, first, din="60000001", on="2020-04-01", name="Shared Director")
    await client.post(
        f"{API}/secretarial/appointments",
        json={"entity_id": second, "person_id": person_id, "role_type": "director", "appointed_on": "2021-04-01"},
        headers=headers,
    )
    await _person_and_seat(client, headers, second, din="60000002", on="2020-04-01", name="Beta Only")
    verified = await client.patch(
        f"{API}/secretarial/persons/{person_id}",
        json={"kyc_status": "verified", "kyc_verified_on": "2026-06-01"},
        headers=headers,
    )
    assert verified.status_code == 200, verified.text

    rows = (await client.get(f"{API}/secretarial/kyc-tracker", headers=headers)).json()
    shared = [r for r in rows if r["name"] == "Shared Director"]
    assert len(shared) == 1 and shared[0]["companies"] == ["Alpha Pvt Ltd", "Beta Pvt Ltd"]
    assert rows[0]["name"] == "Beta Only", "pending ones come before verified ones"
    only_pending = (await client.get(f"{API}/secretarial/kyc-tracker", params={"status": "pending"}, headers=headers)).json()
    assert [r["name"] for r in only_pending] == ["Beta Only"]
    by_company = (await client.get(f"{API}/secretarial/kyc-tracker", params={"search": "beta"}, headers=headers)).json()
    assert {r["name"] for r in by_company} == {"Shared Director", "Beta Only"}


# --- KMP vacancy and rotation --------------------------------------------------------------


async def test_a_key_managerial_post_left_empty_starts_a_six_month_clock(ctx):
    client, company, headers = ctx
    entity_id = await _entity(client, headers, entity_class="public")
    await _publish(client, headers, await _rule(company["id"], "KMP-VACANCY", due=None, title="Fill KMP vacancy"))
    person = await client.post(f"{API}/secretarial/persons", json={"full_name": "C. F. Officer"}, headers=headers)
    assert person.status_code == 201, person.text
    seat = await client.post(
        f"{API}/secretarial/appointments",
        json={"entity_id": entity_id, "person_id": person.json()["id"], "role_type": "kmp",
              "designation": "Chief Financial Officer", "appointed_on": "2025-04-01"},
        headers=headers,
    )
    assert seat.status_code == 201, seat.text
    ended = await client.post(
        f"{API}/secretarial/appointments/{seat.json()['id']}/cease",
        json={"ceased_on": "2026-08-31", "cessation_reason": "resigned"},
        headers=headers,
    )
    assert ended.status_code == 200, ended.text
    [row] = _event_rows(await _all_items(client, headers, entity_id), "KMP-VACANCY")
    assert row["due_on"] == "2027-02-28", "six calendar months, not 180 days"


async def test_the_rotation_rule_and_kmp_rule_ship_in_the_catalogue():
    import json
    import pathlib

    seed = pathlib.Path(__file__).resolve().parents[2] / "data" / "seeds" / "secretarial_compliance_rules.json"
    codes = {r["code"]: r for r in json.loads(seed.read_text(encoding="utf-8"))}
    assert codes["RETIRE-BY-ROTATION"]["basis"] == "fy" and codes["KMP-VACANCY"]["basis"] == "event"
    from app.services.secretarial.events import EVENT_RULES

    assert EVENT_RULES["KMP-VACANCY"].months == 6


# --- Capital position ------------------------------------------------------------------------


async def test_the_year_end_position_takes_off_allotments_made_after_the_year(ctx):
    client, company, headers = ctx
    entity_id = await _entity(client, headers)
    from decimal import Decimal

    from app.core.database import async_session_factory, set_company_context
    from app.models.secretarial import SecretarialCapitalEvent, SecretarialMember

    async with async_session_factory() as db:
        await set_company_context(db, company["id"])
        cid, eid = uuid.UUID(company["id"]), uuid.UUID(entity_id)
        db.add(SecretarialMember(company_id=cid, entity_id=eid, member_name="Founder", folio_no="F1", shares_held=Decimal(10_000), share_class="Equity"))
        db.add(SecretarialCapitalEvent(company_id=cid, entity_id=eid, event_type="private_placement", title="During", status="allotted",
                                       shares_allotted=Decimal(1_000), allotted_on=date(2025, 9, 1)))
        db.add(SecretarialCapitalEvent(company_id=cid, entity_id=eid, event_type="private_placement", title="After", status="allotted",
                                       shares_allotted=Decimal(500), allotted_on=date(2026, 5, 1)))
        await db.commit()
    resp = await client.get(f"{API}/secretarial/capital/position", params={"entity_id": entity_id, "fy": FY}, headers=headers)
    assert resp.status_code == 200, resp.text
    pos = resp.json()
    assert float(pos["closing_shares"]) == 9_500, "10,000 today less the 500 allotted after 31 March 2026"
    assert float(pos["allotted_in_year"]) == 1_000 and float(pos["opening_shares"]) == 8_500
    assert [e["title"] for e in pos["events"]] == ["During"]


# --- Excel -------------------------------------------------------------------------------------


async def test_the_calendar_and_a_register_export_as_excel(ctx):
    client, company, headers = ctx
    entity_id = await _entity(client, headers)
    await _publish(client, headers, await _rule(company["id"], "DIR-12", due=None, title="Particulars of directors"))
    await _person_and_seat(client, headers, entity_id, din="70000001", on="2026-07-15")

    cal = await client.get(f"{API}/secretarial/compliance/export", params={"entity_id": entity_id}, headers=headers)
    assert cal.status_code == 200 and cal.content[:2] == DOCX and cal.headers["content-type"].endswith("spreadsheetml.sheet")
    import openpyxl

    ws = openpyxl.load_workbook(io.BytesIO(cal.content)).active
    assert [c.value for c in ws[1]][:3] == ["Company", "FY", "Obligation"]
    assert any("Meera Nair appointed" in str(ws.cell(r, 3).value) for r in range(2, ws.max_row + 1))

    reg = await client.get(f"{API}/secretarial/registers/members/export", params={"entity_id": entity_id, "fmt": "xlsx"}, headers=headers)
    assert reg.status_code == 200, reg.text
    assert reg.content[:2] == DOCX and reg.headers["content-disposition"].endswith('.xlsx"')
