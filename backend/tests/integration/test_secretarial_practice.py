"""Integration: Phase 6 — the task board, maker–checker, and ownership transfer.

Three features that share one idea: a practice is a business with more than one
person in it, and the module has to stop pretending otherwise. Tasks are how work
is assigned rather than remembered; approvals are how a firm makes a second pair of
eyes structural; ownership transfer is what happens when a client the firm has been
carrying finally gets their own account.

The maker–checker tests use two real logins on purpose. Checking that an approval
cannot be self-granted is meaningless with one user, and it is the single assertion
that decides whether this is a control or a formality.
"""

import pathlib
import uuid

import pytest
import pytest_asyncio

pytestmark = pytest.mark.asyncio

API = "/api/v1"
PW = "Passw0rd!xyz"


@pytest_asyncio.fixture(autouse=True)
async def _roles_seeded(ctx):  # noqa: ARG001 — depended on for ordering; it builds the schema
    """The ctx fixture seeds only "System Manager". The maker–checker tests need a
    second, non-superuser login holding the decision atom, because a System Manager
    short-circuits every permission check (core/permissions.py) and would prove
    nothing either way."""
    from sqlalchemy import select

    from app.core.database import async_session_factory
    from app.models.core import Role, RolePermission

    async with async_session_factory() as db:
        existing = set((await db.execute(select(Role.name))).scalars().all())
        for name in (
            "Company Secretary",
            "CS Associate",
            # An ownership transfer converts the firm's holding into an engagement,
            # which projects these. user_roles.role is a real FK to roles.name, so
            # the transfer fails outright if the rows are not there first.
            "Delegated CS Secretarial",
            "Delegated CS Observer",
            "Delegated CS Facts",
            "Delegated CS Reports",
            "Delegated CS Ledger",
            "Delegated CS Banking",
            "Delegated CA Bookkeeping",
        ):
            if name not in existing:
                db.add(Role(name=name, is_system=True))
        await db.flush()
        grants = [
            ("Company Secretary", "Secretarial Approval", ["read", "write", "submit", "report"]),
            ("Company Secretary", "Secretarial Task", ["read", "write", "create", "report"]),
            ("Company Secretary", "Secretarial Entity", ["read", "write", "create", "report"]),
            # An associate can raise a request but not decide one. That asymmetry is
            # the feature.
            ("CS Associate", "Secretarial Approval", ["read", "write", "report"]),
            ("CS Associate", "Secretarial Task", ["read", "write", "create", "report"]),
        ]
        for role, doctype, actions in grants:
            db.add(
                RolePermission(
                    role=role,
                    doctype=doctype,
                    company_id=None,
                    **{f"can_{a}": True for a in actions},
                )
            )
        await db.commit()


async def _login(client, admin_headers, email: str, company_id: str, roles: list[str]):
    resp = await client.post(
        f"{API}/users",
        json={
            "email": email,
            "first_name": "Staff",
            "password": PW,
            "default_company_id": company_id,
            "roles": roles,
        },
        headers=admin_headers,
    )
    assert resp.status_code == 201, resp.text
    user = resp.json()
    login = await client.post(f"{API}/auth/login", json={"email": email, "password": PW})
    assert login.status_code == 200, login.text
    return user, {"Authorization": f"Bearer {login.json()['access_token']}"}


