"""Integration: handing a managed client's records to their own account.

A practice onboards a client who is not yet a customer, so the firm's tenant holds the
entity. When the client signs up, ownership moves to them -- by an *offer* the firm makes
and a *code* the client presents, never by the firm pushing records into a tenant.

These run on the ordinary integration schema, which has **no row-level security**, so they
prove the business rules: what moves, what does not, what refuses, and that a failure moves
nothing. Whether the database permits the move at all is a different question and is asked
by ``tests/rls`` (see ``test_rls_ownership.py``), which re-runs this file against a
migrated database as the restricted application role.
"""

import uuid
from datetime import UTC, date, datetime, timedelta

import pytest
import pytest_asyncio

pytestmark = pytest.mark.asyncio

API = "/api/v1"
PW = "Passw0rd!xyz"
NAME = "Sunrise Textiles Pvt Ltd"
CIN = "U17110MH2019PTC000111"

_ROLES = (
    "Company Secretary",
    "Delegated CS Secretarial",
    "Delegated CS Observer",
    "Delegated CS Facts",
    "Delegated CS Reports",
    "Delegated CS Ledger",
    "Delegated CS Banking",
    "Delegated CA Bookkeeping",
    "Plain User",
)


@pytest_asyncio.fixture(autouse=True)
async def _roles_seeded(ctx):  # noqa: ARG001 — depended on for ordering; it builds the schema
    """The ctx fixture seeds only "System Manager". Accepting a handover writes an
    engagement that projects delegated roles into the new tenant, and
    ``user_roles.role`` is a real FK to ``roles.name``, so they must exist first."""
    from sqlalchemy import select

    from app.core.database import async_session_factory
    from app.models.core import Role, RolePermission

    async with async_session_factory() as db:
        existing = set((await db.execute(select(Role.name))).scalars().all())
        for name in _ROLES:
            if name not in existing:
                db.add(Role(name=name, is_system=True))
        await db.flush()
        # What the firm's people hold once they are working inside the client's tenant.
        db.add(
            RolePermission(
                role="Delegated CS Secretarial",
                doctype="Secretarial Entity",
                company_id=None,
                can_read=True,
                can_write=True,
                can_create=True,
                can_report=True,
            )
        )
        # A CS can work an entity but not remove it -- which is why offering one to be
        # handed over is gated on "delete", the permission that actually describes it.
        db.add(
            RolePermission(
                role="Company Secretary",
                doctype="Secretarial Entity",
                company_id=None,
                can_read=True,
                can_write=True,
                can_create=True,
                can_report=True,
            )
        )
        await db.commit()


# --- helpers -----------------------------------------------------------------------


