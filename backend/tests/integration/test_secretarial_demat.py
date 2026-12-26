"""Integration: demat under Rules 9A and 9B of the Companies (Prospectus and Allotment of Securities)
Rules, 2014.

Rule 9B reaches a private company that is not a small company at a year end from 31 March 2023, with
eighteen months to comply (30 June 2025 for the first year end, after the extension). Small-company
status is judged with the limits in force at each year end, on the year-end paid-up capital and the
preceding year's turnover (s.2(85)), so a Rs 5 crore paid-up company was caught on 31 March 2023
(G.S.R. 700(E) limit Rs 4 crore). Once in force a physical transfer and an offer while
a director still holds physical shares are refused, and PAS-6 falls due every half-year.
"""

import uuid
from datetime import UTC, datetime

import pytest
import pytest_asyncio

pytestmark = pytest.mark.asyncio

API = "/api/v1"
CAPITAL = f"{API}/secretarial/capital"
CR = 10_000_000


@pytest_asyncio.fixture(autouse=True)
async def _schema(ctx):  # noqa: ARG001 - depended on for ordering; it builds the schema
    return None


async def _entity(client, headers, name="Meridian Foods Pvt Ltd", cin="U15100MH2015PTC600001", cls="private") -> str:
    resp = await client.post(
        f"{API}/secretarial/entities",
        json={"entity_name": name, "kind": "company", "entity_class": cls, "cin": cin, "incorporated_on": "2015-04-01"},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


async def _facts(client, headers, entity_id, fy, paid_up_cr, turnover_cr):
    resp = await client.put(
        f"{API}/secretarial/entities/{entity_id}/facts",
        json={"fy": fy, "paid_up_capital": paid_up_cr * CR, "turnover": turnover_cr * CR},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text


async def _caught_2023(client, headers, entity_id, paid_up_cr=5, turnover_cr=30):
    """Not a small company on 31 March 2023: Rs 5 cr paid-up at the year end (over the Rs 4 cr limit of
    G.S.R. 700(E)), with the preceding year's turnover entered, which s.2(85)(ii) reads."""
    await _facts(client, headers, entity_id, "2021-22", paid_up_cr, turnover_cr)
    await _facts(client, headers, entity_id, "2022-23", paid_up_cr, turnover_cr)


async def _demat(client, headers, entity_id) -> dict:
    resp = await client.get(f"{API}/secretarial/entities/{entity_id}/demat", headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


async def _member(client, headers, entity_id, name, folio, shares, **extra) -> str:
    resp = await client.post(
        f"{API}/secretarial/registers/members",
        json={"entity_id": entity_id, "member_name": name, "folio_no": folio, "shares_held": shares, "share_class": "Equity", **extra},
        headers=headers,
    )
    assert resp.status_code in (200, 201), resp.text
    return resp.json()["id"]


async def _held_meeting(company_id: str, entity_id: str) -> str:
    from app.core.database import async_session_factory, set_company_context
    from app.models.secretarial import SecretarialMeeting

    async with async_session_factory() as db:
        await set_company_context(db, company_id)
        meeting = SecretarialMeeting(
            company_id=uuid.UUID(company_id), entity_id=uuid.UUID(entity_id), meeting_type="board",
            title="Board meeting", fy="2026-27",
            scheduled_at=datetime(2026, 7, 10, 11, 0, tzinfo=UTC), held_at=datetime(2026, 7, 10, 11, 0, tzinfo=UTC),
            status="held",
        )
        db.add(meeting)
        await db.commit()
        return str(meeting.id)


async def test_a_company_caught_on_31_march_2023_has_been_bound_since_30_june_2025(ctx):
    client, _company, headers = ctx
    entity_id = await _entity(client, headers)
    await _caught_2023(client, headers, entity_id)

    scope = (await _demat(client, headers, entity_id))["scope"]
    assert (scope["regime"], scope["status"]) == ("rule_9b", "in_force")
    assert scope["comply_by"] == "2025-06-30" and scope["caught_by_year_end"] == "2023-03-31"
    assert "700(E)" in scope["reasons"][0]


async def test_a_company_first_over_the_limit_in_2025_26_has_eighteen_months(ctx):
    client, _company, headers = ctx
    entity_id = await _entity(client, headers)
    for fy in ("2021-22", "2022-23", "2023-24"):
        await _facts(client, headers, entity_id, fy, 1, 10)
    # Rs 150 cr turnover in 2024-25 is over Rs 100 cr even under G.S.R. 880(E); s.2(85)(ii) reads it at
    # the 31 March 2026 year end, so that is the year end that catches the company.
    await _facts(client, headers, entity_id, "2024-25", 1, 150)
    await _facts(client, headers, entity_id, "2025-26", 1, 10)

    scope = (await _demat(client, headers, entity_id))["scope"]
    assert (scope["status"], scope["comply_by"]) == ("upcoming", "2027-09-30")


async def test_missing_figures_are_cannot_tell_and_a_small_company_is_out_of_scope(ctx):
    client, _company, headers = ctx
    unknown = await _entity(client, headers)
    assert (await _demat(client, headers, unknown))["scope"]["status"] == "cannot_tell"

    # Every year from 2022-23 entered, 2021-22 not: the 31 March 2023 test reads 2021-22's turnover,
    # so that is the year named, not the 2022-23 the CS has already filled in.
    gap = await _entity(client, headers, name="Gap Pvt Ltd", cin="U15100MH2015PTC600004")
    for fy in ("2022-23", "2023-24", "2024-25", "2025-26"):
        await _facts(client, headers, gap, fy, 1, 10)
    scope = (await _demat(client, headers, gap))["scope"]
    assert scope["status"] == "cannot_tell"
    assert "not entered: the turnover for FY 2021-22." in scope["reasons"][0], scope["reasons"]

    small = await _entity(client, headers, name="Tiny Pvt Ltd", cin="U15100MH2015PTC600002")
    for fy in ("2021-22", "2022-23", "2023-24", "2024-25", "2025-26"):
        await _facts(client, headers, small, fy, 1, 10)
    assert (await _demat(client, headers, small))["scope"]["status"] == "not_in_scope"

    public = await _entity(client, headers, name="Open Ltd", cin="U15100MH2015PLC600003", cls="public")
    scope = (await _demat(client, headers, public))["scope"]
    assert (scope["regime"], scope["status"]) == ("rule_9a", "in_force")


async def test_the_exclusions_and_the_producer_company_period_read_from_the_gazette(ctx):
    """r.9A(11) (G.S.R. 43(E), 2019): not a Nidhi, a Government company or a wholly owned subsidiary.
    r.9B(2) proviso (G.S.R. 583(E), 2024): a producer company has five years; the 30 June 2025 extension
    (G.S.R. 131(E), 2025) is for a private company "other than a Producer company". An OPC is a
    private company (s.3(1)(c)) and Rule 9B has no wholly-owned-subsidiary exception."""
    client, _company, headers = ctx
    nidhi = await _entity(client, headers, name="Thrift Nidhi Ltd", cin="U65990MH2015PLC600011", cls="nidhi")
    scope = (await _demat(client, headers, nidhi))["scope"]
    assert scope["status"] == "not_applicable" and "11)(a)" in scope["reasons"][0]

    public = await _entity(client, headers, name="Sub Ltd", cin="U15100MH2015PLC600012", cls="public")
    assert (await _demat(client, headers, public))["scope"]["status"] == "in_force"
    resp = await client.put(f"{API}/secretarial/entities/{public}/demat", json={"wholly_owned_subsidiary": True}, headers=headers)
    assert resp.status_code == 200, resp.text
    scope = (await _demat(client, headers, public))["scope"]
    assert scope["status"] == "not_applicable" and "wholly owned subsidiary" in scope["reasons"][0]

    producer = await _entity(client, headers, name="Farmers Producer Co Ltd", cin="U01400MH2015PTC600013", cls="producer")
    await _caught_2023(client, headers, producer)
    scope = (await _demat(client, headers, producer))["scope"]
    assert (scope["regime"], scope["status"], scope["comply_by"]) == ("rule_9b", "upcoming", "2028-03-31")
    assert any("five years" in r for r in scope["reasons"])

    opc = await _entity(client, headers, name="Solo OPC Pvt Ltd", cin="U15100MH2015OPC600014", cls="opc")
    await _caught_2023(client, headers, opc)
    resp = await client.put(f"{API}/secretarial/entities/{opc}/demat", json={"wholly_owned_subsidiary": True}, headers=headers)
    assert resp.status_code == 200, resp.text
    scope = (await _demat(client, headers, opc))["scope"]
    assert (scope["status"], scope["comply_by"]) == ("in_force", "2025-06-30")
    assert not any("confirm" in r for r in scope["reasons"])
    assert any("no exception for a wholly owned subsidiary" in r for r in scope["reasons"])


async def test_once_in_force_a_physical_transfer_is_refused_until_dematerialised(ctx):
    client, company, headers = ctx
    entity_id = await _entity(client, headers)
    await _caught_2023(client, headers, entity_id)
    seller = await _member(client, headers, entity_id, "Priya Sharma", "F-001", 1000)
    resp = await client.post(
        f"{CAPITAL}/transfers",
        json={"entity_id": entity_id, "transferor_member_id": seller, "transferor_name": "Priya Sharma",
              "transferee_name": "Rahul Mehta", "no_of_shares": "300", "consideration": "30000", "executed_on": "2026-07-01"},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    tid = resp.json()["id"]
    held = await _held_meeting(company["id"], entity_id)

    refused = await client.post(f"{CAPITAL}/transfers/{tid}/approve", json={"board_meeting_id": held}, headers=headers)
    assert refused.status_code == 422 and "Rule 9B" in refused.text and "dematerialised" in refused.text

    too_many = await client.patch(f"{API}/secretarial/registers/members/{seller}", json={"demat_shares": 1001}, headers=headers)
    assert too_many.status_code == 422 and "cannot exceed the shares held" in too_many.text
    patch = await client.patch(
        f"{API}/secretarial/registers/members/{seller}", json={"demat_shares": 1000, "depository": "NSDL"}, headers=headers
    )
    assert patch.status_code == 200, patch.text
    approved = await client.post(f"{CAPITAL}/transfers/{tid}/approve", json={"board_meeting_id": held}, headers=headers)
    assert approved.status_code == 200, approved.text


async def test_a_posted_transfer_of_dematerialised_shares_moves_the_demat_holdings(ctx):
    """Once Rule 9B is in force only dematerialised shares may be transferred, so posting moves the
    demat holdings with the shares; reverting moves them back. Before this the seller kept 1,000 in
    demat against 700 held, which the register then refused to save."""
    client, company, headers = ctx
    entity_id = await _entity(client, headers)
    await _caught_2023(client, headers, entity_id)
    seller = await _member(client, headers, entity_id, "Priya Sharma", "F-001", 1000, demat_shares=1000, depository="NSDL")
    buyer = await _member(client, headers, entity_id, "Rahul Mehta", "F-002", 100, demat_shares=100, depository="CDSL")
    resp = await client.post(
        f"{CAPITAL}/transfers",
        json={"entity_id": entity_id, "transferor_member_id": seller, "transferor_name": "Priya Sharma",
              "transferee_member_id": buyer, "transferee_name": "Rahul Mehta", "no_of_shares": "300",
              "consideration": "30000", "executed_on": "2026-07-01"},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    tid = resp.json()["id"]
    held = await _held_meeting(company["id"], entity_id)
    approved = await client.post(f"{CAPITAL}/transfers/{tid}/approve", json={"board_meeting_id": held}, headers=headers)
    assert approved.status_code == 200, approved.text
    posted = await client.post(f"{CAPITAL}/transfers/{tid}/post", json={"issue_certificate": False}, headers=headers)
    assert posted.status_code == 200, posted.text

    async def position():
        rows = (await _demat(client, headers, entity_id))["holders"]
        return {r["member_name"]: (float(r["shares_held"]), float(r["demat_shares"])) for r in rows}

    assert await position() == {"Priya Sharma": (700, 700), "Rahul Mehta": (400, 400)}
    # The seller's row still saves: demat no longer exceeds the holding.
    assert (await client.patch(f"{API}/secretarial/registers/members/{seller}", json={"depository": "CDSL"}, headers=headers)).status_code == 200

    reverted = await client.post(f"{CAPITAL}/transfers/{tid}/revert", json={"reason": "Entered against the wrong folio"}, headers=headers)
    assert reverted.status_code == 200, reverted.text
    assert await position() == {"Priya Sharma": (1000, 1000), "Rahul Mehta": (100, 100)}


async def test_an_offer_waits_for_directors_to_be_in_demat_and_fees_to_be_paid(ctx):
    client, company, headers = ctx
    entity_id = await _entity(client, headers)
    await _caught_2023(client, headers, entity_id)
    person = await client.post(f"{API}/secretarial/persons", json={"full_name": "Anita Rao", "din": "08123402"}, headers=headers)
    person_id = person.json()["id"]
    seat = await client.post(
        f"{API}/secretarial/appointments",
        json={"entity_id": entity_id, "person_id": person_id, "role_type": "director", "appointed_on": "2020-04-01"},
        headers=headers,
    )
    assert seat.status_code == 201, seat.text
    holder = await _member(client, headers, entity_id, "Anita Rao", "F-002", 500, person_id=person_id, demat_shares=200)
    held = await _held_meeting(company["id"], entity_id)
    event = await client.post(
        f"{CAPITAL}/events",
        json={"entity_id": entity_id, "event_type": "right_issue", "title": "Rights issue 2026", "board_meeting_id": held},
        headers=headers,
    )
    assert event.status_code == 201, event.text
    eid = event.json()["id"]

    overview = await _demat(client, headers, entity_id)
    assert any("Anita Rao (director) holds 300 shares in physical form" in g for g in overview["gaps"])

    refused = await client.post(f"{CAPITAL}/events/{eid}/approve", json={}, headers=headers)
    assert refused.status_code == 422 and "Anita Rao (director)" in refused.text

    await client.patch(f"{API}/secretarial/registers/members/{holder}", json={"demat_shares": 500}, headers=headers)
    setup = await client.put(
        f"{API}/secretarial/entities/{entity_id}/demat",
        json={"rta_name": "Link Intime", "depositories": ["NSDL"], "isins": [{"share_class": "Equity", "isin": "INE000A01010"}],
              "fees_paid_up": False},
        headers=headers,
    )
    assert setup.status_code == 200, setup.text
    refused = await client.post(f"{CAPITAL}/events/{eid}/approve", json={}, headers=headers)
    assert refused.status_code == 422 and "fees are in default" in refused.text

    await client.put(f"{API}/secretarial/entities/{entity_id}/demat", json={"fees_paid_up": True, "security_deposit_maintained": True}, headers=headers)
    approved = await client.post(f"{CAPITAL}/events/{eid}/approve", json={}, headers=headers)
    assert approved.status_code == 200, approved.text

    bad = await client.put(f"{API}/secretarial/entities/{entity_id}/demat", json={"isins": [{"share_class": "Equity", "isin": "XYZ"}]}, headers=headers)
    assert bad.status_code == 422


async def test_pas6_reaches_a_private_company_from_its_compliance_date(ctx):
    client, company, headers = ctx
    from app.core.database import async_session_factory, set_company_context
    from app.models.secretarial import SecretarialComplianceRule

    entity_id = await _entity(client, headers)
    await _caught_2023(client, headers, entity_id)
    for code, due in (("PAS-6-H1", {"anchor": "fy_start", "month": 11, "day": 29}), ("PAS-6-H2", {"anchor": "fy_end", "month": 5, "day": 30})):
        async with async_session_factory() as db:
            await set_company_context(db, company["id"])
            rule = SecretarialComplianceRule(company_id=None, code=code, version=2, title=code, due_formula=due,
                                             applicability={"kinds": ["company"]}, is_system=True, review_status="draft")
            db.add(rule)
            await db.commit()
            rid = str(rule.id)
        for status in ("reviewed", "approved"):
            await client.post(f"{API}/secretarial/compliance/rules/{rid}/review", json={"review_status": status}, headers=headers)
        resp = await client.post(
            f"{API}/secretarial/compliance/rules/{rid}/review",
            json={"review_status": "published", "reviewer_name": "A. Reviewer", "reviewed_on": "2026-01-01", "effective_from": "2020-01-01"},
            headers=headers,
        )
        assert resp.status_code == 200, resp.text

    async def codes(fy):
        await client.post(f"{API}/secretarial/compliance/generate", json={"fy": fy, "entity_id": entity_id}, headers=headers)
        items = (await client.get(f"{API}/secretarial/compliance/items", params={"entity_id": entity_id, "fy": fy}, headers=headers)).json()["items"]
        return sorted(i["rule_code"] for i in items)

    # Compliance date 30 June 2025: H2 of 2024-25 (to 31 March 2025) is before it; both halves of 2025-26 are after.
    assert await codes("2024-25") == []
    assert await codes("2025-26") == ["PAS-6-H1", "PAS-6-H2"]


# --- An allotment moves the register of members --------------------------------------
#
# The certificates were cut but each member's shares_held stayed put, so after a rights issue the
# register of members disagreed with the certificates (the seeded Mango showed 55,000 and 45,000
# held against 66,000 and 54,000 on certificate). Under Rule 9B a company issues securities only in
# demat (r.9B(3)), so the shares allotted are credited to the holder's demat holding as well.


async def _approved_event(company_id: str, entity_id: str, event_type: str, allottees: list[dict], **extra) -> str:
    from decimal import Decimal

    from app.core.database import async_session_factory, set_company_context
    from app.models.secretarial import SecretarialCapitalEvent

    meeting_id = await _held_meeting(company_id, entity_id)
    async with async_session_factory() as db:
        await set_company_context(db, company_id)
        event = SecretarialCapitalEvent(
            company_id=uuid.UUID(company_id), entity_id=uuid.UUID(entity_id), event_type=event_type,
            title=f"{event_type} 2026", share_class="Equity", face_value=Decimal("10"), status="approved",
            board_meeting_id=uuid.UUID(meeting_id), allottees=allottees, **extra,
        )
        db.add(event)
        await db.commit()
        return str(event.id)


async def _holdings(company_id: str, entity_id: str) -> dict[str, tuple[float, float | None]]:
    from sqlalchemy import select

    from app.core.database import async_session_factory, set_company_context
    from app.models.secretarial import SecretarialMember

    async with async_session_factory() as db:
        await set_company_context(db, company_id)
        rows = (await db.execute(select(SecretarialMember).where(SecretarialMember.entity_id == uuid.UUID(entity_id)))).scalars()
        return {
            m.member_name: (float(m.shares_held or 0), None if m.demat_shares is None else float(m.demat_shares))
            for m in rows
        }


async def test_a_rights_allotment_under_rule_9b_cuts_no_certificate_and_credits_demat(ctx):
    """r.9B(1)(a): once in force the company issues securities only in demat. So no certificate is
    cut, each allottee's demat holding is credited, and an allottee who is not on the register is
    refused: with no certificate either, their shares would be held by nobody."""
    client, company, headers = ctx
    entity_id = await _entity(client, headers)
    await _caught_2023(client, headers, entity_id)
    priya = await _member(client, headers, entity_id, "Priya Sharma", "F-001", 1000, demat_shares=1000, depository="NSDL")
    await _member(client, headers, entity_id, "Rahul Mehta", "F-002", 500, demat_shares=500, depository="CDSL")
    newcomer = await _member(client, headers, entity_id, "Neha Joshi", "F-003", 0)
    unrecorded = await _member(client, headers, entity_id, "Vikram Rao", "F-004", 400)
    on_register = [
        {"member_id": priya, "name": "Priya Sharma", "shares": "600", "amount": "6000"},
        {"member_id": newcomer, "name": "Neha Joshi", "shares": "200", "amount": "2000"},
        {"member_id": unrecorded, "name": "Vikram Rao", "shares": "100", "amount": "1000"},
    ]
    event_id = await _approved_event(
        company["id"], entity_id, "right_issue", [*on_register, {"name": "Kavita Iyer", "shares": "50", "amount": "500"}]
    )

    refused = await client.post(f"{CAPITAL}/events/{event_id}/allot", json={"allotted_on": "2026-07-15"}, headers=headers)
    assert refused.status_code == 422 and "Kavita Iyer" in refused.text and "under Members" in refused.text, refused.text
    assert (await _holdings(company["id"], entity_id))["Priya Sharma"] == (1000, 1000)  # nothing moved

    fixed = await client.patch(f"{CAPITAL}/events/{event_id}", json={"allottees": on_register}, headers=headers)
    assert fixed.status_code == 200, fixed.text
    resp = await client.post(f"{CAPITAL}/events/{event_id}/allot", json={"allotted_on": "2026-07-15"}, headers=headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["certificates"] == [] and body["not_on_register"] == []
    assert body["event"]["status"] == "allotted" and float(body["event"]["shares_allotted"]) == 900
    certificates = (await client.get(f"{CAPITAL}/certificates", params={"entity_id": entity_id}, headers=headers)).json()
    assert certificates["total"] == 0

    assert await _holdings(company["id"], entity_id) == {
        "Priya Sharma": (1600, 1600),  # credited to her demat holding
        "Rahul Mehta": (500, 500),  # took up nothing
        "Neha Joshi": (200, 200),  # held nothing before, so all of it is in demat
        "Vikram Rao": (500, None),  # his holding was never recorded in demat; it stays unrecorded
    }
    table = (await client.get(f"{CAPITAL}/cap-table", params={"entity_id": entity_id}, headers=headers)).json()
    assert table["source"] == "members" and float(table["total_shares"]) == 2800


async def test_an_allotment_before_demat_cuts_certificates_and_names_who_is_not_on_the_register(ctx):
    """No figures entered, so Rule 9B is not treated as in force: certificates are cut as before,
    and an allottee with no member is named for someone to add."""
    client, company, headers = ctx
    entity_id = await _entity(client, headers)
    priya = await _member(client, headers, entity_id, "Priya Sharma", "F-001", 1000)
    event_id = await _approved_event(company["id"], entity_id, "right_issue", [
        {"member_id": priya, "name": "Priya Sharma", "shares": "600", "amount": "6000"},
        {"name": "Kavita Iyer", "shares": "50", "amount": "500"},
    ])
    resp = await client.post(f"{CAPITAL}/events/{event_id}/allot", json={"allotted_on": "2026-07-15"}, headers=headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert len(body["certificates"]) == 2 and body["not_on_register"] == ["Kavita Iyer"]
    assert await _holdings(company["id"], entity_id) == {"Priya Sharma": (1600, None)}


async def test_an_allotment_before_demat_applies_raises_the_physical_holding_only(ctx):
    """No figures entered, so the scope cannot be told and Rule 9B is not treated as in force:
    the shares allotted go on the register and the demat holding stays as recorded."""
    client, company, headers = ctx
    entity_id = await _entity(client, headers)
    priya = await _member(client, headers, entity_id, "Priya Sharma", "F-001", 1000, demat_shares=200, depository="NSDL")
    event_id = await _approved_event(company["id"], entity_id, "right_issue", [
        {"member_id": priya, "name": "Priya Sharma", "shares": "500", "amount": "5000"},
    ])
    resp = await client.post(f"{CAPITAL}/events/{event_id}/allot", json={"allotted_on": "2026-07-15"}, headers=headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["not_on_register"] == []
    assert await _holdings(company["id"], entity_id) == {"Priya Sharma": (1500, 200)}


async def test_a_completed_buyback_takes_the_shares_off_the_register_and_cuts_no_certificate(ctx):
    """s.68(7): the shares bought back are extinguished. Completing the buy-back used to cut each
    seller a certificate for them and add them to paid-up capital."""
    from decimal import Decimal

    client, company, headers = ctx
    entity_id = await _entity(client, headers)
    await _caught_2023(client, headers, entity_id)
    priya = await _member(client, headers, entity_id, "Priya Sharma", "F-001", 1000, demat_shares=1000, depository="NSDL")
    event_id = await _approved_event(
        company["id"], entity_id, "buyback",
        [{"member_id": priya, "name": "Priya Sharma", "shares": "200", "amount": "6000"}],
        paid_up_before=Decimal("1000000"),
    )
    resp = await client.post(f"{CAPITAL}/events/{event_id}/allot", json={"allotted_on": "2026-07-15"}, headers=headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["certificates"] == []
    assert float(body["event"]["paid_up_after"]) == 998000  # Rs 10,00,000 less 200 x Rs 10
    assert await _holdings(company["id"], entity_id) == {"Priya Sharma": (800, 800)}


# --- Transfers in demat, and dematerialising a certificate --------------------------------


async def test_a_transfer_under_rule_9b_is_made_in_demat_with_no_sh4_and_no_certificate(ctx):
    """s.56(1) asks for an SH-4 except between beneficial owners in a depository's records, and a
    share held in a depository has no distinctive number (s.45 proviso). Once Rule 9B is in force
    every transfer is of that kind."""
    client, company, headers = ctx
    entity_id = await _entity(client, headers)
    await _caught_2023(client, headers, entity_id)
    seller = await _member(client, headers, entity_id, "Priya Sharma", "F-001", 1000, demat_shares=1000, depository="NSDL")
    buyer = await _member(client, headers, entity_id, "Rahul Mehta", "F-002", 100, demat_shares=100, depository="NSDL")
    resp = await client.post(
        f"{CAPITAL}/transfers",
        json={"entity_id": entity_id, "transferor_member_id": seller, "transferee_member_id": buyer,
              "no_of_shares": "300", "consideration": "30000", "executed_on": "2026-07-01",
              "lodged_on": "2026-07-03", "depository_ref": "DIS 0412377"},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    transfer = resp.json()
    assert (transfer["mode"], transfer["instrument_label"], transfer["lodged_on"]) == ("demat", "Demat/1", None)
    assert transfer["depository_ref"] == "DIS 0412377"
    tid = transfer["id"]
    held = await _held_meeting(company["id"], entity_id)
    assert (await client.post(f"{CAPITAL}/transfers/{tid}/approve", json={"board_meeting_id": held}, headers=headers)).status_code == 200

    # A certificate still live for dematerialised shares cannot be surrendered on a demat transfer.
    # Recorded with a 2024 date: a certificate issued after the rule applied would be refused.
    stray = await client.post(
        f"{CAPITAL}/certificates",
        json={"entity_id": entity_id, "member_id": seller, "no_of_shares": "300", "issued_on": "2024-01-10"},
        headers=headers,
    )
    assert stray.status_code == 201, stray.text
    refused = await client.post(f"{CAPITAL}/transfers/{tid}/post", json={"surrender_certificate_id": stray.json()["id"]}, headers=headers)
    assert refused.status_code == 422 and "no certificate to surrender" in refused.text

    posted = await client.post(f"{CAPITAL}/transfers/{tid}/post", json={}, headers=headers)
    assert posted.status_code == 200, posted.text
    assert posted.json()["issued_certificate_id"] is None and posted.json()["distinctive_from"] is None
    live = (await client.get(f"{CAPITAL}/certificates", params={"entity_id": entity_id, "status": "issued"}, headers=headers)).json()
    assert live["total"] == 1  # only the stray one; the transfer cut none
    assert await _holdings(company["id"], entity_id) == {"Priya Sharma": (700, 700), "Rahul Mehta": (400, 400)}

    # The cap table is the register of members, and names the certificate that shouldn't be live.
    table = (await client.get(f"{CAPITAL}/cap-table", params={"entity_id": entity_id}, headers=headers)).json()
    assert table["source"] == "members" and float(table["total_shares"]) == 1100
    assert any("Priya Sharma: certificates for 300 shares are still live" in n for n in table["notes"]), table["notes"]

    reverted = await client.post(f"{CAPITAL}/transfers/{tid}/revert", json={"reason": "Entered against the wrong folio"}, headers=headers)
    assert reverted.status_code == 200, reverted.text
    assert await _holdings(company["id"], entity_id) == {"Priya Sharma": (1000, 1000), "Rahul Mehta": (100, 100)}


async def test_a_transfer_before_demat_applies_is_still_an_sh4(ctx):
    client, _company, headers = ctx
    entity_id = await _entity(client, headers)
    seller = await _member(client, headers, entity_id, "Priya Sharma", "F-001", 1000)
    resp = await client.post(
        f"{CAPITAL}/transfers",
        json={"entity_id": entity_id, "transferor_member_id": seller, "transferee_name": "Rahul Mehta",
              "no_of_shares": "300", "executed_on": "2026-07-01", "lodged_on": "2026-07-03"},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    assert (resp.json()["mode"], resp.json()["instrument_label"], resp.json()["lodged_on"]) == ("physical", "SH-4/1", "2026-07-03")


async def test_dematerialising_a_certificate_cancels_it_and_credits_the_demat_holding(ctx):
    """Recording a demat holding without cancelling the certificate leaves the same shares on paper
    and in demat at once; the action does both, and the cap table then counts them once."""
    client, _company, headers = ctx
    entity_id = await _entity(client, headers)
    await _caught_2023(client, headers, entity_id)
    await client.put(f"{API}/secretarial/entities/{entity_id}/demat", json={"depositories": ["NSDL"]}, headers=headers)
    priya = await _member(client, headers, entity_id, "Priya Sharma", "F-001", 1000)

    async def paper(**body):  # certificates issued in 2019, before Rule 9B reached the company
        return await client.post(f"{CAPITAL}/certificates", json={"entity_id": entity_id, "issued_on": "2019-06-12", **body}, headers=headers)

    first = await paper(member_id=priya, no_of_shares="600")
    second = await paper(member_id=priya, no_of_shares="400")
    assert first.status_code == 201 and second.status_code == 201
    outsider = await paper(holder_name="Kavita Iyer", no_of_shares="50")
    assert outsider.status_code == 201, outsider.text

    done = await client.post(
        f"{CAPITAL}/certificates/{first.json()['id']}/dematerialise",
        json={"dematerialised_on": "2025-06-20", "reference": "DRN 20250001"}, headers=headers,
    )
    assert done.status_code == 200, done.text
    body = done.json()
    assert body["certificate"]["status"] == "cancelled" and "Dematerialised (DRN 20250001)" in body["certificate"]["cancelled_reason"]
    assert float(body["demat_shares"]) == 600
    assert await _holdings(_company["id"], entity_id) == {"Priya Sharma": (1000, 600)}

    table = (await client.get(f"{CAPITAL}/cap-table", params={"entity_id": entity_id}, headers=headers)).json()
    rows = {r["holder_name"]: r for r in table["rows"]}
    assert table["source"] == "members" and float(table["total_shares"]) == 1050  # 1,000 + Kavita's 50
    assert (float(rows["Priya Sharma"]["demat_shares"]), float(rows["Priya Sharma"]["physical_shares"])) == (600, 400)
    assert rows["Priya Sharma"]["certificates"] == 1 and rows["Kavita Iyer"]["member_id"] is None
    assert any("Kavita Iyer" in n and "under Members" in n for n in table["notes"])
    assert not any("still live" in n for n in table["notes"])

    refused = await client.post(f"{CAPITAL}/certificates/{outsider.json()['id']}/dematerialise", json={}, headers=headers)
    assert refused.status_code == 422 and "not on the register of members" in refused.text
    again = await client.post(f"{CAPITAL}/certificates/{first.json()['id']}/dematerialise", json={}, headers=headers)
    assert again.status_code == 422 and "already cancelled" in again.text


async def test_no_certificate_is_issued_by_hand_once_rule_9b_is_in_force(ctx):
    """r.9B(1)(a): the company issues securities only in demat. A certificate dated before the rule
    applied can still be recorded, which is how an existing register is set up; a lost one can still
    be replaced over the same numbers."""
    client, _company, headers = ctx
    entity_id = await _entity(client, headers)
    await _caught_2023(client, headers, entity_id)  # in force after 30 June 2025
    priya = await _member(client, headers, entity_id, "Priya Sharma", "F-001", 1000)

    refused = await client.post(f"{CAPITAL}/certificates", json={"entity_id": entity_id, "member_id": priya, "no_of_shares": "100"}, headers=headers)
    assert refused.status_code == 422, refused.text
    assert "Rule 9B is in force" in refused.text and "r.9B(1)(a)" in refused.text and "30 June 2025" in refused.text
    after = await client.post(
        f"{CAPITAL}/certificates", json={"entity_id": entity_id, "member_id": priya, "no_of_shares": "100", "issued_on": "2025-07-01"},
        headers=headers,
    )
    assert after.status_code == 422  # the day after the compliance date
    on_the_day = await client.post(
        f"{CAPITAL}/certificates", json={"entity_id": entity_id, "member_id": priya, "no_of_shares": "100", "issued_on": "2025-06-30"},
        headers=headers,
    )
    assert on_the_day.status_code == 201, on_the_day.text  # still within the time to comply

    old = await client.post(
        f"{CAPITAL}/certificates", json={"entity_id": entity_id, "member_id": priya, "no_of_shares": "900", "issued_on": "2019-06-12"},
        headers=headers,
    )
    assert old.status_code == 201, old.text
    replaced = await client.post(f"{CAPITAL}/certificates/{old.json()['id']}/cancel", json={"reason": "Lost in transit"}, headers=headers)
    assert replaced.status_code == 200 and replaced.json()["replacement"]["distinctive_from"] == old.json()["distinctive_from"]

    # A company the rule has not reached issues certificates as before.
    open_co = await _entity(client, headers, name="Tiny Pvt Ltd", cin="U15100MH2015PTC600002")
    for fy in ("2021-22", "2022-23", "2023-24", "2024-25", "2025-26"):
        await _facts(client, headers, open_co, fy, 1, 10)
    holder = await _member(client, headers, open_co, "Rahul Mehta", "F-001", 100)
    fine = await client.post(f"{CAPITAL}/certificates", json={"entity_id": open_co, "member_id": holder, "no_of_shares": "100"}, headers=headers)
    assert fine.status_code == 201, fine.text

    # Rule 9A: an unlisted public company has been bound since 2 October 2018.
    public = await _entity(client, headers, name="Open Ltd", cin="U15100MH2015PLC600003", cls="public")
    refused = await client.post(f"{CAPITAL}/certificates", json={"entity_id": public, "holder_name": "A Holder", "no_of_shares": "10"}, headers=headers)
    assert refused.status_code == 422 and "Rule 9A is in force" in refused.text and "2 October 2018" in refused.text