async def _entity(client, headers) -> str:
    resp = await client.post(f"{API}/secretarial/bootstrap", headers=headers)
    assert resp.status_code == 200, resp.text
    resp = await client.get(f"{API}/secretarial/entities", headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()["items"][0]["id"]


# --- Tasks -------------------------------------------------------------------------


async def test_a_task_carries_the_checklist_its_template_names(ctx):
    client, _company, headers = ctx
    entity_id = await _entity(client, headers)

    templates = await client.get(f"{API}/secretarial/task-templates", headers=headers)
    assert templates.status_code == 200, templates.text
    codes = {t["code"] for t in templates.json()}
    assert "AGM" in codes and "DIR-APPOINT" in codes, codes

    resp = await client.post(
        f"{API}/secretarial/tasks",
        json={
            "title": "AGM for FY 2025-26",
            "entity_id": entity_id,
            "template_code": "AGM",
            "priority": "high",
        },
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    task = resp.json()
    assert task["status"] == "open"

    checklist = await client.get(f"{API}/secretarial/tasks/{task['id']}/checklist", headers=headers)
    assert checklist.status_code == 200, checklist.text
    items = checklist.json()
    assert len(items) >= 6, items
    assert any("21 clear days" in i["label"] for i in items), [i["label"] for i in items]
    # The statutory timing is the part that makes a checklist worth more than a
    # to-do list, and the part a firm must not have to remember.
    assert any("s.101(1)" in (i["statutory_note"] or "") for i in items), items
    assert any("SS-2" in (i["statutory_note"] or "") for i in items), items
    assert [i["seq"] for i in items] == sorted(i["seq"] for i in items)


async def test_ticking_a_step_shows_up_as_progress_on_the_board(ctx):
    client, _company, headers = ctx
    entity_id = await _entity(client, headers)
    task = (
        await client.post(
            f"{API}/secretarial/tasks",
            json={"title": "Board meeting Q1", "entity_id": entity_id, "template_code": "BOARD-MEETING"},
            headers=headers,
        )
    ).json()
    items = (
        await client.get(f"{API}/secretarial/tasks/{task['id']}/checklist", headers=headers)
    ).json()

    resp = await client.post(
        f"{API}/secretarial/checklist-items/{items[0]['id']}/tick",
        json={"is_done": True},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["is_done"] is True
    assert resp.json()["done_by"]

    board = await client.get(f"{API}/secretarial/tasks", headers=headers)
    assert board.status_code == 200, board.text
    row = next(t for t in board.json()["items"] if t["id"] == task["id"])
    assert row["checklist_done"] == 1
    assert row["checklist_total"] == len(items)


async def test_blocked_needs_a_reason(ctx):
    """A blocked task with no reason reads the same as one nobody has looked at."""
    client, _company, headers = ctx
    task = (
        await client.post(
            f"{API}/secretarial/tasks", json={"title": "Chase DSC renewal"}, headers=headers
        )
    ).json()

    resp = await client.patch(
        f"{API}/secretarial/tasks/{task['id']}", json={"status": "blocked"}, headers=headers
    )
    assert resp.status_code == 422, resp.text
    assert "blocked on" in resp.text

    resp = await client.patch(
        f"{API}/secretarial/tasks/{task['id']}",
        json={"status": "blocked", "blocked_reason": "Waiting on the client's DSC token"},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "blocked"


async def test_the_state_machine_refuses_an_impossible_move_and_names_the_way_out(ctx):
    client, _company, headers = ctx
    task = (
        await client.post(
            f"{API}/secretarial/tasks", json={"title": "Strike off application"}, headers=headers
        )
    ).json()
    await client.patch(
        f"{API}/secretarial/tasks/{task['id']}", json={"status": "cancelled"}, headers=headers
    )

    resp = await client.patch(
        f"{API}/secretarial/tasks/{task['id']}", json={"status": "in_progress"}, headers=headers
    )
    assert resp.status_code == 422, resp.text
    assert "cancelled" in resp.text


async def test_reopening_a_done_task_drops_its_completion_date(ctx):
    """Leaving the old date would say the work finished on a day it demonstrably
    did not."""
    client, _company, headers = ctx
    task = (
        await client.post(f"{API}/secretarial/tasks", json={"title": "File MSME-1"}, headers=headers)
    ).json()

    done = await client.patch(
        f"{API}/secretarial/tasks/{task['id']}", json={"status": "done"}, headers=headers
    )
    assert done.status_code == 200, done.text
    assert done.json()["completed_on"] is not None

    reopened = await client.patch(
        f"{API}/secretarial/tasks/{task['id']}", json={"status": "in_progress"}, headers=headers
    )
    assert reopened.status_code == 200, reopened.text
    assert reopened.json()["completed_on"] is None


async def test_starting_work_on_an_obligation_is_idempotent(ctx):
    """Pressing the button twice must not put two cards on the board for one
    obligation — and the obligation, not the task, stays the system of record.

    The calendar row is inserted directly rather than generated: generation needs
    the statutory rule catalogue seeded *and published*, which is `scripts/seed.py`
    plus a reviewer's sign-off, neither of which the ctx fixture runs. What is under
    test here is the task side, and an item is an item however it got there.
    """
    from datetime import date

    from app.core.database import async_session_factory, set_company_context
    from app.models.secretarial import SecretarialComplianceItem

    client, company, headers = ctx
    entity_id = await _entity(client, headers)

    async with async_session_factory() as db:
        await set_company_context(db, company["id"])
        item = SecretarialComplianceItem(
            company_id=uuid.UUID(company["id"]),
            entity_id=uuid.UUID(entity_id),
            rule_code="AGM",
            title="Annual General Meeting",
            fy="2025-26",
            due_on=date(2026, 9, 30),
            status="upcoming",
        )
        db.add(item)
        await db.commit()
        item_id = str(item.id)

    first = await client.post(f"{API}/secretarial/compliance/items/{item_id}/task", headers=headers)
    assert first.status_code == 201, first.text
    assert first.json()["item_id"] == item_id
    # The rule code picked the checklist, without anyone naming a template.
    assert first.json()["task_type"] == "AGM"
    assert first.json()["checklist_total"] == 0  # not yet loaded on the create response
    assert first.json()["due_on"] == "2026-09-30"  # the obligation's own date, not today

    checklist = await client.get(
        f"{API}/secretarial/tasks/{first.json()['id']}/checklist", headers=headers
    )
    assert checklist.status_code == 200, checklist.text
    assert len(checklist.json()) >= 6

    second = await client.post(f"{API}/secretarial/compliance/items/{item_id}/task", headers=headers)
    assert second.status_code == 201, second.text
    assert second.json()["id"] == first.json()["id"], "a second press must not make a second card"


# --- Maker–checker -----------------------------------------------------------------


async def test_approvals_are_off_until_a_firm_switches_them_on(ctx):
    """A sole practitioner forced to find a second approver could never issue a CTC,
    so the control ships off and is opted into."""
    client, _company, headers = ctx
    resp = await client.get(f"{API}/secretarial/approval-settings", headers=headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["require_approval_for"] == []

    resp = await client.put(
        f"{API}/secretarial/approval-settings",
        json={"require_approval_for": ["ctc.issue", "compliance.waive"]},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    assert set(resp.json()["require_approval_for"]) == {"ctc.issue", "compliance.waive"}


async def test_a_maker_cannot_approve_their_own_request(ctx):
    """The single assertion that decides whether this is a control or a formality.
    A partner holding every permission atom in the system still must not satisfy it
    alone."""
    from app.core.database import async_session_factory, set_company_context
    from app.models.secretarial import SecretarialApproval

    client, company, headers = ctx
    maker, maker_headers = await _login(
        client, headers, "maker@example.com", company["id"], ["CS Associate"]
    )
    _checker, checker_headers = await _login(
        client, headers, "checker@example.com", company["id"], ["Company Secretary"]
    )

    async with async_session_factory() as db:
        await set_company_context(db, company["id"])
        approval = SecretarialApproval(
            company_id=uuid.UUID(company["id"]),
            action="ctc.issue",
            doctype="Secretarial Certified True Copy",
            document_id=uuid.uuid4(),
            status="pending",
            requested_by=uuid.UUID(maker["id"]),
            summary="CTC of the board resolution dated 12 May",
        )
        db.add(approval)
        await db.commit()
        approval_id = str(approval.id)

    # The maker holds write on Secretarial Approval but not submit, and even the
    # permission is beside the point — the service refuses on identity.
    resp = await client.post(
        f"{API}/secretarial/approvals/{approval_id}/decide",
        json={"approve": True},
        headers=maker_headers,
    )
    assert resp.status_code == 403, resp.text

    resp = await client.post(
        f"{API}/secretarial/approvals/{approval_id}/decide",
        json={"approve": True, "decision_note": "Resolution text matches the minutes"},
        headers=checker_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "approved"
    assert resp.json()["decided_by"] != resp.json()["requested_by"]


async def test_a_rejection_has_to_say_why(ctx):
    """"Rejected" with no note is a message nobody can act on."""
    from app.core.database import async_session_factory, set_company_context
    from app.models.secretarial import SecretarialApproval

    client, company, headers = ctx
    maker, _ = await _login(client, headers, "maker2@example.com", company["id"], ["CS Associate"])
    _checker, checker_headers = await _login(
        client, headers, "checker2@example.com", company["id"], ["Company Secretary"]
    )

    async with async_session_factory() as db:
        await set_company_context(db, company["id"])
        approval = SecretarialApproval(
            company_id=uuid.UUID(company["id"]),
            action="compliance.waive",
            doctype="Secretarial Compliance Item",
            document_id=uuid.uuid4(),
            status="pending",
            requested_by=uuid.UUID(maker["id"]),
        )
        db.add(approval)
        await db.commit()
        approval_id = str(approval.id)

    resp = await client.post(
        f"{API}/secretarial/approvals/{approval_id}/decide",
        json={"approve": False},
        headers=checker_headers,
    )
    assert resp.status_code == 422, resp.text

    resp = await client.post(
        f"{API}/secretarial/approvals/{approval_id}/decide",
        json={"approve": False, "decision_note": "The obligation is not time-barred yet"},
        headers=checker_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "rejected"


async def test_a_decided_request_cannot_be_decided_again(ctx):
    from app.core.database import async_session_factory, set_company_context
    from app.models.secretarial import SecretarialApproval

    client, company, headers = ctx
    maker, _ = await _login(client, headers, "maker3@example.com", company["id"], ["CS Associate"])
    _checker, checker_headers = await _login(
        client, headers, "checker3@example.com", company["id"], ["Company Secretary"]
    )
    async with async_session_factory() as db:
        await set_company_context(db, company["id"])
        approval = SecretarialApproval(
            company_id=uuid.UUID(company["id"]),
            action="filing.record",
            doctype="Secretarial Filing",
            document_id=uuid.uuid4(),
            status="pending",
            requested_by=uuid.UUID(maker["id"]),
        )
        db.add(approval)
        await db.commit()
        approval_id = str(approval.id)

    first = await client.post(
        f"{API}/secretarial/approvals/{approval_id}/decide",
        json={"approve": True},
        headers=checker_headers,
    )
    assert first.status_code == 200, first.text
    again = await client.post(
        f"{API}/secretarial/approvals/{approval_id}/decide",
        json={"approve": True},
        headers=checker_headers,
    )
    assert again.status_code == 422, again.text
    assert "already been approved" in again.text


# --- The guard on a real action ----------------------------------------------------


async def test_waiving_an_obligation_is_held_for_a_checker_once_the_gate_is_on(ctx):
    """End to end, because a maker–checker queue nobody fills is worse than none:
    the gate has to actually stop the action, the request has to be readable by the
    checker, and approving has to let the *same* action through on the next try."""
    from datetime import date

    from sqlalchemy import select

    from app.core.database import async_session_factory, set_company_context
    from app.models.secretarial import SecretarialComplianceItem

    client, company, headers = ctx
    entity_id = await _entity(client, headers)
    _checker, checker_headers = await _login(
        client, headers, "waivechecker@example.com", company["id"], ["Company Secretary"]
    )

    async with async_session_factory() as db:
        await set_company_context(db, company["id"])
        item = SecretarialComplianceItem(
            company_id=uuid.UUID(company["id"]),
            entity_id=uuid.UUID(entity_id),
            rule_code="MSME-1-H1",
            title="MSME-1 (first half)",
            fy="2025-26",
            due_on=date(2025, 10, 31),
            status="upcoming",
        )
        db.add(item)
        await db.commit()
        item_id = str(item.id)

    # Off by default: the waive goes straight through.
    resp = await client.patch(
        f"{API}/secretarial/compliance/items/{item_id}",
        json={"status": "waived", "waived_reason": "No outstanding dues to MSME suppliers"},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "waived"

    # Turn the gate on, and try a second obligation.
    on = await client.put(
        f"{API}/secretarial/approval-settings",
        json={"require_approval_for": ["compliance.waive"]},
        headers=headers,
    )
    assert on.status_code == 200, on.text

    async with async_session_factory() as db:
        await set_company_context(db, company["id"])
        second = SecretarialComplianceItem(
            company_id=uuid.UUID(company["id"]),
            entity_id=uuid.UUID(entity_id),
            rule_code="MSME-1-H2",
            title="MSME-1 (second half)",
            fy="2025-26",
            due_on=date(2026, 4, 30),
            status="upcoming",
        )
        db.add(second)
        await db.commit()
        second_id = str(second.id)

    held = await client.patch(
        f"{API}/secretarial/compliance/items/{second_id}",
        json={"status": "waived", "waived_reason": "Nil return"},
        headers=headers,
    )
    # 202, not 4xx: this was filed, not refused. Telling someone who may do a thing
    # that they may not is the wrong message.
    assert held.status_code == 202, held.text
    assert held.json()["code"] == "ERR_APPROVAL_REQUIRED"
    approval_id = held.json()["approval_id"]

    # And the obligation genuinely did not move.
    async with async_session_factory() as db:
        await set_company_context(db, company["id"])
        row = await db.scalar(
            select(SecretarialComplianceItem).where(
                SecretarialComplianceItem.id == uuid.UUID(second_id)
            )
        )
        assert row.status == "upcoming", row.status

    queue = await client.get(f"{API}/secretarial/approvals", headers=checker_headers)
    assert queue.status_code == 200, queue.text
    assert any(a["id"] == approval_id for a in queue.json()["items"]), queue.json()
    waiting = next(a for a in queue.json()["items"] if a["id"] == approval_id)
    assert "MSME-1 (second half)" in (waiting["summary"] or "")

    decided = await client.post(
        f"{API}/secretarial/approvals/{approval_id}/decide",
        json={"approve": True, "decision_note": "Confirmed nil outstanding"},
        headers=checker_headers,
    )
    assert decided.status_code == 200, decided.text

    # Now the same action goes through.
    now = await client.patch(
        f"{API}/secretarial/compliance/items/{second_id}",
        json={"status": "waived", "waived_reason": "Nil return"},
        headers=headers,
    )
    assert now.status_code == 200, now.text
    assert now.json()["status"] == "waived"

    # One approval authorises one act, so a third obligation is held again rather
    # than riding on the signature the second one already spent.
    async with async_session_factory() as db:
        await set_company_context(db, company["id"])
        third = SecretarialComplianceItem(
            company_id=uuid.UUID(company["id"]),
            entity_id=uuid.UUID(entity_id),
            rule_code="DPT-3",
            title="DPT-3",
            fy="2025-26",
            due_on=date(2026, 6, 30),
            status="upcoming",
        )
        db.add(third)
        await db.commit()
        third_id = str(third.id)

    again = await client.patch(
        f"{API}/secretarial/compliance/items/{third_id}",
        json={"status": "waived", "waived_reason": "No deposits accepted"},
        headers=headers,
    )
    assert again.status_code == 202, again.text


# --- Ownership transfer ------------------------------------------------------------


async def test_transferring_a_managed_client_moves_the_records_and_keeps_a_grant(ctx):
    """Plan §2.2's promotion path. The firm holds a client's records because the
    client was not an OptiReach customer; when they sign up, ownership moves to them
    and the firm keeps an ordinary engagement they can revoke."""
    from sqlalchemy import func, select

    from app.core.database import async_session_factory, set_company_context
    from app.models.secretarial import SecretarialComplianceItem, SecretarialEntity

    client, firm_company, headers = ctx

    # The client's own, brand-new tenant.
    new_tenant = await client.post(
        f"{API}/companies",
        json={
            "company_name": "Sunrise Textiles Pvt Ltd",
            "abbr": "SUNT",
            "default_currency": "INR",
            "country_code": "IN",
        },
        headers=headers,
    )
    assert new_tenant.status_code == 201, new_tenant.text
    to_company_id = new_tenant.json()["id"]

    # A managed client: held in the firm's tenant, not linked to any company.
    managed = await client.post(
        f"{API}/secretarial/entities",
        json={
            "entity_name": "Sunrise Textiles Pvt Ltd",
            "kind": "company",
            "entity_class": "private",
            "cin": "U17110MH2019PTC000111",
        },
        headers=headers,
    )
    assert managed.status_code == 201, managed.text
    entity_id = managed.json()["id"]

    await client.post(
        f"{API}/secretarial/compliance/generate",
        json={"fy": "2025-26", "entity_id": entity_id},
        headers=headers,
    )

    async with async_session_factory() as db:
        await set_company_context(db, firm_company["id"])
        before = await db.scalar(
            select(func.count())
            .select_from(SecretarialComplianceItem)
            .where(SecretarialComplianceItem.entity_id == uuid.UUID(entity_id))
        )

    # Typing the name back is the confirmation step — there is no undo.
    wrong = await client.post(
        f"{API}/secretarial/entities/{entity_id}/transfer-ownership",
        json={"to_company_id": to_company_id, "confirm_entity_name": "Sunrise"},
        headers=headers,
    )
    assert wrong.status_code == 422, wrong.text

    resp = await client.post(
        f"{API}/secretarial/entities/{entity_id}/transfer-ownership",
        json={
            "to_company_id": to_company_id,
            "confirm_entity_name": "Sunrise Textiles Pvt Ltd",
            "keep_access": True,
        },
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["engagement_id"]
    assert "revoke" in resp.json()["message"]

    async with async_session_factory() as db:
        # The entity now belongs to the client's tenant...
        await set_company_context(db, to_company_id)
        moved = await db.scalar(
            select(SecretarialEntity).where(SecretarialEntity.id == uuid.UUID(entity_id))
        )
        assert moved is not None, "the entity should be visible to its new owner"
        assert str(moved.company_id) == to_company_id
        # ...and so do the rows that hung off it. This is the assertion that a
        # half-move would fail.
        after = await db.scalar(
            select(func.count())
            .select_from(SecretarialComplianceItem)
            .where(SecretarialComplianceItem.entity_id == uuid.UUID(entity_id))
        )
        assert after == before, (before, after)

        # Nothing is left behind in the firm's tenant.
        await set_company_context(db, firm_company["id"])
        orphans = await db.scalar(
            select(func.count())
            .select_from(SecretarialComplianceItem)
            .where(SecretarialComplianceItem.entity_id == uuid.UUID(entity_id))
        )
        assert orphans == 0, orphans


async def test_a_tenants_own_company_cannot_be_transferred(ctx):
    """A linked entity *is* the tenant's own company expressed as an entity. Moving
    it would hand another tenant a record pointing at books it cannot see."""
    client, _company, headers = ctx
    entity_id = await _entity(client, headers)  # bootstrap creates the self-entity

    other = await client.post(
        f"{API}/companies",
        json={"company_name": "Somewhere Else", "abbr": "SMWE", "default_currency": "INR", "country_code": "IN"},
        headers=headers,
    )
    assert other.status_code == 201, other.text

    entity = (await client.get(f"{API}/secretarial/entities/{entity_id}", headers=headers)).json()
    resp = await client.post(
        f"{API}/secretarial/entities/{entity_id}/transfer-ownership",
        json={"to_company_id": other.json()["id"], "confirm_entity_name": entity["entity_name"]},
        headers=headers,
    )
    assert resp.status_code == 422, resp.text
    assert "own company" in resp.text


def test_every_entity_scoped_table_is_either_moved_or_deliberately_excluded():
    """The list of tables an ownership transfer rewrites is discovered from the ORM,
    not hand-maintained, because a stale list fails *silently* — the rows it forgot
    stay readable to the old owner. This pins the exclusions so adding one is a
    decision rather than an oversight."""
    from app.models.base import Base
    from app.services.secretarial.ownership import _NEVER_MOVE, movable_tables

    moved = {t.name for t in movable_tables()}
    # `metadata.tables`, deliberately not `sorted_tables`: sorting degrades when FK
    # cycles exist, and if it ever dropped a table both sides of this comparison
    # would lose it together and the test would pass while the transfer silently
    # left rows behind — the exact failure it exists to catch.
    every = Base.metadata.tables.values()
    entity_scoped = {t.name for t in every if "entity_id" in t.c and "company_id" in t.c}
    unaccounted = entity_scoped - moved - set(_NEVER_MOVE)
    assert not unaccounted, f"entity-scoped tables neither moved nor excluded: {unaccounted}"
    # And the exclusions must be real tables, so a rename cannot leave a dead entry
    # quietly protecting nothing.
    all_tables = {t.name for t in every}
    assert set(_NEVER_MOVE) <= all_tables, set(_NEVER_MOVE) - all_tables


# --- Every advertised gate is actually wired ---------------------------------------
#
# The approvals screen offers six actions. Until this section only two of them (CTC
# issue, compliance waive) did anything, so a firm could tick "Reversing a share
# transfer" and nothing would happen: a control that looks on and is off, which is
# worse than no control. One test per action, each asserting that the action is HELD
# (202, nothing moved) rather than merely that a request row appears.


async def _gate(client, headers, *actions: str) -> None:
    resp = await client.put(
        f"{API}/secretarial/approval-settings",
        json={"require_approval_for": list(actions)},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text


async def _checker(client, admin_headers, company_id: str, email: str) -> dict:
    _user, headers = await _login(client, admin_headers, email, company_id, ["Company Secretary"])
    return headers


async def _approve(client, checker_headers, approval_id: str, note: str = "Reviewed, fine") -> dict:
    resp = await client.post(
        f"{API}/secretarial/approvals/{approval_id}/decide",
        json={"approve": True, "decision_note": note},
        headers=checker_headers,
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


async def _publish_ctc_pack() -> None:
    """Publish the real `certified-true-copy` pack from the seed catalogue.

    Issuing a CTC renders a document, and rendering needs a *published* pack: that is
    the publish gate of plan section 2.12 doing its job. The ctx fixture seeds no
    content, so these tests publish the actual shipped pack, under the same loudly
    placeholder reviewer the demo scenario uses, rather than a hand-made stand-in that
    could drift from what production renders.
    """
    import json
    from datetime import UTC, date, datetime

    from sqlalchemy import select

    from app.core.database import async_session_factory
    from app.models.secretarial import SecretarialContentPack

    seed = pathlib.Path(__file__).resolve().parents[2] / "data" / "seeds" / "secretarial_content_packs.json"
    pack = next(p for p in json.loads(seed.read_text(encoding="utf-8")) if p["code"] == "certified-true-copy")
    async with async_session_factory() as db:
        if await db.scalar(select(SecretarialContentPack.id).where(SecretarialContentPack.code == pack["code"])):
            return
        db.add(
            SecretarialContentPack(
                company_id=None,
                code=pack["code"],
                version=1,
                title=pack["title"],
                event_type=pack["event_type"],
                applies_to_kinds=pack.get("applies_to_kinds"),
                fragments=pack["fragments"],
                variables=pack.get("variables"),
                compliance_meta=pack.get("compliance_meta"),
                source_ref=pack.get("source_ref"),
                review_status="published",
                reviewer_name="Test Reviewer (placeholder, NOT a real sign-off)",
                reviewer_credential="ACS 00000",
                reviewed_on=date(2026, 1, 1),
                published_at=datetime.now(UTC),
                effective_from=date(2020, 1, 1),
                is_system=True,
            )
        )
        await db.commit()


def _ctc_body(entity_id: str, text: str) -> dict:
    return {
        "entity_id": entity_id,
        "passage_mode": "other",
        "resolution_text": text,
        "certified_on": "2026-09-01",
        "issued_to": "HDFC Bank",
        "signatories": [{"name": "Priya Sharma", "designation": "Director"}],
    }


async def test_a_ctc_approval_cannot_be_spent_on_a_different_resolution(ctx):
    """For an action that CREATES something there is no row to key the approval on.
    Keying it on the entity alone would let one approval certify any resolution for
    that entity, which is exactly the substitution a second signature exists to stop."""
    client, company, headers = ctx
    await _publish_ctc_pack()
    entity_id = await _entity(client, headers)
    checker = await _checker(client, headers, company["id"], "ctcbind@example.com")
    await _gate(client, headers, "ctc.issue")

    reviewed = "RESOLVED THAT the company opens a current account with HDFC Bank."
    swapped = "RESOLVED THAT the company gives a corporate guarantee of Rs 5 crore."

    held = await client.post(f"{API}/secretarial/ctcs", json=_ctc_body(entity_id, reviewed), headers=headers)
    assert held.status_code == 202, held.text
    await _approve(client, checker, held.json()["approval_id"])

    # A different resolution is a NEW request. The approval is not spent, and not
    # usable, on it.
    other = await client.post(f"{API}/secretarial/ctcs", json=_ctc_body(entity_id, swapped), headers=headers)
    assert other.status_code == 202, other.text
    assert other.json()["approval_id"] != held.json()["approval_id"]

    # The one that was actually reviewed goes through.
    done = await client.post(f"{API}/secretarial/ctcs", json=_ctc_body(entity_id, reviewed), headers=headers)
    assert done.status_code == 201, done.text
    assert done.json()["resolution_text"] == reviewed


async def test_a_spent_approval_keeps_the_checkers_decision(ctx):
    """guard() used to mark a spent approval `withdrawn` and overwrite the checker's
    note with "Used": the moment a second signature was relied on it stopped being
    visible as one. An approval trail that erases itself when used is not a trail."""
    client, company, headers = ctx
    await _publish_ctc_pack()
    entity_id = await _entity(client, headers)
    checker = await _checker(client, headers, company["id"], "spent@example.com")
    await _gate(client, headers, "ctc.issue")

    body = _ctc_body(entity_id, "RESOLVED THAT the registered office be shifted.")
    held = await client.post(f"{API}/secretarial/ctcs", json=body, headers=headers)
    assert held.status_code == 202, held.text
    await _approve(client, checker, held.json()["approval_id"], note="Minutes checked against original")
    assert (await client.post(f"{API}/secretarial/ctcs", json=body, headers=headers)).status_code == 201

    used = await client.get(
        f"{API}/secretarial/approvals", params={"status": "used"}, headers=checker
    )
    assert used.status_code == 200, used.text
    row = next(a for a in used.json()["items"] if a["id"] == held.json()["approval_id"])
    assert row["decision_note"] == "Minutes checked against original"
    assert row["decided_by"] and row["decided_at"]

    # And it cannot be spent twice: a second identical CTC needs a fresh approval.
    again = await client.post(f"{API}/secretarial/ctcs", json=body, headers=headers)
    assert again.status_code == 202, again.text


async def test_recording_a_submitted_filing_is_gated_but_a_prepared_one_is_not(ctx):
    """A `prepared` row is only a reminder and must stay free, which is also what lets
    an allotment raise its PAS-3 draft without each one needing a second signature.
    What closes an obligation on the record is a *submitted* filing."""
    client, company, headers = ctx
    entity_id = await _entity(client, headers)
    checker = await _checker(client, headers, company["id"], "filing@example.com")
    await _gate(client, headers, "filing.record")

    prepared = await client.post(
        f"{API}/secretarial/filings",
        json={"entity_id": entity_id, "form_code": "AOC-4", "fy": "2025-26", "status": "prepared"},
        headers=headers,
    )
    assert prepared.status_code == 201, prepared.text

    submitted = {
        "entity_id": entity_id,
        "form_code": "AOC-4",
        "fy": "2025-26",
        "status": "filed",
        "srn": "F12345678",
        "filed_on": "2026-10-20",
    }
    held = await client.post(f"{API}/secretarial/filings", json=submitted, headers=headers)
    assert held.status_code == 202, held.text
    assert held.json()["action"] == "filing.record"

    listed = await client.get(f"{API}/secretarial/filings", params={"entity_id": entity_id}, headers=headers)
    assert [f["status"] for f in listed.json()["items"]] == ["prepared"], "the held filing must not exist yet"

    await _approve(client, checker, held.json()["approval_id"])
    done = await client.post(f"{API}/secretarial/filings", json=submitted, headers=headers)
    assert done.status_code == 201, done.text
    assert done.json()["srn"] == "F12345678"

    # A different SRN is a different filing and is not covered by that approval.
    other = await client.post(
        f"{API}/secretarial/filings", json={**submitted, "srn": "F99999999"}, headers=headers
    )
    assert other.status_code == 202, other.text


async def _held_meeting(company_id: str, entity_id: str) -> str:
    """A board meeting that has happened, which is what an approval is checked against."""
    from datetime import date

    from app.core.database import async_session_factory, set_company_context
    from app.models.secretarial import SecretarialMeeting

    async with async_session_factory() as db:
        await set_company_context(db, company_id)
        meeting = SecretarialMeeting(
            company_id=uuid.UUID(company_id),
            entity_id=uuid.UUID(entity_id),
            meeting_type="board",
            title="Board meeting",
            fy="2025-26",
            scheduled_at=date(2026, 6, 1),
            status="held",
        )
        db.add(meeting)
        await db.commit()
        return str(meeting.id)


async def test_reverting_a_share_transfer_is_held_for_a_checker(ctx):
    client, company, headers = ctx
    entity_id = await _entity(client, headers)
    checker = await _checker(client, headers, company["id"], "revert@example.com")
    meeting_id = await _held_meeting(company["id"], entity_id)

    lodged = await client.post(
        f"{API}/secretarial/capital/transfers",
        json={
            "entity_id": entity_id,
            "transferor_name": "Priya Sharma",
            "transferee_name": "Rahul Mehta",
            "no_of_shares": "100",
            "consideration": "10000",
            "executed_on": "2026-06-02",
        },
        headers=headers,
    )
    assert lodged.status_code == 201, lodged.text
    transfer_id = lodged.json()["id"]
    approved = await client.post(
        f"{API}/secretarial/capital/transfers/{transfer_id}/approve",
        json={"board_meeting_id": meeting_id},
        headers=headers,
    )
    assert approved.status_code == 200, approved.text
    posted = await client.post(
        f"{API}/secretarial/capital/transfers/{transfer_id}/post",
        json={"issue_certificate": False},
        headers=headers,
    )
    assert posted.status_code == 200, posted.text
    assert posted.json()["status"] == "issued_posted"

    await _gate(client, headers, "transfer.revert")
    reason = {"reason": "The consideration never cleared"}
    held = await client.post(
        f"{API}/secretarial/capital/transfers/{transfer_id}/revert", json=reason, headers=headers
    )
    assert held.status_code == 202, held.text

    still = await client.get(f"{API}/secretarial/capital/transfers", params={"entity_id": entity_id}, headers=headers)
    assert still.json()["items"][0]["status"] == "issued_posted", "held means nothing has moved"

    await _approve(client, checker, held.json()["approval_id"])
    done = await client.post(
        f"{API}/secretarial/capital/transfers/{transfer_id}/revert", json=reason, headers=headers
    )
    assert done.status_code == 200, done.text
    assert done.json()["status"] == "reverted"
    assert done.json()["reverted_reason"] == "The consideration never cleared"


async def test_approving_a_capital_event_is_held_for_a_checker(ctx):
    from app.core.database import async_session_factory, set_company_context
    from app.models.secretarial import SecretarialCapitalEvent

    client, company, headers = ctx
    entity_id = await _entity(client, headers)
    checker = await _checker(client, headers, company["id"], "capital@example.com")
    meeting_id = await _held_meeting(company["id"], entity_id)

    async with async_session_factory() as db:
        await set_company_context(db, company["id"])
        event = SecretarialCapitalEvent(
            company_id=uuid.UUID(company["id"]),
            entity_id=uuid.UUID(entity_id),
            event_type="right_issue",
            title="Rights issue of 5,000 shares",
            share_class="Equity",
            status="draft",
            board_meeting_id=uuid.UUID(meeting_id),
        )
        db.add(event)
        await db.commit()
        event_id = str(event.id)

    await _gate(client, headers, "capital.approve")
    held = await client.post(f"{API}/secretarial/capital/events/{event_id}/approve", headers=headers)
    assert held.status_code == 202, held.text

    events = await client.get(f"{API}/secretarial/capital/events", params={"entity_id": entity_id}, headers=headers)
    assert events.json()["items"][0]["status"] == "draft"

    await _approve(client, checker, held.json()["approval_id"])
    done = await client.post(f"{API}/secretarial/capital/events/{event_id}/approve", headers=headers)
    assert done.status_code == 200, done.text
    assert done.json()["status"] == "approved"


async def test_handing_over_a_client_is_held_and_the_records_do_not_move(ctx):
    """The one action with no undo, so the one most worth a second signature. Held
    means the rows are still where they were, not merely that a request exists."""
    from sqlalchemy import select

    from app.core.database import async_session_factory, set_company_context
    from app.models.secretarial import SecretarialEntity

    client, firm_company, headers = ctx
    checker = await _checker(client, headers, firm_company["id"], "handover@example.com")

    new_tenant = await client.post(
        f"{API}/companies",
        json={"company_name": "Held Textiles Pvt Ltd", "abbr": "HELD", "default_currency": "INR", "country_code": "IN"},
        headers=headers,
    )
    assert new_tenant.status_code == 201, new_tenant.text
    to_company_id = new_tenant.json()["id"]

    managed = await client.post(
        f"{API}/secretarial/entities",
        json={"entity_name": "Held Textiles Pvt Ltd", "kind": "company", "entity_class": "private", "cin": "U17110MH2019PTC000222"},
        headers=headers,
    )
    assert managed.status_code == 201, managed.text
    entity_id = managed.json()["id"]

    await _gate(client, headers, "entity.transfer_ownership")
    body = {"to_company_id": to_company_id, "confirm_entity_name": "Held Textiles Pvt Ltd", "keep_access": True}
    held = await client.post(f"{API}/secretarial/entities/{entity_id}/transfer-ownership", json=body, headers=headers)
    assert held.status_code == 202, held.text

    async with async_session_factory() as db:
        await set_company_context(db, firm_company["id"])
        row = await db.scalar(select(SecretarialEntity).where(SecretarialEntity.id == uuid.UUID(entity_id)))
        assert row is not None and str(row.company_id) == firm_company["id"], "it must not have moved"

    await _approve(client, checker, held.json()["approval_id"])
    done = await client.post(f"{API}/secretarial/entities/{entity_id}/transfer-ownership", json=body, headers=headers)
    assert done.status_code == 200, done.text
    assert done.json()["to_company_id"] == to_company_id