async def _company(client, headers, name: str, abbr: str) -> dict:
    resp = await client.post(
        f"{API}/companies",
        json={"company_name": name, "abbr": abbr, "default_currency": "INR", "country_code": "IN"},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _login(client, admin_headers, email: str, company_id: str, roles=("System Manager",)):
    resp = await client.post(
        f"{API}/users",
        json={
            "email": email,
            "first_name": "Staff",
            "password": PW,
            "default_company_id": company_id,
            "roles": list(roles),
        },
        headers=admin_headers,
    )
    assert resp.status_code == 201, resp.text
    login = await client.post(f"{API}/auth/login", json={"email": email, "password": PW})
    assert login.status_code == 200, login.text
    return resp.json(), {"Authorization": f"Bearer {login.json()['access_token']}"}


async def _receiver(client, admin_headers, email="owner@sunrise.example", name=NAME, abbr="SUNT"):
    """The client's own, brand-new tenant and a login inside it."""
    company = await _company(client, admin_headers, name, abbr)
    user, headers = await _login(client, admin_headers, email, company["id"])
    return {"company": company, "user": user, "headers": headers}


async def _person(client, headers, name: str, din: str, pan: str | None = None) -> str:
    resp = await client.post(
        f"{API}/secretarial/persons",
        json={"full_name": name, "din": din, "pan": pan},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


async def _appoint(client, headers, entity_id: str, person_id: str) -> str:
    resp = await client.post(
        f"{API}/secretarial/appointments",
        json={
            "entity_id": entity_id,
            "person_id": person_id,
            "role_type": "director",
            "appointed_on": "2020-04-01",
        },
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


async def _entity(client, headers, name=NAME, cin=CIN) -> str:
    resp = await client.post(
        f"{API}/secretarial/entities",
        json={"entity_name": name, "kind": "company", "entity_class": "private", "cin": cin},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


async def _managed_client(client, headers, firm_id: str, *, name=NAME, cin=CIN) -> dict:
    """A client the firm carries: an entity, two directors, and enough statutory history
    -- an obligation with a reminder, a board meeting with an agenda item and an
    attendance row -- that the child tables with no entity column of their own are
    exercised too. Those are the ones a naive "every table with entity_id" move strands."""
    from app.core.database import async_session_factory, set_company_context
    from app.models.secretarial import (
        SecretarialAgendaItem,
        SecretarialAttendance,
        SecretarialComplianceItem,
        SecretarialComplianceReminder,
        SecretarialMeeting,
    )

    entity_id = await _entity(client, headers, name, cin)
    priya = await _person(client, headers, "Priya Sharma", "11111111", "ABCPS1234D")
    rahul = await _person(client, headers, "Rahul Mehta", "22222222")
    await _appoint(client, headers, entity_id, priya)
    await _appoint(client, headers, entity_id, rahul)

    async with async_session_factory() as db:
        await set_company_context(db, firm_id)
        firm = uuid.UUID(firm_id)
        item = SecretarialComplianceItem(
            company_id=firm,
            entity_id=uuid.UUID(entity_id),
            rule_code="AGM",
            title="AGM for FY 2025-26",
            fy="2025-26",
            due_on=date(2026, 9, 30),
            status="upcoming",
        )
        meeting = SecretarialMeeting(
            company_id=firm,
            entity_id=uuid.UUID(entity_id),
            meeting_type="board",
            title="Board meeting",
            fy="2025-26",
            scheduled_at=date(2026, 6, 1),
            status="held",
        )
        db.add_all([item, meeting])
        await db.flush()
        db.add_all(
            [
                SecretarialComplianceReminder(
                    company_id=firm, item_id=item.id, offset_days=7, status="sent"
                ),
                SecretarialAgendaItem(
                    company_id=firm, meeting_id=meeting.id, seq=1, title="Approve accounts"
                ),
                SecretarialAttendance(
                    company_id=firm,
                    meeting_id=meeting.id,
                    person_id=uuid.UUID(priya),
                    status="present",
                ),
            ]
        )
        await db.commit()
        item_id, meeting_id = str(item.id), str(meeting.id)
    return {
        "entity_id": entity_id,
        "priya": priya,
        "rahul": rahul,
        "item_id": item_id,
        "meeting_id": meeting_id,
    }


async def _offer(client, headers, entity_id: str, name: str = NAME, **overrides):
    return await client.post(
        f"{API}/secretarial/entities/{entity_id}/transfer-offers",
        json={"confirm_entity_name": name, **overrides},
        headers=headers,
    )


async def _issued(client, headers, entity_id: str, **overrides) -> dict:
    resp = await _offer(client, headers, entity_id, **overrides)
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _accept(client, headers, code: str):
    return await client.post(
        f"{API}/secretarial/transfer-offers/accept", json={"code": code}, headers=headers
    )


async def _preview(client, headers, code: str):
    return await client.post(
        f"{API}/secretarial/transfer-offers/preview", json={"code": code}, headers=headers
    )


async def _count(model, company_id: str, **where) -> int:
    """How many rows this tenant can see. The context is set explicitly: under real
    row-level security a session with none sees nothing, and "nothing" would read as
    "left behind: 0" -- a pass that proves the opposite of what it claims."""
    from sqlalchemy import func, select

    from app.core.database import async_session_factory, set_company_context

    async with async_session_factory() as db:
        await set_company_context(db, company_id)
        stmt = (
            select(func.count()).select_from(model).where(model.company_id == uuid.UUID(company_id))
        )
        for column, value in where.items():
            stmt = stmt.where(getattr(model, column) == value)
        return await db.scalar(stmt)


async def _row(model, row_id: str, company_id: str):
    """One row as ``company_id`` sees it -- None if that tenant cannot see it."""
    from app.core.database import async_session_factory, set_company_context

    async with async_session_factory() as db:
        await set_company_context(db, company_id)
        return await db.get(model, uuid.UUID(row_id))


# --- The offer ---------------------------------------------------------------------


async def test_an_offer_moves_nothing_and_shows_its_code_only_once(ctx):
    from app.models.secretarial import SecretarialAppointment, SecretarialEntity

    client, firm, headers = ctx
    seeded = await _managed_client(client, headers, firm["id"])
    entity_id = seeded["entity_id"]

    # Typing the name back is the confirmation step.
    wrong = await _offer(client, headers, entity_id, name="Sunrise")
    assert wrong.status_code == 422, wrong.text

    issued = await _issued(client, headers, entity_id, message="Welcome to your own account")
    assert issued["code"] and issued["status"] == "pending"
    assert issued["entity_name"] == NAME

    # Nothing has moved: it is still the firm's, with all of its records.
    entity = await _row(SecretarialEntity, entity_id, firm["id"])
    assert str(entity.company_id) == firm["id"]
    assert await _count(SecretarialAppointment, firm["id"], entity_id=uuid.UUID(entity_id)) == 2

    # The code is returned here and nowhere else: only its hash is stored.
    listed = await client.get(f"{API}/secretarial/transfer-offers", headers=headers)
    assert listed.status_code == 200, listed.text
    rows = listed.json()["items"]
    assert [r["id"] for r in rows] == [issued["id"]]
    assert "code" not in rows[0] and "code_hash" not in rows[0]


async def test_offering_needs_the_delete_permission(ctx):
    """Handing a client over removes the entity from the firm, and that is what the
    permission describes. A Company Secretary can work an entity but not remove one."""
    client, firm, headers = ctx
    seeded = await _managed_client(client, headers, firm["id"])
    _user, cs = await _login(
        client, headers, "cs@firm.example", firm["id"], roles=("Company Secretary",)
    )
    resp = await _offer(client, cs, seeded["entity_id"])
    assert resp.status_code == 403, resp.text


async def test_an_offer_is_refused_where_it_could_not_be_carried_out(ctx):
    client, firm, headers = ctx
    # Bootstrap creates the tenant's own entity only while it has none, so it goes first.
    boot = await client.post(f"{API}/secretarial/bootstrap", headers=headers)
    assert boot.status_code == 200, boot.text
    seeded = await _managed_client(client, headers, firm["id"])
    entity_id = seeded["entity_id"]

    # A handover can never leave write access to the client's books behind.
    resp = await _offer(client, headers, entity_id, financial_access="ledger_write")
    assert resp.status_code == 422, resp.text

    # The tenant's own company is not a managed client.
    own = next(
        e
        for e in (await client.get(f"{API}/secretarial/entities", headers=headers)).json()["items"]
        if e["id"] != entity_id
    )
    resp = await _offer(client, headers, own["id"], name=own["entity_name"])
    assert resp.status_code == 422, resp.text
    assert "own company" in resp.text

    # One open offer per entity: two live codes for one set of records would let two
    # accounts each believe they were about to receive it.
    await _issued(client, headers, entity_id)
    again = await _offer(client, headers, entity_id)
    assert again.status_code == 422, again.text
    assert "open handover offer" in again.text


async def test_a_live_engagement_on_the_entity_blocks_the_offer(ctx):
    """Otherwise the new owner inherits a grant they never made."""
    client, firm, headers = ctx
    seeded = await _managed_client(client, headers, firm["id"])
    ca = await _company(client, headers, "CA Firm Co", "CAFM")
    ca_user, _ = await _login(client, headers, "ca@example.com", ca["id"])

    grant = await client.post(
        f"{API}/secretarial/engagements",
        json={
            "entity_id": seeded["entity_id"],
            "firm_company_id": ca["id"],
            "grant_to_user_ids": [ca_user["id"]],
        },
        headers=headers,
    )
    assert grant.status_code == 201, grant.text

    resp = await _offer(client, headers, seeded["entity_id"])
    assert resp.status_code == 422, resp.text
    assert "engagement" in resp.text


async def test_only_the_offering_account_can_withdraw_and_a_new_offer_can_follow(ctx):
    client, firm, headers = ctx
    seeded = await _managed_client(client, headers, firm["id"])
    receiver = await _receiver(client, headers)
    issued = await _issued(client, headers, seeded["entity_id"])

    stranger = await client.post(
        f"{API}/secretarial/transfer-offers/{issued['id']}/withdraw", headers=receiver["headers"]
    )
    # 403 on the bare integration schema, where the row is visible to everyone; 404 under
    # real row-level security, where another tenant cannot see the offer at all -- which is
    # the better answer, since it does not even confirm that the offer exists.
    assert stranger.status_code in (403, 404), stranger.text
    still_open = (await client.get(f"{API}/secretarial/transfer-offers", headers=headers)).json()["items"]
    assert [o["status"] for o in still_open] == ["pending"]

    withdrawn = await client.post(
        f"{API}/secretarial/transfer-offers/{issued['id']}/withdraw", headers=headers
    )
    assert withdrawn.status_code == 200, withdrawn.text
    assert withdrawn.json()["status"] == "withdrawn"

    # A withdrawn code is dead...
    dead = await _accept(client, receiver["headers"], issued["code"])
    assert dead.status_code == 404, dead.text
    # ...and withdrawing frees the entity for a fresh offer.
    fresh = await _issued(client, headers, seeded["entity_id"])
    assert fresh["code"] != issued["code"]


# --- Accepting ---------------------------------------------------------------------


async def test_accepting_moves_the_entity_and_everything_hanging_off_it(ctx):
    from app.models.secretarial import (
        SecretarialAgendaItem,
        SecretarialAppointment,
        SecretarialAttendance,
        SecretarialComplianceItem,
        SecretarialComplianceReminder,
        SecretarialEntity,
        SecretarialMeeting,
    )

    client, firm, headers = ctx
    seeded = await _managed_client(client, headers, firm["id"])
    entity_id = uuid.UUID(seeded["entity_id"])
    receiver = await _receiver(client, headers)
    to = receiver["company"]["id"]

    issued = await _issued(client, headers, seeded["entity_id"])
    resp = await _accept(client, receiver["headers"], issued["code"])
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["entity_id"] == seeded["entity_id"]
    assert body["engagement_id"]
    assert "suspend or end" in body["message"]
    assert body["moved"]["secretarial_entities"] == 1

    entity = await _row(SecretarialEntity, seeded["entity_id"], to)
    assert str(entity.company_id) == to

    # Every kind of row, including the ones with no entity column of their own -- the
    # assertion a half-move would fail.
    for model, where, expected in (
        (SecretarialAppointment, {"entity_id": entity_id}, 2),
        (SecretarialComplianceItem, {"entity_id": entity_id}, 1),
        (SecretarialMeeting, {"entity_id": entity_id}, 1),
        (SecretarialComplianceReminder, {}, 1),
        (SecretarialAgendaItem, {}, 1),
        (SecretarialAttendance, {}, 1),
    ):
        assert await _count(model, to, **where) == expected, model.__name__
        assert await _count(model, firm["id"], **where) == 0, f"{model.__name__} left behind"

    # The firm cannot open it any more, as owner.
    gone = await client.get(f"{API}/secretarial/entities/{seeded['entity_id']}", headers=headers)
    assert gone.status_code == 404, gone.text


async def test_the_client_gets_their_own_copy_of_the_people_and_the_firm_keeps_none_it_needs_no_longer(
    ctx,
):
    from sqlalchemy import select

    from app.core.database import async_session_factory, set_company_context
    from app.models.secretarial import SecretarialAppointment, SecretarialAttendance, SecretarialPerson

    client, firm, headers = ctx
    seeded = await _managed_client(client, headers, firm["id"])
    receiver = await _receiver(client, headers)
    to = receiver["company"]["id"]

    issued = await _issued(client, headers, seeded["entity_id"])
    resp = await _accept(client, receiver["headers"], issued["code"])
    assert resp.status_code == 200, resp.text
    assert resp.json()["persons_copied"] == 2
    assert resp.json()["persons_reused"] == 0

    async with async_session_factory() as db:
        await set_company_context(db, to)
        owned = (
            (await db.execute(select(SecretarialPerson).where(SecretarialPerson.company_id == uuid.UUID(to))))
            .scalars()
            .all()
        )
        assert {p.full_name for p in owned} == {"Priya Sharma", "Rahul Mehta"}
        priya = next(p for p in owned if p.full_name == "Priya Sharma")
        # A copy is faithful: identity crosses, the firm's contact link does not.
        assert priya.din == "11111111" and priya.pan == "ABCPS1234D"
        assert str(priya.id) != seeded["priya"], "the client must not share the firm's row"

        # Appointments and attendance point at the client's copy, not the firm's.
        appointments = (
            (await db.execute(select(SecretarialAppointment).where(SecretarialAppointment.company_id == uuid.UUID(to))))
            .scalars()
            .all()
        )
        assert {a.person_id for a in appointments} == {p.id for p in owned}
        attendance = (
            (await db.execute(select(SecretarialAttendance).where(SecretarialAttendance.company_id == uuid.UUID(to))))
            .scalars()
            .all()
        )
        assert [a.person_id for a in attendance] == [priya.id]

    # Nothing in the firm's tenant uses those directors any more, so it keeps none of
    # them: holding a client's people after handing the client over defeats the point.
    assert await _count(SecretarialPerson, firm["id"]) == 0
    assert resp.json()["persons_copied"] == 2


async def test_a_director_the_firm_still_uses_elsewhere_stays_with_the_firm(ctx):
    """One person is one record per tenant, and the same director sits on several of a
    firm's clients. Handing over one client must not delete them from the others."""
    from app.models.secretarial import SecretarialPerson

    client, firm, headers = ctx
    seeded = await _managed_client(client, headers, firm["id"])
    other = await _entity(client, headers, "Other Client Pvt Ltd", "U99999MH2018PTC000999")
    await _appoint(client, headers, other, seeded["priya"])

    receiver = await _receiver(client, headers)
    issued = await _issued(client, headers, seeded["entity_id"])
    resp = await _accept(client, receiver["headers"], issued["code"])
    assert resp.status_code == 200, resp.text

    # Priya remains the firm's (she is still on the other client); Rahul was only here.
    assert await _count(SecretarialPerson, firm["id"]) == 1
    kept = await _row(SecretarialPerson, seeded["priya"], firm["id"])
    assert kept is not None and str(kept.company_id) == firm["id"]
    assert await _row(SecretarialPerson, seeded["rahul"], firm["id"]) is None
    assert await _count(SecretarialPerson, receiver["company"]["id"]) == 2


async def test_a_person_the_client_already_holds_is_reused_not_duplicated(ctx):
    from app.models.secretarial import SecretarialAppointment, SecretarialPerson

    client, firm, headers = ctx
    seeded = await _managed_client(client, headers, firm["id"])
    receiver = await _receiver(client, headers)
    to = receiver["company"]["id"]

    # The client's account already knows Priya, by the same DIN.
    theirs = await _person(client, receiver["headers"], "Priya S.", "11111111")

    issued = await _issued(client, headers, seeded["entity_id"])
    resp = await _accept(client, receiver["headers"], issued["code"])
    assert resp.status_code == 200, resp.text
    assert resp.json()["persons_reused"] == 1
    assert resp.json()["persons_copied"] == 1

    # Two people in the client's tenant, not three; and Priya's appointment uses theirs.
    assert await _count(SecretarialPerson, to) == 2
    from sqlalchemy import select

    from app.core.database import async_session_factory, set_company_context

    async with async_session_factory() as db:
        await set_company_context(db, to)
        priya_appointment = await db.scalar(
            select(SecretarialAppointment).where(
                SecretarialAppointment.company_id == uuid.UUID(to),
                SecretarialAppointment.person_id == uuid.UUID(theirs),
            )
        )
    assert priya_appointment is not None


async def test_the_firm_keeps_working_through_an_engagement_the_client_can_end(ctx):
    from app.models.secretarial import Engagement, PracticeClientIndex
    from app.core.database import async_session_factory, set_company_context

    client, firm, headers = ctx
    seeded = await _managed_client(client, headers, firm["id"])
    receiver = await _receiver(client, headers)
    to = receiver["company"]["id"]
    # A separate member of the firm. The admin cannot stand in: creating a company makes its
    # creator a System Manager there, so it could always switch in and prove nothing.
    staff, staff_headers = await _login(client, headers, "staff@firm.example", firm["id"])

    async with async_session_factory() as db:
        await set_company_context(db, firm["id"])
        db.add(
            PracticeClientIndex(
                company_id=uuid.UUID(firm["id"]),
                entity_id=uuid.UUID(seeded["entity_id"]),
                owner_company_id=uuid.UUID(firm["id"]),
                relationship_type="managed",
                entity_name=NAME,
                entity_kind="company",
            )
        )
        await db.commit()

    issued = await _issued(client, headers, seeded["entity_id"], grant_to_user_ids=[staff["id"]])
    assert issued["keep_access"] is True
    resp = await _accept(client, receiver["headers"], issued["code"])
    assert resp.status_code == 200, resp.text
    engagement_id = resp.json()["engagement_id"]

    engagement = await _row(Engagement, engagement_id, to)
    assert engagement.status == "active"
    assert str(engagement.client_company_id) == to
    assert str(engagement.firm_company_id) == firm["id"]
    assert engagement.initiated_by == "firm"
    assert engagement.financial_access == "none"
    assert "Delegated CS Secretarial" in (engagement.projected_roles or [])

    # The roster row follows: it is a delegated client now, owned by the client's tenant.
    from sqlalchemy import select

    async with async_session_factory() as db:
        await set_company_context(db, firm["id"])
        roster = await db.scalar(
            select(PracticeClientIndex).where(
                PracticeClientIndex.entity_id == uuid.UUID(seeded["entity_id"])
            )
        )
    assert roster.relationship_type == "delegated"
    assert str(roster.owner_company_id) == to
    assert str(roster.engagement_id) == engagement_id

    # The firm can still open the entity -- now as a delegate, inside the client's tenant.
    switched = await client.post(
        f"{API}/auth/switch-company", json={"company_id": to}, headers=staff_headers
    )
    assert switched.status_code == 200, switched.text
    delegate = {"Authorization": f"Bearer {switched.json()['access_token']}"}
    opened = await client.get(f"{API}/secretarial/entities/{seeded['entity_id']}", headers=delegate)
    assert opened.status_code == 200, opened.text

    # And the client is in control: ending the engagement takes that access away.
    ended = await client.post(
        f"{API}/secretarial/engagements/{engagement_id}/end",
        json={"ended_reason": "Changing advisers"},
        headers=receiver["headers"],
    )
    assert ended.status_code == 200, ended.text
    refused = await client.post(
        f"{API}/auth/switch-company", json={"company_id": to}, headers=staff_headers
    )
    assert refused.status_code == 403, refused.text


async def test_a_clean_handoff_leaves_the_firm_nothing(ctx):
    """A client changing advisers is entitled to a clean hand-off, and the firm should
    not be able to prevent it."""
    from sqlalchemy import select

    from app.core.database import async_session_factory, set_company_context
    from app.models.secretarial import Engagement, PracticeClientIndex

    client, firm, headers = ctx
    seeded = await _managed_client(client, headers, firm["id"])
    receiver = await _receiver(client, headers)

    async with async_session_factory() as db:
        await set_company_context(db, firm["id"])
        db.add(
            PracticeClientIndex(
                company_id=uuid.UUID(firm["id"]),
                entity_id=uuid.UUID(seeded["entity_id"]),
                owner_company_id=uuid.UUID(firm["id"]),
                relationship_type="managed",
                entity_name=NAME,
                entity_kind="company",
            )
        )
        await db.commit()

    issued = await _issued(client, headers, seeded["entity_id"], keep_access=False)
    preview = await _preview(client, receiver["headers"], issued["code"])
    assert preview.status_code == 200, preview.text
    assert preview.json()["firm_keeps_access"] is False
    assert "no access" in preview.json()["access_summary"]

    resp = await _accept(client, receiver["headers"], issued["code"])
    assert resp.status_code == 200, resp.text
    assert resp.json()["engagement_id"] is None
    assert "no longer has access" in resp.json()["message"]

    to = receiver["company"]["id"]
    assert await _count_engagements(seeded["entity_id"], to) == 0
    assert await _count_engagements(seeded["entity_id"], firm["id"]) == 0
    async with async_session_factory() as db:
        await set_company_context(db, firm["id"])
        roster = await db.scalar(
            select(PracticeClientIndex).where(
                PracticeClientIndex.entity_id == uuid.UUID(seeded["entity_id"])
            )
        )
        assert roster.onboarding_state == "exited" and roster.billable is False
        assert roster.active_to is not None
        assert await db.scalar(select(Engagement.id).limit(1)) is None


async def _count_engagements(entity_id: str, company_id: str) -> int:
    from sqlalchemy import func, select

    from app.core.database import async_session_factory, set_company_context
    from app.models.secretarial import Engagement

    async with async_session_factory() as db:
        await set_company_context(db, company_id)
        return await db.scalar(
            select(func.count()).select_from(Engagement).where(Engagement.entity_id == uuid.UUID(entity_id))
        )


async def test_the_firms_own_work_stays_with_the_firm(ctx):
    """A task is the firm's workload about a client and an approval is its own
    maker-checker record. Neither is the client's statutory record."""
    from app.models.secretarial import SecretarialTask

    client, firm, headers = ctx
    seeded = await _managed_client(client, headers, firm["id"])
    task = await client.post(
        f"{API}/secretarial/tasks",
        json={"title": "Chase the DSC renewal", "entity_id": seeded["entity_id"]},
        headers=headers,
    )
    assert task.status_code == 201, task.text

    receiver = await _receiver(client, headers)
    issued = await _issued(client, headers, seeded["entity_id"])
    assert (await _accept(client, receiver["headers"], issued["code"])).status_code == 200

    assert await _count(SecretarialTask, firm["id"]) == 1
    assert await _count(SecretarialTask, receiver["company"]["id"]) == 0


async def test_the_preview_says_what_would_arrive_before_anything_is_committed(ctx):
    client, firm, headers = ctx
    seeded = await _managed_client(client, headers, firm["id"])
    receiver = await _receiver(client, headers)
    issued = await _issued(client, headers, seeded["entity_id"], financial_access="reports_read")

    resp = await _preview(client, receiver["headers"], issued["code"])
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["entity_name"] == NAME
    assert body["counts"]["officers"] == 2
    assert body["counts"]["meetings"] == 1
    assert body["counts"]["obligations"] == 1
    assert body["firm_keeps_access"] is True
    assert "suspend or end" in body["access_summary"]
    assert body["warning"] is None

    # Looking is not accepting.
    from app.models.secretarial import SecretarialEntity

    entity = await _row(SecretarialEntity, seeded["entity_id"], firm["id"])
    assert str(entity.company_id) == firm["id"]


async def test_a_code_that_is_wrong_used_withdrawn_or_expired_all_read_the_same(ctx):
    """Whether a code never existed, was already used, or merely expired is not
    something a guesser should learn."""
    from sqlalchemy import update

    from app.core.database import async_session_factory
    from app.models.secretarial import EntityTransferOffer

    client, firm, headers = ctx
    seeded = await _managed_client(client, headers, firm["id"])
    receiver = await _receiver(client, headers)

    async def read(code: str):
        resp = await _accept(client, receiver["headers"], code)
        assert resp.status_code == 404, resp.text
        return resp.json()

    garbage = await read("AAAA-BBBB-CCCC")

    expired = await _issued(client, headers, seeded["entity_id"])
    async with async_session_factory() as db:
        await db.execute(
            update(EntityTransferOffer)
            .where(EntityTransferOffer.id == uuid.UUID(expired["id"]))
            .values(expires_at=datetime.now(UTC) - timedelta(minutes=1))
        )
        await db.commit()
    assert await read(expired["code"]) == garbage
    assert (await _preview(client, receiver["headers"], expired["code"])).status_code == 404

    # Used: accept once, then present the same code again.
    await client.post(
        f"{API}/secretarial/transfer-offers/{expired['id']}/withdraw", headers=headers
    )
    fresh = await _issued(client, headers, seeded["entity_id"])
    assert (await _accept(client, receiver["headers"], fresh["code"])).status_code == 200
    assert await read(fresh["code"]) == garbage

    # The code is forgiving about case and stray spaces, like an engagement invitation.
    other = await _managed_client(
        client, headers, firm["id"], name="Second Client Pvt Ltd", cin="U11111MH2018PTC000222"
    )
    sloppy = await _issued(client, headers, other["entity_id"], name="Second Client Pvt Ltd")
    typed = " " + sloppy["code"].lower() + " "
    assert (await _accept(client, receiver["headers"], typed)).status_code == 200


async def test_you_cannot_accept_your_own_offer(ctx):
    client, firm, headers = ctx
    seeded = await _managed_client(client, headers, firm["id"])
    issued = await _issued(client, headers, seeded["entity_id"])

    preview = await _preview(client, headers, issued["code"])
    assert preview.status_code == 422, preview.text
    resp = await _accept(client, headers, issued["code"])
    assert resp.status_code == 422, resp.text

    from app.models.secretarial import SecretarialEntity

    entity = await _row(SecretarialEntity, seeded["entity_id"], firm["id"])
    assert str(entity.company_id) == firm["id"]


async def test_accepting_needs_the_permission_to_receive_an_engagement(ctx):
    client, firm, headers = ctx
    seeded = await _managed_client(client, headers, firm["id"])
    receiver = await _receiver(client, headers)
    _u, plain = await _login(
        client, headers, "plain@sunrise.example", receiver["company"]["id"], roles=("Plain User",)
    )
    issued = await _issued(client, headers, seeded["entity_id"])
    resp = await _accept(client, plain, issued["code"])
    assert resp.status_code == 403, resp.text


async def test_a_registration_number_clash_is_reported_and_nothing_moves(ctx):
    """One registration number is one entity per tenant, and a client who signs up usually
    already has their own entity made for them. Merging two records of one company is a
    decision for a person, so the handover reports the clash rather than guessing -- and,
    critically, leaves the offer open so it can be accepted once the clash is cleared."""
    from sqlalchemy import update

    from app.core.database import async_session_factory, set_company_context
    from app.models.secretarial import SecretarialEntity

    client, firm, headers = ctx
    seeded = await _managed_client(client, headers, firm["id"])
    receiver = await _receiver(client, headers)
    theirs = await _entity(client, receiver["headers"], "Sunrise Textiles (draft)", CIN)

    issued = await _issued(client, headers, seeded["entity_id"])
    preview = await _preview(client, receiver["headers"], issued["code"])
    assert preview.status_code == 200, preview.text
    assert "registration number" in preview.json()["warning"]

    refused = await _accept(client, receiver["headers"], issued["code"])
    assert refused.status_code == 422, refused.text
    assert "registration number" in refused.text

    # Nothing moved, and the offer is still open: the claim rolled back with the rest.
    entity = await _row(SecretarialEntity, seeded["entity_id"], firm["id"])
    assert str(entity.company_id) == firm["id"]
    listed = (await client.get(f"{API}/secretarial/transfer-offers", headers=headers)).json()["items"]
    assert [o["status"] for o in listed] == ["pending"]
    from app.models.secretarial import SecretarialPerson

    assert await _count(SecretarialPerson, receiver["company"]["id"]) == 0, "no half-copied people"

    # Once the clash is cleared the same code works.
    async with async_session_factory() as db:
        await set_company_context(db, receiver["company"]["id"])
        await db.execute(
            update(SecretarialEntity)
            .where(SecretarialEntity.id == uuid.UUID(theirs))
            .values(cin="U00000MH2000PTC000000")
        )
        await db.commit()
    done = await _accept(client, receiver["headers"], issued["code"])
    assert done.status_code == 200, done.text


async def test_both_sides_keep_an_audit_trail_of_the_handover(ctx):
    from sqlalchemy import select

    from app.core.database import async_session_factory, set_company_context
    from app.models.core import AuditLog

    client, firm, headers = ctx
    seeded = await _managed_client(client, headers, firm["id"])
    receiver = await _receiver(client, headers)
    to = receiver["company"]["id"]
    issued = await _issued(client, headers, seeded["entity_id"])
    assert (await _accept(client, receiver["headers"], issued["code"])).status_code == 200

    logs = []
    for tenant in (firm["id"], to):
        async with async_session_factory() as db:
            await set_company_context(db, tenant)
            logs += (
                (
                    await db.execute(
                        select(AuditLog).where(
                            AuditLog.doctype == "Secretarial Entity",
                            AuditLog.document_id == uuid.UUID(seeded["entity_id"]),
                        )
                    )
                )
                .scalars()
                .all()
            )
    by_company = {str(log.company_id): log.data_after or {} for log in logs if log.action == "UPDATE"}
    assert "received_from" in by_company[to]
    assert by_company[to]["rows_moved"]
    assert by_company[firm["id"]]["handed_over_to"] == to

    # The offer itself records what actually moved, long after the rows have left.
    listed = (await client.get(f"{API}/secretarial/transfer-offers", headers=headers)).json()["items"]
    assert listed[0]["status"] == "accepted"
    assert listed[0]["result"]["rows_moved"]["secretarial_entities"] == 1
    assert listed[0]["accepted_by_company_id"] == to


# --- Attachments: the bytes have to follow the rows --------------------------------


class _Storage:
    """Stands in for the object store, recording what was asked of it."""

    def __init__(self, fail_on_copy: int | None = None):
        from app.services import storage as real

        self.attachment_key = real.attachment_key
        self.calls: list[tuple] = []
        self._fail_on_copy = fail_on_copy
        self._copies = 0

    async def copy_object(self, src: str, dst: str) -> None:
        self._copies += 1
        if self._fail_on_copy == self._copies:
            raise RuntimeError("bucket unavailable")
        self.calls.append(("copy", src, dst))

    async def delete_object(self, key: str) -> None:
        self.calls.append(("delete", key))


async def _attachment(company_id: str, ref_id: str, name: str, *, backend: str) -> str:
    from app.core.database import async_session_factory, set_company_context
    from app.models.attachments import Attachment

    att_id = uuid.uuid4()
    async with async_session_factory() as db:
        await set_company_context(db, company_id)
        db.add(
            Attachment(
                id=att_id,
                company_id=uuid.UUID(company_id),
                file_name=name,
                content_type="application/pdf",
                file_size=3,
                storage_backend=backend,
                storage_ref=f"{company_id}/{att_id}/{name}" if backend == "s3" else None,
                content=b"pdf" if backend == "db" else None,
                reference_doctype="Secretarial Entity",
                reference_id=uuid.UUID(ref_id),
            )
        )
        await db.commit()
    return str(att_id)


async def test_attachment_bytes_follow_the_records_and_the_old_object_goes_only_after_commit(
    ctx, monkeypatch
):
    """Object keys embed the tenant id, so the bytes have to live under the new owner's
    prefix. Copy first, re-point the row, and delete the original only once the
    transaction is durable -- so a failure at any point leaves the old, working state."""
    from app.models.attachments import Attachment
    from app.services import storage as storage_service

    client, firm, headers = ctx
    seeded = await _managed_client(client, headers, firm["id"])
    receiver = await _receiver(client, headers)
    to = receiver["company"]["id"]

    in_bucket = await _attachment(firm["id"], seeded["entity_id"], "deed.pdf", backend="s3")
    in_db = await _attachment(firm["id"], seeded["item_id"], "note.pdf", backend="db")
    old_key = f"{firm['id']}/{in_bucket}/deed.pdf"
    new_key = f"{to}/{in_bucket}/deed.pdf"

    fake = _Storage()
    seen_at_delete: list[tuple] = []
    real_delete = fake.delete_object

    async def delete_after_commit(key: str) -> None:
        row = await _row(Attachment, in_bucket, to)
        # By the time the original is removed, the row already points at the new key,
        # in the new tenant: the transaction is durable.
        seen_at_delete.append((row.storage_ref, str(row.company_id)))
        await real_delete(key)

    monkeypatch.setattr(storage_service, "copy_object", fake.copy_object)
    monkeypatch.setattr(storage_service, "delete_object", delete_after_commit)

    issued = await _issued(client, headers, seeded["entity_id"])
    resp = await _accept(client, receiver["headers"], issued["code"])
    assert resp.status_code == 200, resp.text
    assert resp.json()["attachments"] == 2

    assert fake.calls == [("copy", old_key, new_key), ("delete", old_key)]
    assert seen_at_delete == [(new_key, to)]

    bucket_row = await _row(Attachment, in_bucket, to)
    assert bucket_row.storage_ref == new_key and str(bucket_row.company_id) == to
    # A row whose bytes are in the database has nothing to copy; it just changes owner.
    db_row = await _row(Attachment, in_db, to)
    assert str(db_row.company_id) == to and db_row.content == b"pdf"


async def test_a_failed_copy_rolls_the_whole_move_back(ctx):
    """A half-moved entity is worse than an unmoved one: the client would hold some of
    their own records and the firm the rest, with nothing able to say which."""
    from app.core.database import async_session_factory
    from app.models.attachments import Attachment
    from app.models.secretarial import SecretarialAppointment, SecretarialEntity, SecretarialPerson
    from app.services.secretarial import ownership

    client, firm, headers = ctx
    seeded = await _managed_client(client, headers, firm["id"])
    receiver = await _receiver(client, headers)
    to = receiver["company"]["id"]
    first = await _attachment(firm["id"], seeded["entity_id"], "a.pdf", backend="s3")
    second = await _attachment(firm["id"], seeded["entity_id"], "b.pdf", backend="s3")

    fake = _Storage(fail_on_copy=2)
    async with async_session_factory() as db:
        with pytest.raises(RuntimeError, match="bucket unavailable"):
            await ownership.rehome_entity(
                db,
                entity_id=uuid.UUID(seeded["entity_id"]),
                from_company_id=uuid.UUID(firm["id"]),
                to_company_id=uuid.UUID(to),
                actor_id=None,
                storage=fake,
            )
        await db.rollback()

    entity = await _row(SecretarialEntity, seeded["entity_id"], firm["id"])
    assert str(entity.company_id) == firm["id"]
    for att_id in (first, second):
        row = await _row(Attachment, att_id, firm["id"])
        assert str(row.company_id) == firm["id"]
        assert row.storage_ref.startswith(f"{firm['id']}/"), "still points at the old, working key"
    assert await _count(SecretarialAppointment, firm["id"], entity_id=uuid.UUID(seeded["entity_id"])) == 2
    assert await _count(SecretarialPerson, to) == 0, "no copies left in the client's tenant"
    # And nothing was deleted: the originals are only ever removed after a commit.
    assert not [c for c in fake.calls if c[0] == "delete"]
