"""Integration: reminders reach the people doing the work, not only the client's address.

The client gets one email per filing ahead of its due date. The row's assignee, the holder of its
open task and the person responsible on the practice roster each get one digest a day, and are
chased while a row is overdue. Every row is logged once per lead time with everyone it went to.
"""

import uuid
from datetime import date, timedelta
from types import SimpleNamespace

import pytest
import pytest_asyncio

pytestmark = pytest.mark.asyncio

API = "/api/v1"
FY = "2026-27"


@pytest_asyncio.fixture(autouse=True)
async def _schema(ctx):  # noqa: ARG001 - depended on for ordering; it builds the schema
    return None


@pytest.fixture(autouse=True)
def _legacy_staff_digest(monkeypatch):
    """These tests are about the staff digest email, which the new reminders replace by default
    (docs/REMINDERS_AND_NOTIFICATIONS_PLAN.md §8.7); the last test checks the switch itself."""
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "reminders_replace_secretarial_staff_digest", False)


@pytest.fixture
def outbox(monkeypatch):
    """Capture what the job would send; every send succeeds unless the address says otherwise."""
    sent: list[dict] = []

    async def fake_send(db, *, company_id, to, subject, body, reference_doctype=None, reference_id=None, **_):
        sent.append({"to": list(to), "subject": subject, "body": body, "kind": reference_doctype})
        failed = any("bounce" in a for a in to)
        return SimpleNamespace(status="Failed" if failed else "Sent", error_message="550 mailbox unavailable" if failed else None)

    monkeypatch.setattr("app.jobs.secretarial_reminders.send_document_email", fake_send)
    return sent


