"""Integration: the three Phase-5 gaps docs/SECRETARIAL_VERIFY.md admitted to.

Each was a place where the register could describe something the product could not
actually do:

* a transfer surrenders a whole certificate, and the refusal told the user to
  "split the certificate first" — with no split function anywhere in the codebase;
* an allotment cut the certificates and stopped, so PAS-3 had to be remembered by
  hand, which is the commonest way a good allotment becomes a late-filing penalty;
* an ESOP grant was modelled but exercise was not, so options could never become
  shares.

The distinctive-number assertions are the point of the first two. A distinctive
number identifies a *share*, not the paper it is evidenced by, so a split must
divide a range without touching the pool, and an allotment must draw from it.
"""

import uuid
from datetime import date
from decimal import Decimal

import pytest
import pytest_asyncio

pytestmark = pytest.mark.asyncio

API = "/api/v1"


@pytest_asyncio.fixture(autouse=True)
async def _schema(ctx):  # noqa: ARG001 — depended on for ordering; it builds the schema
    return None


async def _entity(client, headers) -> str:
    resp = await client.post(f"{API}/secretarial/bootstrap", headers=headers)
    assert resp.status_code == 200, resp.text
    resp = await client.get(f"{API}/secretarial/entities", headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()["items"][0]["id"]


async def _certificate(client, headers, entity_id: str, shares: int, holder: str) -> dict:
    resp = await client.post(
        f"{API}/secretarial/capital/certificates",
        json={
            "entity_id": entity_id,
            "no_of_shares": str(shares),
            "share_class": "Equity",
            "holder_name": holder,
            "face_value": "10",
        },
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


# --- Splitting a certificate -------------------------------------------------------


async def test_a_split_divides_the_range_without_touching_the_pool(ctx):
    """The shares have not moved or ceased to exist — only the paper changed — so no
    distinctive number is drawn from the pool or returned to it."""
    client, _company, headers = ctx
    entity_id = await _entity(client, headers)

    original = await _certificate(client, headers, entity_id, 1000, "Priya Sharma")
    assert original["distinctive_from"] == 1
    assert original["distinctive_to"] == 1000

    resp = await client.post(
        f"{API}/secretarial/capital/certificates/{original['id']}/split",
        json={"no_of_shares": "300", "reason": "Transferring 300 shares to Rahul Mehta"},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()

    assert body["cancelled"]["status"] == "cancelled"
    assert "Transferring 300" in body["cancelled"]["cancelled_reason"]

    moving, remainder = body["split_off"], body["remainder"]
    assert Decimal(moving["no_of_shares"]) == 300
    assert Decimal(remainder["no_of_shares"]) == 700
    # Contiguous halves of the original range, and nothing outside it.
    assert (moving["distinctive_from"], moving["distinctive_to"]) == (1, 300)
    assert (remainder["distinctive_from"], remainder["distinctive_to"]) == (301, 1000)
    assert moving["issue_type"] == "split"
    # Same holder: a split is not a transfer.
    assert moving["holder_name"] == remainder["holder_name"] == "Priya Sharma"

    # The next certificate issued still starts at 1001 — the split consumed nothing.
    fresh = await _certificate(client, headers, entity_id, 50, "New Subscriber")
    assert fresh["distinctive_from"] == 1001


async def test_a_split_that_would_leave_nothing_behind_is_refused(ctx):
    client, _company, headers = ctx
    entity_id = await _entity(client, headers)
    cert = await _certificate(client, headers, entity_id, 500, "Priya Sharma")

    for shares in ("500", "800"):
        resp = await client.post(
            f"{API}/secretarial/capital/certificates/{cert['id']}/split",
            json={"no_of_shares": shares},
            headers=headers,
        )
        assert resp.status_code == 422, resp.text
        assert "nothing behind" in resp.text or "covers" in resp.text


async def test_a_cancelled_certificate_cannot_be_split(ctx):
    client, _company, headers = ctx
    entity_id = await _entity(client, headers)
    cert = await _certificate(client, headers, entity_id, 500, "Priya Sharma")
    cancel = await client.post(
        f"{API}/secretarial/capital/certificates/{cert['id']}/cancel",
        json={"reason": "Lost in the post", "reissue": False},
        headers=headers,
    )
    assert cancel.status_code == 200, cancel.text

    resp = await client.post(
        f"{API}/secretarial/capital/certificates/{cert['id']}/split",
        json={"no_of_shares": "100"},
        headers=headers,
    )
    assert resp.status_code == 422, resp.text
    assert "cancelled" in resp.text


async def test_the_partial_transfer_refusal_now_names_a_real_way_out(ctx):
    """The message used to end "Split the certificate first" with no such function
    in the codebase. It now names the two numbers and where to do it."""
    from app.services.secretarial import capital

    assert hasattr(capital, "split_certificate"), "the error message promises this exists"


# --- An allotment raises the filing it makes due -----------------------------------


async def test_allotting_a_rights_issue_prepares_pas_3_with_its_own_deadline(ctx):
    """s.39(4): the return of allotment is due within thirty days of the allotment —
    a clock the FY sweep has nothing to compute from, which is why the filing needs
    a due date of its own."""
    from sqlalchemy import select

    from app.core.database import async_session_factory, set_company_context
    from app.models.secretarial import SecretarialCapitalEvent, SecretarialMeeting

    client, company, headers = ctx
    entity_id = await _entity(client, headers)

    # An allotment needs a resolution behind it, and a meeting that has happened.
    async with async_session_factory() as db:
        await set_company_context(db, company["id"])
        meeting = SecretarialMeeting(
            company_id=uuid.UUID(company["id"]),
            entity_id=uuid.UUID(entity_id),
            meeting_type="board",
            title="Board meeting to allot rights shares",
            fy="2025-26",
            scheduled_at=date(2026, 6, 1),
            status="held",
        )
        db.add(meeting)
        await db.flush()
        event = SecretarialCapitalEvent(
            company_id=uuid.UUID(company["id"]),
            entity_id=uuid.UUID(entity_id),
            event_type="right_issue",
            title="Rights issue of 20,000 equity shares",
            share_class="Equity",
            face_value=Decimal("10"),
            price_per_share=Decimal("25"),
            status="approved",
            board_meeting_id=meeting.id,
            allottees=[{"name": "Priya Sharma", "shares": "20000", "amount": "500000"}],
        )
        db.add(event)
        await db.commit()
        event_id = str(event.id)

    resp = await client.post(
        f"{API}/secretarial/capital/events/{event_id}/allot",
        json={"allotted_on": "2026-06-24"},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text

    filings = await client.get(
        f"{API}/secretarial/filings", params={"entity_id": entity_id}, headers=headers
    )
    assert filings.status_code == 200, filings.text
    pas3 = [f for f in filings.json()["items"] if f["form_code"] == "PAS-3"]
    assert len(pas3) == 1, filings.json()["items"]
    assert pas3[0]["status"] == "prepared"  # prepared, not filed — MCA is manual
    assert pas3[0]["due_on"] == "2026-07-24"  # allotment + 30 days
    assert pas3[0]["capital_event_id"] == event_id
    assert pas3[0]["srn"] is None

    # Idempotent: nothing here should be able to produce two PAS-3 rows for one
    # allotment, because a firm seeing two has to work out which is real.
    async with async_session_factory() as db:
        await set_company_context(db, company["id"])
        from app.models.secretarial import SecretarialFiling

        rows = (
            await db.execute(
                select(SecretarialFiling).where(
                    SecretarialFiling.capital_event_id == uuid.UUID(event_id)
                )
            )
        ).scalars().all()
        assert len(rows) == 1, [r.form_code for r in rows]


@pytest.mark.parametrize(
    ("event_type", "cited"),
    [("private_placement", "s.42(8)"), ("preferential_allotment", "rule 13(1)"), ("right_issue", None)],
)
async def test_pas_3_is_due_in_fifteen_days_for_a_private_placement_or_preferential_issue(ctx, event_type, cited):
    """s.42(8), as substituted in 2017: an allotment on private placement files its return of
    allotment within fifteen days, and rule 13(1) of the Share Capital Rules puts a preferential issue
    under s.42. Rule 12(1)'s thirty days is for every other allotment, such as a rights issue."""
    from app.core.database import async_session_factory, set_company_context
    from app.models.secretarial import SecretarialCapitalEvent, SecretarialMeeting

    client, company, headers = ctx
    entity_id = await _entity(client, headers)
    async with async_session_factory() as db:
        await set_company_context(db, company["id"])
        meeting = SecretarialMeeting(
            company_id=uuid.UUID(company["id"]), entity_id=uuid.UUID(entity_id), meeting_type="board",
            title="Board meeting to allot shares", fy="2025-26", scheduled_at=date(2026, 6, 1), status="held",
        )
        db.add(meeting)
        await db.flush()
        event = SecretarialCapitalEvent(
            company_id=uuid.UUID(company["id"]), entity_id=uuid.UUID(entity_id), event_type=event_type,
            title="Allotment of 4,000 equity shares", share_class="Equity", face_value=Decimal("10"),
            price_per_share=Decimal("50"), status="approved", board_meeting_id=meeting.id,
            allottees=[{"name": "Seed Fund LLP", "shares": "4000", "amount": "200000"}],
        )
        db.add(event)
        await db.commit()
        event_id = str(event.id)

    resp = await client.post(
        f"{API}/secretarial/capital/events/{event_id}/allot", json={"allotted_on": "2026-06-24"}, headers=headers
    )
    assert resp.status_code == 200, resp.text
    filings = (await client.get(f"{API}/secretarial/filings", params={"entity_id": entity_id}, headers=headers)).json()["items"]
    pas3 = [f for f in filings if f["form_code"] == "PAS-3"]
    assert len(pas3) == 1, pas3
    if cited:
        assert pas3[0]["due_on"] == "2026-07-09", pas3  # allotment + 15 days
        assert cited in (pas3[0]["notes"] or "")
    else:
        assert pas3[0]["due_on"] == "2026-07-24", pas3  # allotment + 30 days


async def test_mgt_14_for_a_preferential_issue_runs_from_the_special_resolution(ctx):
    """s.117(1): MGT-14 within thirty days of passing the special resolution (s.62(1)(c)), which the
    general meeting passes before the allotment. It used to be dated thirty days from the allotment,
    after the real deadline. With no held general meeting linked there is no date to count from, so
    none is given and the note says what to link."""
    from datetime import UTC, datetime

    from app.core.database import async_session_factory, set_company_context
    from app.models.secretarial import SecretarialCapitalEvent, SecretarialMeeting

    client, company, headers = ctx
    entity_id = await _entity(client, headers)
    async with async_session_factory() as db:
        await set_company_context(db, company["id"])
        board = SecretarialMeeting(
            company_id=uuid.UUID(company["id"]), entity_id=uuid.UUID(entity_id), meeting_type="board",
            title="Board meeting", fy="2026-27", scheduled_at=datetime(2026, 4, 20, 5, 30, tzinfo=UTC),
            held_at=datetime(2026, 4, 20, 5, 30, tzinfo=UTC), status="held",
        )
        egm = SecretarialMeeting(
            company_id=uuid.UUID(company["id"]), entity_id=uuid.UUID(entity_id), meeting_type="egm",
            title="EGM for the preferential issue", fy="2026-27",
            # 1 am in India on 10 May is still 9 May in UTC: the date counted from is India's.
            scheduled_at=datetime(2026, 5, 9, 19, 30, tzinfo=UTC), held_at=datetime(2026, 5, 9, 19, 30, tzinfo=UTC),
            status="held",
        )
        db.add_all([board, egm])
        await db.flush()
        ids = {}
        for key, general in (("linked", egm.id), ("unlinked", None)):
            event = SecretarialCapitalEvent(
                company_id=uuid.UUID(company["id"]), entity_id=uuid.UUID(entity_id), event_type="preferential_allotment",
                title=f"Preferential issue ({key})", share_class="Equity", face_value=Decimal("10"),
                price_per_share=Decimal("50"), status="draft", board_meeting_id=board.id, general_meeting_id=general,
                allottees=[{"name": "Seed Fund LLP", "shares": "4000", "amount": "200000"}],
            )
            db.add(event)
            await db.flush()
            ids[key] = str(event.id)
        await db.commit()

    async def returns(event_id):
        items = (await client.get(f"{API}/secretarial/filings", params={"entity_id": entity_id}, headers=headers)).json()["items"]
        return {f["form_code"]: f for f in items if f["capital_event_id"] == event_id}

    for key in ids:
        resp = await client.post(f"{API}/secretarial/capital/events/{ids[key]}/approve", json={}, headers=headers)
        assert resp.status_code == 200, resp.text
    # Approval: the special resolution has been passed, so MGT-14 is due now, before any allotment.
    linked = await returns(ids["linked"])
    assert set(linked) == {"MGT-14"} and linked["MGT-14"]["due_on"] == "2026-06-09", linked  # 10 May + 30
    assert "2026-05-10" in linked["MGT-14"]["notes"] and "s.117(1)" in linked["MGT-14"]["notes"]
    assert await returns(ids["unlinked"]) == {}

    for key in ids:
        resp = await client.post(
            f"{API}/secretarial/capital/events/{ids[key]}/allot", json={"allotted_on": "2026-07-20"}, headers=headers
        )
        assert resp.status_code == 200, resp.text
    linked = await returns(ids["linked"])
    assert linked["MGT-14"]["due_on"] == "2026-06-09"  # not raised again, and not moved to the allotment
    assert linked["PAS-3"]["due_on"] == "2026-08-04"  # 15 days from the allotment (rule 13(1), s.42(8))
    unlinked = await returns(ids["unlinked"])
    assert unlinked["MGT-14"]["due_on"] is None and "link the meeting" in unlinked["MGT-14"]["notes"], unlinked


async def test_an_esop_grant_raises_no_return_of_allotment(ctx):
    """A grant is not an allotment. Options become shares on exercise, and PAS-3
    falls due then — raising one at grant would put a deadline on the calendar that
    the Act does not impose."""
    from app.services.secretarial.capital import _ALLOTMENT_FILINGS

    assert "esop_grant" not in _ALLOTMENT_FILINGS
    assert "dividend" not in _ALLOTMENT_FILINGS
    # A buy-back is not an allotment either - it never raises PAS-3 - but completing one starts
    # its own returns: SH-11 within thirty days and SH-15 within seven.
    assert _ALLOTMENT_FILINGS["buyback"] == ("SH-11", "SH-15")
    assert "PAS-3" not in _ALLOTMENT_FILINGS["buyback"]
    assert _ALLOTMENT_FILINGS["right_issue"] == ("PAS-3",)
    # A preferential allotment rests on a special resolution, so s.117(3)(a) applies
    # on top of the return of allotment: from the resolution's date, not the allotment's
    # (_SPECIAL_RESOLUTION_EVENTS; test_secretarial_mgt14_capital).
    assert _ALLOTMENT_FILINGS["preferential_allotment"] == ("PAS-3",)


# --- ESOP exercise: options become shares ------------------------------------------


async def _esop_grant(client, company, headers, entity_id: str, options: int = 10000) -> str:
    from app.core.database import async_session_factory, set_company_context
    from app.models.secretarial import SecretarialCapitalEvent

    async with async_session_factory() as db:
        await set_company_context(db, company["id"])
        grant = SecretarialCapitalEvent(
            company_id=uuid.UUID(company["id"]),
            entity_id=uuid.UUID(entity_id),
            event_type="esop_grant",
            title="ESOP 2026 Scheme",
            share_class="Equity",
            shares_offered=Decimal(options),
            face_value=Decimal("10"),
            price_per_share=Decimal("15"),
            status="approved",
        )
        db.add(grant)
        await db.commit()
        return str(grant.id)


async def test_exercising_options_issues_shares_at_the_grant_price(ctx):
    """Phase 5 modelled the grant and stopped, so options could never become shares.
    Exercise is where s.62(1)(b) actually bites: a grant confers a right to
    subscribe, and nothing exists until somebody takes it up."""
    client, company, headers = ctx
    entity_id = await _entity(client, headers)
    grant_id = await _esop_grant(client, company, headers, entity_id)

    resp = await client.post(
        f"{API}/secretarial/capital/events/{grant_id}/exercise",
        json={
            "exercised_on": "2026-08-15",
            "exercises": [
                {"name": "Anita Rao", "shares": "2000", "amount": "30000"},
                {"name": "Vikram Nair", "shares": "1500", "amount": "22500"},
            ],
        },
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()

    exercise = body["exercise"]
    assert exercise["event_type"] == "esop_exercise"
    assert exercise["status"] == "allotted"
    assert exercise["parent_event_id"] == grant_id
    assert Decimal(exercise["shares_allotted"]) == 3500
    # The price is the grant's. An option is a right to subscribe at that price, so
    # letting the exercise carry its own would let it disagree with its own scheme.
    assert Decimal(exercise["price_per_share"]) == 15

    # One certificate per person who exercised, with real distinctive numbers.
    certs = body["certificates"]
    assert len(certs) == 2
    assert {c["holder_name"] for c in certs} == {"Anita Rao", "Vikram Nair"}
    assert sum(Decimal(c["no_of_shares"]) for c in certs) == 3500
    # Neither is a member yet, so no holding moved: the response says who has to be entered.
    assert body["not_on_register"] == ["Anita Rao", "Vikram Nair"]
    ranges = sorted((c["distinctive_from"], c["distinctive_to"]) for c in certs)
    assert ranges[0][0] == 1
    assert ranges[0][1] + 1 == ranges[1][0], ranges  # contiguous, no gap

    # And PAS-3 falls due here rather than at grant.
    filings = await client.get(
        f"{API}/secretarial/filings", params={"entity_id": entity_id}, headers=headers
    )
    pas3 = [f for f in filings.json()["items"] if f["form_code"] == "PAS-3"]
    assert len(pas3) == 1, filings.json()["items"]
    assert pas3[0]["due_on"] == "2026-09-14"  # 15 Aug + 30 days
    assert pas3[0]["capital_event_id"] == exercise["id"]


async def test_a_scheme_cannot_be_over_exercised(ctx):
    """More shares than options granted would be an allotment with no authority
    behind it."""
    client, company, headers = ctx
    entity_id = await _entity(client, headers)
    grant_id = await _esop_grant(client, company, headers, entity_id, options=5000)

    first = await client.post(
        f"{API}/secretarial/capital/events/{grant_id}/exercise",
        json={"exercised_on": "2026-08-15", "exercises": [{"name": "Anita Rao", "shares": "4000"}]},
        headers=headers,
    )
    assert first.status_code == 200, first.text

    over = await client.post(
        f"{API}/secretarial/capital/events/{grant_id}/exercise",
        json={"exercised_on": "2026-09-15", "exercises": [{"name": "Vikram Nair", "shares": "2000"}]},
        headers=headers,
    )
    assert over.status_code == 422, over.text
    assert "5000" in over.text and "4000" in over.text

    # Exactly the remainder is fine — the limit is the grant, not a round number.
    exact = await client.post(
        f"{API}/secretarial/capital/events/{grant_id}/exercise",
        json={"exercised_on": "2026-09-15", "exercises": [{"name": "Vikram Nair", "shares": "1000"}]},
        headers=headers,
    )
    assert exact.status_code == 200, exact.text


async def test_only_an_esop_grant_can_be_exercised(ctx):
    """A rights issue is not a scheme, and saying so plainly beats a 500."""
    from app.core.database import async_session_factory, set_company_context
    from app.models.secretarial import SecretarialCapitalEvent

    client, company, headers = ctx
    entity_id = await _entity(client, headers)
    async with async_session_factory() as db:
        await set_company_context(db, company["id"])
        event = SecretarialCapitalEvent(
            company_id=uuid.UUID(company["id"]),
            entity_id=uuid.UUID(entity_id),
            event_type="right_issue",
            title="Rights issue",
            status="approved",
        )
        db.add(event)
        await db.commit()
        event_id = str(event.id)

    resp = await client.post(
        f"{API}/secretarial/capital/events/{event_id}/exercise",
        json={"exercised_on": "2026-08-15", "exercises": [{"name": "X", "shares": "10"}]},
        headers=headers,
    )
    assert resp.status_code == 422, resp.text
    assert "right_issue" in resp.text