async def _entity(client, headers, name="Kestrel Components Pvt Ltd", cin="U29100MH2016PTC500001", **extra) -> str:
    resp = await client.post(
        f"{API}/secretarial/entities",
        json={"entity_name": name, "kind": "company", "entity_class": "private", "cin": cin, **extra},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


async def _setup(company_id: str, entity_id: str, *, items: list[tuple[str, int]], assignee=True, task=True, reviewer=True):
    """Users, calendar rows due ``offset`` days from today, a task on the first row, a roster row."""
    from app.core.database import async_session_factory, set_company_context
    from app.core.security import hash_password
    from app.models.core import User
    from app.models.secretarial import PracticeClientIndex, SecretarialComplianceItem, SecretarialTask

    cid, eid = uuid.UUID(company_id), uuid.UUID(entity_id)
    tag = uuid.uuid4().hex[:6]
    async with async_session_factory() as db:
        users = {}
        for key, first in (("assignee", "Asha"), ("task", "Tarun"), ("reviewer", "Rekha")):
            user = User(email=f"{key}.{tag}@firm.example", first_name=first, last_name="CS", hashed_password=hash_password("x" * 12))
            db.add(user)
            users[key] = user
        await db.flush()
        await set_company_context(db, cid)
        rows = []
        for code, offset in items:
            row = SecretarialComplianceItem(
                company_id=cid,
                entity_id=eid,
                rule_code=code,
                title=f"{code} filing",
                form_code=code,
                fy=FY,
                due_on=date.today() + timedelta(days=offset),
                status="upcoming" if offset >= 0 else "overdue",
                assigned_to_user_id=users["assignee"].id if assignee else None,
            )
            db.add(row)
            rows.append(row)
        await db.flush()
        if task:
            db.add(SecretarialTask(company_id=cid, entity_id=eid, item_id=rows[0].id, title="Prepare the filing",
                                   assigned_to_user_id=users["task"].id))
        if reviewer:
            db.add(PracticeClientIndex(company_id=cid, entity_id=eid, owner_company_id=cid, entity_name="Kestrel Components Pvt Ltd",
                                       assigned_to_user_id=users["reviewer"].id))
        await db.commit()
        return {k: u.email for k, u in users.items()}, [r.id for r in rows]


async def _log(company_id: str):
    from sqlalchemy import select

    from app.core.database import async_session_factory, set_company_context
    from app.models.secretarial import SecretarialComplianceReminder

    async with async_session_factory() as db:
        await set_company_context(db, uuid.UUID(company_id))
        rows = (await db.execute(select(SecretarialComplianceReminder).order_by(SecretarialComplianceReminder.offset_days))).scalars().all()
        return [(r.offset_days, r.status, sorted(r.sent_to or []), r.error_message) for r in rows]


async def test_the_client_gets_one_email_per_filing_and_each_person_one_digest(ctx, outbox):
    from app.jobs.secretarial_reminders import process_secretarial_reminders

    client, company, headers = ctx
    assert (await client.get(f"{API}/secretarial/settings", headers=headers)).status_code == 200
    entity_id = await _entity(client, headers, email="accounts@kestrel.example")
    staff, _ = await _setup(company["id"], entity_id, items=[("AOC-4", 7), ("MGT-7", 30)])

    await process_secretarial_reminders()

    client_mail = [m for m in outbox if m["kind"] == "Secretarial Compliance Item"]
    digests = [m for m in outbox if m["kind"] == "Secretarial Reminder Digest"]
    assert sorted(m["subject"].split(" due")[0] for m in client_mail) == ["AOC-4 filing", "MGT-7 filing"]
    assert all(m["to"] == ["accounts@kestrel.example"] for m in client_mail)
    by_person = {m["to"][0]: m for m in digests}
    assert set(by_person) == set(staff.values()), "assignee, task holder and roster reviewer each get one digest"
    assert "AOC-4 filing" in by_person[staff["assignee"]]["body"] and "MGT-7 filing" in by_person[staff["assignee"]]["body"]
    assert "2 filings need attention" in by_person[staff["assignee"]]["subject"]
    # The task is on AOC-4 only, so its holder hears about that row and not the other.
    assert "AOC-4 filing" in by_person[staff["task"]]["body"] and "MGT-7" not in by_person[staff["task"]]["body"]
    assert "holds the task" in by_person[staff["task"]]["body"]

    log = await _log(company["id"])
    assert [(o, s) for o, s, _to, _e in log] == [(7, "sent"), (30, "sent")]
    assert log[0][2] == sorted(["accounts@kestrel.example", *staff.values()])

    outbox.clear()
    await process_secretarial_reminders()
    assert outbox == [] and len(await _log(company["id"])) == 2, "a second run sends and records nothing"


async def test_the_client_can_be_left_out_and_extra_addresses_added(ctx, outbox):
    from app.jobs.secretarial_reminders import process_secretarial_reminders

    client, company, headers = ctx
    resp = await client.patch(
        f"{API}/secretarial/settings",
        json={"reminder_recipients": {"client": False, "extra_emails": ["partner@firm.example", " partner@firm.example "]}},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["reminder_recipients"]["extra_emails"] == ["partner@firm.example"]
    entity_id = await _entity(client, headers, email="accounts@kestrel.example")
    staff, _ = await _setup(company["id"], entity_id, items=[("DPT-3", 14)], task=False, reviewer=False)

    await process_secretarial_reminders()
    assert {m["to"][0] for m in outbox} == {staff["assignee"], "partner@firm.example"}
    assert all(m["kind"] == "Secretarial Reminder Digest" for m in outbox)

    bad = await client.patch(f"{API}/secretarial/settings", json={"reminder_recipients": {"extra_emails": ["not an email"]}}, headers=headers)
    assert bad.status_code == 422


async def test_an_overdue_row_chases_staff_weekly_and_never_the_client(ctx, outbox):
    from app.jobs.secretarial_reminders import process_secretarial_reminders

    client, company, headers = ctx
    assert (await client.get(f"{API}/secretarial/settings", headers=headers)).status_code == 200
    entity_id = await _entity(client, headers, email="accounts@kestrel.example")
    staff, _ = await _setup(company["id"], entity_id, items=[("MGT-7", -14), ("ADT-1", -10)], task=False, reviewer=False)

    await process_secretarial_reminders()
    # Fourteen days late is a seven-day chase; ten days late is not.
    assert [m["to"] for m in outbox] == [[staff["assignee"]]]
    assert "OVERDUE by 14 days" in outbox[0]["body"] and "ADT-1" not in outbox[0]["body"]
    assert [(o, s) for o, s, _to, _e in await _log(company["id"])] == [(-14, "sent")]

    overview = (await client.get(f"{API}/secretarial/compliance/reminders", params={"entity_id": entity_id}, headers=headers)).json()
    rows = {u["form_code"]: u for u in overview["upcoming"]}
    assert rows["ADT-1"]["next_reminder_on"] == (date.today() + timedelta(days=4)).isoformat()
    assert rows["ADT-1"]["next_is_overdue_chase"] is True
    assert [p["role"] for p in rows["ADT-1"]["recipients"]] == ["assignee"], "the client is not chased"
    assert -14 in rows["MGT-7"]["already_sent_days"]


async def test_a_row_with_no_one_to_tell_is_logged_as_failed_and_a_bounce_as_partial(ctx, outbox):
    from app.jobs.secretarial_reminders import NO_ONE, process_secretarial_reminders

    client, company, headers = ctx
    assert (await client.get(f"{API}/secretarial/settings", headers=headers)).status_code == 200
    silent = await _entity(client, headers, name="Silent Co Pvt Ltd", cin="U29100MH2016PTC500003")
    await _setup(company["id"], silent, items=[("AOC-4", 7)], assignee=False, task=False, reviewer=False)
    bouncing = await _entity(client, headers, name="Bounce Co Pvt Ltd", cin="U29100MH2016PTC500004", email="bounce@client.example")
    await _setup(company["id"], bouncing, items=[("MGT-7", 1)], task=False, reviewer=False)

    await process_secretarial_reminders()
    log = {o: (s, e) for o, s, _to, e in await _log(company["id"])}
    assert log[7] == ("failed", NO_ONE)
    assert log[1][0] == "partial" and "bounce@client.example" in log[1][1]

    overview = (await client.get(f"{API}/secretarial/compliance/reminders", params={"entity_id": silent}, headers=headers)).json()
    assert overview["preferences"]["assignee"] is True


async def test_with_the_new_reminders_staff_hear_in_the_app_and_the_client_still_gets_email(ctx, outbox, monkeypatch):
    from app.core.config import get_settings
    from app.jobs.secretarial_reminders import process_secretarial_reminders

    monkeypatch.setattr(get_settings(), "reminders_replace_secretarial_staff_digest", True)
    client, company, headers = ctx
    resp = await client.patch(
        f"{API}/secretarial/settings",
        json={"reminder_recipients": {"extra_emails": ["partner@firm.example"]}},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    entity_id = await _entity(client, headers, email="accounts@kestrel.example")
    staff, _ = await _setup(company["id"], entity_id, items=[("AOC-4", 7)])

    await process_secretarial_reminders()
    # No staff digest: the assignee, task holder and reviewer get cosec.filing_due in the app instead.
    assert {m["to"][0] for m in outbox} == {"accounts@kestrel.example", "partner@firm.example"}
    log = await _log(company["id"])
    assert [(o, s) for o, s, _to, _e in log] == [(7, "sent")]
    assert set(staff.values()) <= set(log[0][2]), "the row still records who was told"
