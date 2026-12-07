"""Integration: Engagement delegation — Privacy Phase 5 (generalized scope).

Exercises the ladder with two REAL, non-superuser logins, not the ``ctx`` fixture's
System Manager — which short-circuits every permission check and would prove
nothing regardless of whether the projected roles were actually correct (the
exact pitfall commit ``d0964ff``/``scripts/seed_secretarial_demo.py`` called
out for the original CS-only ladder). The client side still acts as the ctx
admin (creating companies/users/engagements is itself gated on ordinary
permissions the admin legitimately holds); the firm side is a fresh user with
zero roles until an engagement actually grants some.
"""

import uuid

import pytest
import pytest_asyncio

pytestmark = pytest.mark.asyncio

API = "/api/v1"

# The projected role names this module's tests activate. user_roles.role is a real
# FK to roles.name (app/models/core.py), so an activation attempt fails outright if
# the row isn't there first — in production these come from data/seeds/roles.json
# via scripts/seed.py's bootstrap step, but the ctx fixture's minimal schema only
# ever seeds "System Manager" itself, so this module seeds the rest directly.
_DELEGATED_ROLES = (
    "Delegated CS Secretarial",
    "Delegated CS Observer",
    "Delegated CS Facts",
    "Delegated CS Reports",
    "Delegated CS Ledger",
    "Delegated CS Banking",
    "Delegated CA Bookkeeping",
)


# Doctypes the secretarial rung needs a real grant on, for the tests that drive the
# delegated session through actual endpoints rather than only inspecting
# projected_roles. Kept small on purpose — these mirror scripts/seed.py's own
# _SECRETARIAL_DOCTYPES entries, not the whole catalogue.
_SECRETARIAL_GRANTS = (
    "Secretarial Entity",
    "Secretarial Compliance Item",
    "Engagement Invitation",
    # The record-level tests fetch individual rows by id, which needs the read grant
    # on each doctype. The point they make is about entity scoping, not permissions.
    "Secretarial Meeting",
    "Secretarial Document",
    "Secretarial Task",
    "Secretarial Person",
)


@pytest_asyncio.fixture(autouse=True)
async def _delegated_roles_seeded(ctx):  # noqa: ARG001 — depended on only for ordering: it builds the schema
    from sqlalchemy import select

    from app.core.database import async_session_factory
    from app.models.core import Role, RolePermission

    async with async_session_factory() as db:
        existing = set((await db.execute(select(Role.name))).scalars().all())
        for name in _DELEGATED_ROLES:
            if name not in existing:
                db.add(Role(name=name, is_system=True))
        await db.flush()
        # The one real functional check in this module (can the write rung actually
        # read Journal Entry) needs the matching grant present, same as
        # scripts/seed.py's own for this role — everything else here only asserts
        # on projected_roles contents, which doesn't need a RolePermission row.
        db.add(
            RolePermission(
                role="Delegated CA Bookkeeping",
                doctype="Journal Entry",
                company_id=None,
                can_read=True,
                can_write=True,
                can_create=True,
                can_submit=True,
                can_report=True,
            )
        )
        # The read-only ledger rung. scripts/seed.py grants this in production; the
        # ctx fixture's minimal schema seeds no RolePermission rows at all, so the
        # end-to-end read test below would 403 before the middleware ever ran.
        db.add(
            RolePermission(
                role="Delegated CS Ledger",
                doctype="Journal Entry",
                company_id=None,
                can_read=True,
                can_report=True,
            )
        )
        for doctype in _SECRETARIAL_GRANTS:
            db.add(
                RolePermission(
                    role="Delegated CS Secretarial",
                    doctype=doctype,
                    company_id=None,
                    can_read=True,
                    can_write=True,
                    can_create=True,
                    can_report=True,
                )
            )
        # The bottom rung of the ladder: summary figures and nothing else. Its own
        # doctype since migration 0109 — before that this role held no grant at all.
        db.add(
            RolePermission(
                role="Delegated CS Facts",
                doctype="Secretarial Financial Facts",
                company_id=None,
                can_read=True,
                can_report=True,
            )
        )
        await db.commit()


async def _second_company(client, headers, name: str, abbr: str) -> dict:
    resp = await client.post(
        f"{API}/companies",
        json={"company_name": name, "abbr": abbr, "default_currency": "INR", "country_code": "IN"},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _new_login(client, admin_headers, email: str, company_id: str) -> tuple[dict, dict]:
    """A fresh user with one baseline role at their own firm — engagement.py's
    _firm_user_ids() requires holding *some* role scoped to the firm to even be
    nameable in grant_to_user_ids (real anti-tampering check: a client
    shouldn't be able to grant access to an arbitrary account that has nothing
    to do with the firm). "System Manager" only because it's the one role the
    ctx fixture's minimal schema is guaranteed to have seeded (ctx doesn't run
    scripts/seed.py's full role catalogue) — not for its usual
    bypass-everything meaning, which never applies here: it's held at the firm
    company, not the client company every assertion below actually probes, and
    switch-company only ever mints a token from roles held at the *target*
    company.
    """
    password = "Passw0rd!xyz"
    resp = await client.post(
        f"{API}/users",
        json={
            "email": email,
            "first_name": "Delegate",
            "password": password,
            "default_company_id": company_id,
            "roles": ["System Manager"],
        },
        headers=admin_headers,
    )
    assert resp.status_code == 201, resp.text
    user = resp.json()
    login = await client.post(f"{API}/auth/login", json={"email": email, "password": password})
    assert login.status_code == 200, login.text
    return user, {"Authorization": f"Bearer {login.json()['access_token']}"}


async def _client_entity_id(client, headers) -> str:
    resp = await client.post(f"{API}/secretarial/bootstrap", headers=headers)
    assert resp.status_code == 200, resp.text
    resp = await client.get(f"{API}/secretarial/entities", headers=headers)
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    assert items, "bootstrap should have created a self-entity"
    return items[0]["id"]


async def _extra_entity(client, headers, name: str, cin: str) -> str:
    """A second entity in the client's tenant — the sibling a narrow grant must not reach."""
    resp = await client.post(
        f"{API}/secretarial/entities",
        json={"entity_name": name, "kind": "company", "entity_class": "private", "cin": cin},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


async def _grant(client, admin_headers, *, entity_id, firm_id, user_ids, **terms) -> dict:
    """Create and activate one engagement. Returns the activated engagement."""
    body = {
        "entity_id": entity_id,
        "firm_company_id": firm_id,
        "grant_to_user_ids": user_ids,
        **terms,
    }
    resp = await client.post(f"{API}/secretarial/engagements", json=body, headers=admin_headers)
    assert resp.status_code == 201, resp.text
    engagement_id = resp.json()["id"]
    resp = await client.post(
        f"{API}/secretarial/engagements/{engagement_id}/activate", headers=admin_headers
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


async def _switch(client, firm_headers, company_id) -> dict:
    resp = await client.post(
        f"{API}/auth/switch-company", json={"company_id": company_id}, headers=firm_headers
    )
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


async def test_accounting_scope_grants_bookkeeping_and_nothing_secretarial(ctx):
    client, client_company, admin_headers = ctx
    firm = await _second_company(client, admin_headers, "CA Firm Co", "CAFM")
    entity_id = await _client_entity_id(client, admin_headers)
    firm_user, firm_headers = await _new_login(client, admin_headers, "ca-delegate@example.com", firm["id"])

    # Before any engagement: the firm user cannot even switch into the client.
    resp = await client.post(
        f"{API}/auth/switch-company", json={"company_id": client_company["id"]}, headers=firm_headers
    )
    assert resp.status_code == 403, resp.text

    create = await client.post(
        f"{API}/secretarial/engagements",
        json={
            "entity_id": entity_id,
            "firm_company_id": firm["id"],
            "scope": "accounting",
            "financial_access": "ledger_write",
            "grant_to_user_ids": [firm_user["id"]],
        },
        headers=admin_headers,
    )
    assert create.status_code == 201, create.text
    engagement = create.json()
    assert engagement["scope"] == "accounting"

    activate = await client.post(
        f"{API}/secretarial/engagements/{engagement['id']}/activate", headers=admin_headers
    )
    assert activate.status_code == 200, activate.text
    projected = set(activate.json()["projected_roles"])
    assert projected == {"Delegated CS Facts", "Delegated CS Reports", "Delegated CS Ledger", "Delegated CA Bookkeeping"}
    assert "Delegated CS Secretarial" not in projected
    assert "Delegated CS Observer" not in projected

    summary = await client.get(
        f"{API}/secretarial/engagements/{engagement['id']}/access-summary", headers=admin_headers
    )
    assert summary.status_code == 200, summary.text
    assert summary.json()["secretarial"] == "Not part of this engagement."
    assert "bookkeeping" in summary.json()["financial"].lower()

    # After activation: the firm user's OWN token — not the admin's — can now
    # switch in and really exercise what got projected.
    switch = await client.post(
        f"{API}/auth/switch-company", json={"company_id": client_company["id"]}, headers=firm_headers
    )
    assert switch.status_code == 200, switch.text
    delegate_headers = {"Authorization": f"Bearer {switch.json()['access_token']}"}

    # Financial (write rung): read access to the ledger doctype really works.
    resp = await client.get(f"{API}/journal-entries", headers=delegate_headers)
    assert resp.status_code == 200, resp.text

    # Secretarial: scope="accounting" projected no secretarial role, so a
    # secretarial-only doctype stays 403 even though the grant is fully active.
    resp = await client.get(f"{API}/secretarial/entities", headers=delegate_headers)
    assert resp.status_code == 403, resp.text

    # Revoke: roles vanish in the same transaction: the delegate's *next*
    # switch-company attempt goes back to 403.
    end = await client.post(
        f"{API}/secretarial/engagements/{engagement['id']}/end",
        json={"ended_reason": "test complete"},
        headers=admin_headers,
    )
    assert end.status_code == 200, end.text
    resp = await client.post(
        f"{API}/auth/switch-company", json={"company_id": client_company["id"]}, headers=firm_headers
    )
    assert resp.status_code == 403, resp.text


async def test_secretarial_scope_still_grants_only_secretarial_roles(ctx):
    """Regression guard: the original CS-only ladder (scope defaults to
    "secretarial") must keep projecting exactly what it always did."""
    client, client_company, admin_headers = ctx
    firm = await _second_company(client, admin_headers, "CS Practice Co", "CSPR")
    entity_id = await _client_entity_id(client, admin_headers)
    firm_user, _ = await _new_login(client, admin_headers, "cs-delegate@example.com", firm["id"])

    create = await client.post(
        f"{API}/secretarial/engagements",
        json={
            "entity_id": entity_id,
            "firm_company_id": firm["id"],
            "secretarial_access": "write",
            "financial_access": "none",
            "grant_to_user_ids": [firm_user["id"]],
        },
        headers=admin_headers,
    )
    assert create.status_code == 201, create.text
    assert create.json()["scope"] == "secretarial"  # default, unset explicitly

    activate = await client.post(
        f"{API}/secretarial/engagements/{create.json()['id']}/activate", headers=admin_headers
    )
    assert activate.status_code == 200, activate.text
    assert activate.json()["projected_roles"] == ["Delegated CS Secretarial"]


async def test_ledger_write_rejected_outside_accounting_scope(ctx):
    client, _client_company, admin_headers = ctx
    firm = await _second_company(client, admin_headers, "Bad Scope Co", "BADS")
    entity_id = await _client_entity_id(client, admin_headers)

    resp = await client.post(
        f"{API}/secretarial/engagements",
        json={
            "entity_id": entity_id,
            "firm_company_id": firm["id"],
            "scope": "secretarial",
            "financial_access": "ledger_write",
        },
        headers=admin_headers,
    )
    assert resp.status_code == 422, resp.text
    assert "ledger_write" in resp.text


async def test_both_scope_grants_secretarial_and_financial_roles(ctx):
    client, client_company, admin_headers = ctx
    firm = await _second_company(client, admin_headers, "Both Scope Co", "BOTH")
    entity_id = await _client_entity_id(client, admin_headers)
    firm_user, _ = await _new_login(client, admin_headers, "both-delegate@example.com", firm["id"])

    create = await client.post(
        f"{API}/secretarial/engagements",
        json={
            "entity_id": entity_id,
            "firm_company_id": firm["id"],
            "scope": "both",
            "secretarial_access": "read",
            "financial_access": "reports_read",
            "grant_to_user_ids": [firm_user["id"]],
        },
        headers=admin_headers,
    )
    assert create.status_code == 201, create.text

    activate = await client.post(
        f"{API}/secretarial/engagements/{create.json()['id']}/activate", headers=admin_headers
    )
    assert activate.status_code == 200, activate.text
    projected = set(activate.json()["projected_roles"])
    assert projected == {"Delegated CS Observer", "Delegated CS Facts", "Delegated CS Reports"}


# --- Entity scoping: the grant is over ONE entity ----------------------------------


async def test_a_grant_over_one_entity_does_not_expose_the_others(ctx):
    """The headline claim of plan §2.2 — "scoped to a single entity, never to a whole
    tenant" — which was true of the design and not of the code until migration 0109.

    Roles are company-scoped, so activating a grant used to hand the firm every
    entity in the client's group. Here the client owns two and delegates one.
    """
    client, client_company, admin_headers = ctx
    firm = await _second_company(client, admin_headers, "Scoped CS", "SCCS")
    granted_entity = await _client_entity_id(client, admin_headers)
    other_entity = await _extra_entity(
        client, admin_headers, "Sibling Holdings", "U11111MH2020PTC000001"
    )
    firm_user, firm_headers = await _new_login(client, admin_headers, "scoped@example.com", firm["id"])

    await _grant(
        client,
        admin_headers,
        entity_id=granted_entity,
        firm_id=firm["id"],
        user_ids=[firm_user["id"]],
        secretarial_access="write",
        financial_access="none",
    )
    delegate = await _switch(client, firm_headers, client_company["id"])

    # The list is narrowed, not merely the detail route: an entity switcher that
    # offered the sibling and only failed on opening it would still have disclosed
    # that the sibling exists.
    resp = await client.get(f"{API}/secretarial/entities", headers=delegate)
    assert resp.status_code == 200, resp.text
    visible = {e["id"] for e in resp.json()["items"]}
    assert visible == {granted_entity}, visible

    # And the sibling reads as absent rather than forbidden — a 403 would confirm
    # that something is there to be forbidden.
    resp = await client.get(f"{API}/secretarial/entities/{other_entity}", headers=delegate)
    assert resp.status_code == 404, resp.text

    resp = await client.get(f"{API}/secretarial/entities/{granted_entity}", headers=delegate)
    assert resp.status_code == 200, resp.text

    # The client's own people are unrestricted — they hold no access rows at all,
    # which is the asymmetry that makes this safe to switch on for a live database.
    resp = await client.get(f"{API}/secretarial/entities", headers=admin_headers)
    assert resp.status_code == 200, resp.text
    assert {e["id"] for e in resp.json()["items"]} == {granted_entity, other_entity}


async def test_compliance_list_is_scoped_too_not_just_the_entity_route(ctx):
    """A list endpoint with no entity filter names no entity, so get_entity cannot
    defend it. This is the case that needed scope_entities()."""
    client, client_company, admin_headers = ctx
    firm = await _second_company(client, admin_headers, "List Scope CS", "LSCS")
    granted_entity = await _client_entity_id(client, admin_headers)
    await _extra_entity(client, admin_headers, "Unseen Sibling", "U11111MH2020PTC000002")
    firm_user, firm_headers = await _new_login(
        client, admin_headers, "listscope@example.com", firm["id"]
    )

    await _grant(
        client,
        admin_headers,
        entity_id=granted_entity,
        firm_id=firm["id"],
        user_ids=[firm_user["id"]],
        financial_access="none",
    )
    delegate = await _switch(client, firm_headers, client_company["id"])

    resp = await client.get(f"{API}/secretarial/compliance/items", headers=delegate)
    assert resp.status_code == 200, resp.text
    for item in resp.json()["items"]:
        assert item["entity_id"] == granted_entity, item


# --- Revocation must not take a sibling grant down with it -------------------------


async def test_ending_one_engagement_leaves_a_sibling_grant_working(ctx):
    """Two entities of one client, both delegated to the same firm and the same user.

    Roles are company-scoped, so both grants project into the same ``user_roles``
    rows, and revoking by (user, company, role) used to delete the survivor's access
    while its own record still read ``active`` — access and the record disagreeing is
    the worst of the available failures.
    """
    client, client_company, admin_headers = ctx
    firm = await _second_company(client, admin_headers, "Two Client CS", "TCCS")
    first_entity = await _client_entity_id(client, admin_headers)
    second_entity = await _extra_entity(
        client, admin_headers, "Second Sub", "U11111MH2020PTC000003"
    )
    firm_user, firm_headers = await _new_login(client, admin_headers, "sibling@example.com", firm["id"])

    first = await _grant(
        client, admin_headers, entity_id=first_entity, firm_id=firm["id"],
        user_ids=[firm_user["id"]], financial_access="none",
    )
    await _grant(
        client, admin_headers, entity_id=second_entity, firm_id=firm["id"],
        user_ids=[firm_user["id"]], financial_access="none",
    )

    delegate = await _switch(client, firm_headers, client_company["id"])
    listed = await client.get(f"{API}/secretarial/entities", headers=delegate)
    assert {e["id"] for e in listed.json()["items"]} == {first_entity, second_entity}

    resp = await client.post(
        f"{API}/secretarial/engagements/{first['id']}/end",
        json={"ended_reason": "first engagement complete"},
        headers=admin_headers,
    )
    assert resp.status_code == 200, resp.text

    # Still has access — through the surviving grant, and to its entity only.
    delegate = await _switch(client, firm_headers, client_company["id"])
    listed = await client.get(f"{API}/secretarial/entities", headers=delegate)
    assert {e["id"] for e in listed.json()["items"]} == {second_entity}


# --- Suspend and resume ------------------------------------------------------------


async def test_suspend_withdraws_access_and_resume_restores_it(ctx):
    """``suspended`` was in the status CHECK constraint from migration 0094 with
    nothing able to reach it. A client pausing a firm should not have to choose
    between leaving access live and tearing the relationship down."""
    client, client_company, admin_headers = ctx
    firm = await _second_company(client, admin_headers, "Pausable CS", "PSCS")
    entity_id = await _client_entity_id(client, admin_headers)
    firm_user, firm_headers = await _new_login(client, admin_headers, "pause@example.com", firm["id"])

    engagement = await _grant(
        client, admin_headers, entity_id=entity_id, firm_id=firm["id"],
        user_ids=[firm_user["id"]], financial_access="none",
    )
    await _switch(client, firm_headers, client_company["id"])  # works while active

    resp = await client.post(
        f"{API}/secretarial/engagements/{engagement['id']}/suspend",
        json={"reason": "fee dispute"},
        headers=admin_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "suspended"
    assert resp.json()["projected_roles"] == []

    # Access is gone as completely as on a revoke.
    resp = await client.post(
        f"{API}/auth/switch-company", json={"company_id": client_company["id"]}, headers=firm_headers
    )
    assert resp.status_code == 403, resp.text

    resp = await client.post(
        f"{API}/secretarial/engagements/{engagement['id']}/resume", headers=admin_headers
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "active"
    assert resp.json()["suspended_at"] is None

    delegate = await _switch(client, firm_headers, client_company["id"])
    resp = await client.get(f"{API}/secretarial/entities", headers=delegate)
    assert resp.status_code == 200, resp.text


async def test_a_firm_cannot_suspend_or_resume_its_own_engagement(ctx):
    """Invariant 1: every change to a grant belongs to the side that owns the data."""
    client, client_company, admin_headers = ctx
    firm = await _second_company(client, admin_headers, "Cannot Pause Self", "CPSF")
    entity_id = await _client_entity_id(client, admin_headers)
    firm_user, firm_headers = await _new_login(client, admin_headers, "nopause@example.com", firm["id"])
    engagement = await _grant(
        client, admin_headers, entity_id=entity_id, firm_id=firm["id"],
        user_ids=[firm_user["id"]], financial_access="none",
    )
    delegate = await _switch(client, firm_headers, client_company["id"])
    resp = await client.post(
        f"{API}/secretarial/engagements/{engagement['id']}/suspend", json={}, headers=delegate
    )
    # Refused for want of the permission atom, or refused as not-theirs. Never 200.
    assert resp.status_code in (403, 404), resp.text


# --- Invitations: either side may start the relationship ---------------------------


async def test_client_issues_an_invitation_and_the_firm_redeems_it(ctx):
    """The client already had a way to grant access. This is the same outcome reached
    by handing over a code instead of knowing the firm's company id."""
    client, client_company, admin_headers = ctx
    firm = await _second_company(client, admin_headers, "Redeeming CS", "RDCS")
    entity_id = await _client_entity_id(client, admin_headers)
    firm_user, firm_headers = await _new_login(client, admin_headers, "redeem@example.com", firm["id"])

    issued = await client.post(
        f"{API}/secretarial/engagement-invitations",
        json={
            "side": "client",
            "entity_id": entity_id,
            "secretarial_access": "write",
            "financial_access": "none",
        },
        headers=admin_headers,
    )
    assert issued.status_code == 201, issued.text
    code = issued.json()["code"]
    assert len(code.split("-")) == 3, code
    # The plain-language summary travels with the code, not after the fact.
    assert "statutory records" in issued.json()["access_summary"]["secretarial"]

    preview = await client.post(
        f"{API}/secretarial/engagement-invitations/preview",
        json={"code": code},
        headers=firm_headers,
    )
    assert preview.status_code == 200, preview.text
    assert preview.json()["side"] == "client"
    assert preview.json()["needs_entity_choice"] is False
    assert preview.json()["entity_name"]

    redeemed = await client.post(
        f"{API}/secretarial/engagement-invitations/redeem",
        json={"code": code, "grant_to_user_ids": [firm_user["id"]]},
        headers=firm_headers,
    )
    assert redeemed.status_code == 200, redeemed.text
    engagement = redeemed.json()
    assert engagement["status"] == "active", engagement
    assert engagement["initiated_by"] == "client"

    # The firm can now actually get in, and only to the named entity.
    delegate = await _switch(client, firm_headers, client_company["id"])
    listed = await client.get(f"{API}/secretarial/entities", headers=delegate)
    assert listed.status_code == 200, listed.text
    assert {e["id"] for e in listed.json()["items"]} == {entity_id}

    # Single use.
    again = await client.post(
        f"{API}/secretarial/engagement-invitations/redeem",
        json={"code": code, "grant_to_user_ids": [firm_user["id"]]},
        headers=firm_headers,
    )
    assert again.status_code == 404, again.text


async def test_a_firm_can_request_access_and_the_client_chooses_the_entity(ctx):
    """The direction that did not exist before. A practice cannot see a prospective
    client's entities at all — RLS hides the tenant — so it proposes terms and the
    client picks which entity they apply to when they accept."""
    client, client_company, admin_headers = ctx
    firm = await _second_company(client, admin_headers, "Asking CS", "ASCS")
    entity_id = await _client_entity_id(client, admin_headers)
    firm_user, firm_headers = await _new_login(client, admin_headers, "asking@example.com", firm["id"])

    # Issued from inside the firm's own tenant, naming no entity.
    firm_ctx = await _switch(client, firm_headers, firm["id"])
    issued = await client.post(
        f"{API}/secretarial/engagement-invitations",
        json={"side": "firm", "financial_access": "none", "message": "Please appoint us as your CS"},
        headers=firm_ctx,
    )
    assert issued.status_code == 201, issued.text
    code = issued.json()["code"]

    # Naming an entity from the firm side is refused — it could only ever be a guess.
    bad = await client.post(
        f"{API}/secretarial/engagement-invitations",
        json={"side": "firm", "entity_id": entity_id},
        headers=firm_ctx,
    )
    assert bad.status_code == 422, bad.text

    preview = await client.post(
        f"{API}/secretarial/engagement-invitations/preview",
        json={"code": code},
        headers=admin_headers,
    )
    assert preview.status_code == 200, preview.text
    assert preview.json()["needs_entity_choice"] is True
    assert preview.json()["message"] == "Please appoint us as your CS"

    # Redeeming without choosing an entity cannot succeed.
    nochoice = await client.post(
        f"{API}/secretarial/engagement-invitations/redeem",
        json={"code": code, "grant_to_user_ids": [firm_user["id"]]},
        headers=admin_headers,
    )
    assert nochoice.status_code == 422, nochoice.text

    redeemed = await client.post(
        f"{API}/secretarial/engagement-invitations/redeem",
        json={"code": code, "entity_id": entity_id, "grant_to_user_ids": [firm_user["id"]]},
        headers=admin_headers,
    )
    assert redeemed.status_code == 200, redeemed.text
    assert redeemed.json()["status"] == "active"
    # Recorded as the firm's approach, not the client's — two situations that read
    # very differently in an audit and used to be indistinguishable.
    assert redeemed.json()["initiated_by"] == "firm"
    assert redeemed.json()["client_company_id"] == client_company["id"]
    assert redeemed.json()["firm_company_id"] == firm["id"]


async def test_redeeming_a_clients_invitation_without_naming_users_gives_access_to_the_redeemer(ctx):
    """Nobody should have to look up a user id to accept an invitation."""
    client, client_company, admin_headers = ctx
    firm = await _second_company(client, admin_headers, "Default Grantee CS", "DGCS")
    entity_id = await _client_entity_id(client, admin_headers)
    firm_user, firm_headers = await _new_login(client, admin_headers, "default-redeemer@example.com", firm["id"])

    issued = await client.post(
        f"{API}/secretarial/engagement-invitations",
        json={"side": "client", "entity_id": entity_id, "financial_access": "none"},
        headers=admin_headers,
    )
    assert issued.status_code == 201, issued.text
    redeemed = await client.post(
        f"{API}/secretarial/engagement-invitations/redeem",
        json={"code": issued.json()["code"]},
        headers=firm_headers,
    )
    assert redeemed.status_code == 200, redeemed.text
    assert redeemed.json()["granted_user_ids"] == [firm_user["id"]]

    delegate = await _switch(client, firm_headers, client_company["id"])
    assert (await client.get(f"{API}/secretarial/entities/{entity_id}", headers=delegate)).status_code == 200


async def test_accepting_a_firms_request_without_naming_users_gives_access_to_whoever_asked(ctx):
    """The client cannot know the firm's staff. The natural grantee is the person at the firm who
    made the request -- and only them: a colleague who did not ask gets nothing."""
    client, client_company, admin_headers = ctx
    firm = await _second_company(client, admin_headers, "Asker CS", "ASKR")
    entity_id = await _client_entity_id(client, admin_headers)
    asker, asker_headers = await _new_login(client, admin_headers, "the-asker@example.com", firm["id"])
    colleague, colleague_headers = await _new_login(client, admin_headers, "the-colleague@example.com", firm["id"])

    issued = await client.post(
        f"{API}/secretarial/engagement-invitations",
        json={"side": "firm", "financial_access": "none"},
        headers=asker_headers,
    )
    assert issued.status_code == 201, issued.text

    redeemed = await client.post(
        f"{API}/secretarial/engagement-invitations/redeem",
        json={"code": issued.json()["code"], "entity_id": entity_id},
        headers=admin_headers,
    )
    assert redeemed.status_code == 200, redeemed.text
    assert redeemed.json()["granted_user_ids"] == [asker["id"]]

    switched = await client.post(
        f"{API}/auth/switch-company", json={"company_id": client_company["id"]}, headers=asker_headers
    )
    assert switched.status_code == 200, switched.text
    refused = await client.post(
        f"{API}/auth/switch-company", json={"company_id": client_company["id"]}, headers=colleague_headers
    )
    assert refused.status_code == 403, "a colleague who did not ask is not granted access"
    _ = colleague


async def test_a_firm_already_confined_to_one_entity_can_accept_a_second_grant_from_the_same_client(ctx):
    """Regression. Redeeming looked the entity up with the redeemer's own confinement applied, so a
    firm that already held a grant on one of the client's entities -- and is therefore confined to
    it -- got "entity not found" for every further entity the client tried to give it."""
    client, client_company, admin_headers = ctx
    firm = await _second_company(client, admin_headers, "Second Grant CS", "SGCS")
    first = await _client_entity_id(client, admin_headers)
    second = await _extra_entity(client, admin_headers, "Second Subsidiary Pvt Ltd", "U11111MH2019PTC000042")
    firm_user, firm_headers = await _new_login(client, admin_headers, "second-grant@example.com", firm["id"])
    await _grant(client, admin_headers, entity_id=first, firm_id=firm["id"], user_ids=[firm_user["id"]])

    # Confined to the first entity, as any delegate is.
    delegate = await _switch(client, firm_headers, client_company["id"])
    assert (await client.get(f"{API}/secretarial/entities/{second}", headers=delegate)).status_code == 404

    issued = await client.post(
        f"{API}/secretarial/engagement-invitations",
        json={"side": "client", "entity_id": second, "financial_access": "none"},
        headers=admin_headers,
    )
    assert issued.status_code == 201, issued.text
    redeemed = await client.post(
        f"{API}/secretarial/engagement-invitations/redeem",
        json={"code": issued.json()["code"]},
        headers=firm_headers,
    )
    assert redeemed.status_code == 200, redeemed.text
    assert redeemed.json()["entity_id"] == second

    # Now the firm holds both, and sees exactly those two.
    delegate = await _switch(client, firm_headers, client_company["id"])
    listed = await client.get(f"{API}/secretarial/entities", headers=delegate)
    assert {e["id"] for e in listed.json()["items"]} == {first, second}


async def test_an_issuer_cannot_redeem_its_own_invitation(ctx):
    """Otherwise a firm could issue a request and accept it itself, which would make
    the whole handshake decorative."""
    client, _client_company, admin_headers = ctx
    firm = await _second_company(client, admin_headers, "Self Redeem", "SLRD")
    entity_id = await _client_entity_id(client, admin_headers)
    issued = await client.post(
        f"{API}/secretarial/engagement-invitations",
        json={"side": "client", "entity_id": entity_id, "financial_access": "none"},
        headers=admin_headers,
    )
    assert issued.status_code == 201, issued.text
    resp = await client.post(
        f"{API}/secretarial/engagement-invitations/redeem",
        json={"code": issued.json()["code"]},
        headers=admin_headers,
    )
    assert resp.status_code == 422, resp.text
    assert firm  # the firm plays no part here; kept so the fixture reads the same


async def test_a_withdrawn_invitation_cannot_be_redeemed(ctx):
    client, _client_company, admin_headers = ctx
    firm = await _second_company(client, admin_headers, "Withdrawn CS", "WDCS")
    entity_id = await _client_entity_id(client, admin_headers)
    _firm_user, firm_headers = await _new_login(
        client, admin_headers, "withdrawn@example.com", firm["id"]
    )
    issued = await client.post(
        f"{API}/secretarial/engagement-invitations",
        json={"side": "client", "entity_id": entity_id, "financial_access": "none"},
        headers=admin_headers,
    )
    assert issued.status_code == 201, issued.text
    code = issued.json()["code"]

    resp = await client.post(
        f"{API}/secretarial/engagement-invitations/{issued.json()['invitation']['id']}/withdraw",
        headers=admin_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "withdrawn"

    resp = await client.post(
        f"{API}/secretarial/engagement-invitations/preview",
        json={"code": code},
        headers=firm_headers,
    )
    assert resp.status_code == 404, resp.text


# --- The audit trail names the firm, not just the user -----------------------------


async def test_a_delegated_action_is_logged_against_the_firm(ctx):
    """Plan §2.2 wants three facts on every entry: who acted, from which firm, on
    whose data. ``audit_logs.acting_company_id`` existed from migration 0094 and was
    never written, so the UI's "everything you do here is logged against your firm"
    was, until now, not true.
    """
    from sqlalchemy import select

    from app.core.database import async_session_factory, set_company_context
    from app.models.core import AuditLog

    client, client_company, admin_headers = ctx
    firm = await _second_company(client, admin_headers, "Audited CS", "AUCS")
    entity_id = await _client_entity_id(client, admin_headers)
    firm_user, firm_headers = await _new_login(client, admin_headers, "audited@example.com", firm["id"])

    await _grant(
        client, admin_headers, entity_id=entity_id, firm_id=firm["id"],
        user_ids=[firm_user["id"]], financial_access="none",
    )
    delegate = await _switch(client, firm_headers, client_company["id"])

    resp = await client.patch(
        f"{API}/secretarial/entities/{entity_id}",
        json={"notes": "Reviewed by the delegated firm"},
        headers=delegate,
    )
    assert resp.status_code == 200, resp.text

    async with async_session_factory() as db:
        await set_company_context(db, client_company["id"])
        rows = (
            await db.execute(
                select(AuditLog).where(
                    AuditLog.doctype == "Secretarial Entity",
                    AuditLog.action == "UPDATE",
                    AuditLog.user_id == firm_user["id"],
                )
            )
        ).scalars().all()
    assert rows, "the delegated update should have been audited at all"
    entry = rows[-1]
    # On whose data...
    assert str(entry.company_id) == client_company["id"]
    # ...and from which firm. This is the assertion that was impossible before.
    assert str(entry.acting_company_id) == firm["id"]


async def test_an_in_house_action_records_no_acting_firm(ctx):
    """The corollary, and the reason the column is nullable: a row with
    acting_company_id set means an outside firm did this. It has to stay null for
    everyone else or it says nothing."""
    from sqlalchemy import select

    from app.core.database import async_session_factory, set_company_context
    from app.models.core import AuditLog

    client, client_company, admin_headers = ctx
    entity_id = await _client_entity_id(client, admin_headers)

    resp = await client.patch(
        f"{API}/secretarial/entities/{entity_id}",
        json={"notes": "Updated by the company's own staff"},
        headers=admin_headers,
    )
    assert resp.status_code == 200, resp.text

    async with async_session_factory() as db:
        await set_company_context(db, client_company["id"])
        rows = (
            await db.execute(
                select(AuditLog).where(
                    AuditLog.doctype == "Secretarial Entity", AuditLog.action == "UPDATE"
                )
            )
        ).scalars().all()
    assert rows
    assert all(r.acting_company_id is None for r in rows), [r.acting_company_id for r in rows]


# --- The bottom rung of the ladder now grants something ----------------------------


async def test_derived_only_grants_the_figures_and_nothing_else(ctx):
    """``derived_only`` projected "Delegated CS Facts", a role with no permission rows
    at all, while the figures themselves were gated on the compliance-item
    permission that every secretarial grant already carried. The rung gave nothing
    and a neighbouring one gave the figures by accident; migration 0109 gives them
    their own doctype."""
    client, client_company, admin_headers = ctx
    firm = await _second_company(client, admin_headers, "Facts Only CA", "FOCA")
    entity_id = await _client_entity_id(client, admin_headers)
    firm_user, firm_headers = await _new_login(client, admin_headers, "facts@example.com", firm["id"])

    activated = await _grant(
        client, admin_headers, entity_id=entity_id, firm_id=firm["id"],
        user_ids=[firm_user["id"]], scope="accounting", financial_access="derived_only",
    )
    assert activated["projected_roles"] == ["Delegated CS Facts"]

    delegate = await _switch(client, firm_headers, client_company["id"])

    resp = await client.get(
        f"{API}/secretarial/entities/{entity_id}/facts?fy=2025-26", headers=delegate
    )
    assert resp.status_code == 200, resp.text

    # The rung is read-only, and it is *only* the figures — no secretarial records.
    resp = await client.put(
        f"{API}/secretarial/entities/{entity_id}/facts",
        json={"fy": "2025-26", "turnover": "1000000"},
        headers=delegate,
    )
    assert resp.status_code == 403, resp.text

    resp = await client.get(f"{API}/secretarial/entities", headers=delegate)
    assert resp.status_code == 403, resp.text


# --- "What did they look at" -------------------------------------------------------


async def test_the_client_can_see_what_the_firm_did_in_their_account(ctx):
    """Plan §2.2.1's bargain has two halves. The client is told in plain words that a
    firm can read their books before they accept — that part already existed — and
    the reading itself is recorded, which is this."""
    client, client_company, admin_headers = ctx
    firm = await _second_company(client, admin_headers, "Watched CS", "WTCS")
    entity_id = await _client_entity_id(client, admin_headers)
    firm_user, firm_headers = await _new_login(client, admin_headers, "watched@example.com", firm["id"])

    engagement = await _grant(
        client, admin_headers, entity_id=entity_id, firm_id=firm["id"],
        user_ids=[firm_user["id"]], financial_access="none",
    )
    delegate = await _switch(client, firm_headers, client_company["id"])

    resp = await client.patch(
        f"{API}/secretarial/entities/{entity_id}",
        json={"notes": "Minutes book reviewed"},
        headers=delegate,
    )
    assert resp.status_code == 200, resp.text

    activity = await client.get(
        f"{API}/secretarial/engagements/{engagement['id']}/activity", headers=admin_headers
    )
    assert activity.status_code == 200, activity.text
    rows = activity.json()
    assert rows, "the firm's change should be visible to the client"
    assert any(r["what"] == "Secretarial Entity" and r["action"] == "UPDATE" for r in rows), rows
    assert all(r["user_id"] == firm_user["id"] for r in rows), rows


async def test_the_activity_log_holds_nothing_the_client_did_themselves(ctx):
    """The log answers "what did my CS do", so it must not fill up with the client's
    own work — which is exactly what would happen if it keyed on the tenant rather
    than on acting_company_id."""
    client, client_company, admin_headers = ctx
    firm = await _second_company(client, admin_headers, "Quiet CS", "QTCS")
    entity_id = await _client_entity_id(client, admin_headers)
    firm_user, _firm_headers = await _new_login(client, admin_headers, "quiet@example.com", firm["id"])
    engagement = await _grant(
        client, admin_headers, entity_id=entity_id, firm_id=firm["id"],
        user_ids=[firm_user["id"]], financial_access="none",
    )

    resp = await client.patch(
        f"{API}/secretarial/entities/{entity_id}",
        json={"notes": "Changed by the company's own staff"},
        headers=admin_headers,
    )
    assert resp.status_code == 200, resp.text

    activity = await client.get(
        f"{API}/secretarial/engagements/{engagement['id']}/activity", headers=admin_headers
    )
    assert activity.status_code == 200, activity.text
    assert activity.json() == []


async def test_a_coarse_read_entry_is_deduplicated(ctx):
    """A report screen that polls, or a user paging a ledger, must not bury the log
    in near-identical rows — that makes "did they look at my books" harder to
    answer, not easier."""
    from app.core.database import async_session_factory, set_company_context
    from app.services.secretarial import access_log

    client, client_company, admin_headers = ctx
    firm = await _second_company(client, admin_headers, "Chatty CS", "CHCS")
    entity_id = await _client_entity_id(client, admin_headers)
    firm_user, _ = await _new_login(client, admin_headers, "chatty@example.com", firm["id"])
    engagement = await _grant(
        client, admin_headers, entity_id=entity_id, firm_id=firm["id"],
        user_ids=[firm_user["id"]], financial_access="ledger_read", scope="both",
    )

    import uuid as _uuid

    async with async_session_factory() as db:
        await set_company_context(db, client_company["id"])
        kwargs = {
            "label": "General ledger",
            "user_id": _uuid.UUID(firm_user["id"]),
            "company_id": _uuid.UUID(client_company["id"]),
            "acting_company_id": _uuid.UUID(firm["id"]),
        }
        assert await access_log.record(db, **kwargs) is True
        assert await access_log.record(db, **kwargs) is False
        assert await access_log.record(db, **kwargs) is False
        await db.commit()

    activity = await client.get(
        f"{API}/secretarial/engagements/{engagement['id']}/activity", headers=admin_headers
    )
    assert activity.status_code == 200, activity.text
    ledger_rows = [r for r in activity.json() if r["what"] == "General ledger"]
    assert len(ledger_rows) == 1, ledger_rows


def test_only_financial_paths_count_as_a_read():
    """classify() decides what the middleware records at all, so its boundaries are
    worth pinning: the books yes, the secretarial module no — a delegated CS doing
    the statutory work they were engaged for is not something to log as snooping."""
    from app.services.secretarial import access_log

    assert access_log.classify("/api/v1/reports/general-ledger") == "General ledger"
    assert access_log.classify("/api/v1/reports/trial-balance") == "Trial balance"
    assert access_log.classify("/api/v1/journal-entries") == "Journal entries"
    assert access_log.classify("/api/v1/bank-transactions") == "Bank transactions"
    assert access_log.classify("/api/v1/secretarial/entities") is None
    assert access_log.classify("/api/v1/secretarial/meetings") is None
    assert access_log.classify("/health") is None


async def test_a_delegated_read_of_the_books_is_recorded_through_the_real_request(ctx):
    """Drives an actual HTTP GET rather than calling access_log.record(), because the
    middleware is the part that was broken and a service-level test cannot see it.

    Starlette runs `call_next` in a separate task, so a contextvar set inside the
    handler reads as None in the middleware afterwards. The first version of this
    feature read the contextvar and therefore recorded nothing at all, silently —
    which is exactly the failure an end-to-end test catches and a unit test does not.
    """
    from sqlalchemy import select

    from app.core.database import async_session_factory, set_company_context
    from app.models.core import AuditLog

    client, client_company, admin_headers = ctx
    firm = await _second_company(client, admin_headers, "Reading CS", "RDCS")
    entity_id = await _client_entity_id(client, admin_headers)
    firm_user, firm_headers = await _new_login(client, admin_headers, "reader@example.com", firm["id"])

    await _grant(
        client,
        admin_headers,
        entity_id=entity_id,
        firm_id=firm["id"],
        user_ids=[firm_user["id"]],
        scope="both",
        financial_access="ledger_read",
    )
    delegate = await _switch(client, firm_headers, client_company["id"])

    resp = await client.get(f"{API}/journal-entries", headers=delegate)
    assert resp.status_code == 200, resp.text

    async with async_session_factory() as db:
        await set_company_context(db, client_company["id"])
        rows = (
            await db.execute(
                select(AuditLog).where(
                    AuditLog.action == "READ",
                    AuditLog.acting_company_id == uuid.UUID(firm["id"]),
                )
            )
        ).scalars().all()
    assert rows, "reading the client's ledger should have been recorded"
    assert rows[0].doctype == "Journal entries"  # plain words, not a path
    assert str(rows[0].company_id) == client_company["id"]


async def test_the_clients_own_staff_reading_their_books_is_not_recorded(ctx):
    """The log answers "what did my CS look at". If it filled up with the client's
    own work it would answer nothing."""
    from sqlalchemy import select

    from app.core.database import async_session_factory, set_company_context
    from app.models.core import AuditLog

    client, client_company, admin_headers = ctx
    resp = await client.get(f"{API}/journal-entries", headers=admin_headers)
    assert resp.status_code == 200, resp.text

    async with async_session_factory() as db:
        await set_company_context(db, client_company["id"])
        rows = (
            await db.execute(select(AuditLog).where(AuditLog.action == "READ"))
        ).scalars().all()
    assert rows == [], [(r.doctype, r.acting_company_id) for r in rows]


# --- Record-level scoping: a row fetched by its OWN id ------------------------------
#
# get_entity covers a request that names an entity, and scope_entities covers a list.
# Neither covers `GET /meetings/{id}`, which fetches the row directly and used to check
# only the tenant, so a delegate confined to one subsidiary could read a sibling's
# minutes if they had the id. UUIDs are hard to guess, but that is not an access
# control, and ids leak through logs, emails and shared links.


async def _confined_delegate(ctx, name: str, abbr: str, email: str):
    """A firm user confined to ONE of the client's two entities.

    Returns (client, client_company, admin_headers, delegate_headers, granted, sibling).
    """
    client, client_company, admin_headers = ctx
    firm = await _second_company(client, admin_headers, name, abbr)
    granted = await _client_entity_id(client, admin_headers)
    sibling = await _extra_entity(client, admin_headers, f"{name} Sibling", "U11111MH2020PTC000099")
    firm_user, firm_headers = await _new_login(client, admin_headers, email, firm["id"])
    await _grant(
        client, admin_headers, entity_id=granted, firm_id=firm["id"],
        user_ids=[firm_user["id"]], financial_access="none",
    )
    delegate = await _switch(client, firm_headers, client_company["id"])
    return client, client_company, admin_headers, delegate, granted, sibling


async def test_a_meeting_of_another_entity_is_not_found_by_its_id(ctx):
    from datetime import date

    from app.core.database import async_session_factory, set_company_context
    from app.models.secretarial import SecretarialMeeting

    client, company, admin, delegate, granted, sibling = await _confined_delegate(
        ctx, "Meeting Scope CS", "MSCS", "meetingscope@example.com"
    )

    async def meeting(entity_id: str, title: str) -> str:
        async with async_session_factory() as db:
            await set_company_context(db, company["id"])
            row = SecretarialMeeting(
                company_id=uuid.UUID(company["id"]),
                entity_id=uuid.UUID(entity_id),
                meeting_type="board",
                title=title,
                fy="2025-26",
                scheduled_at=date(2026, 6, 1),
                status="draft",
            )
            db.add(row)
            await db.commit()
            return str(row.id)

    mine = await meeting(granted, "Granted entity board meeting")
    theirs = await meeting(sibling, "Sibling board meeting")

    assert (await client.get(f"{API}/secretarial/meetings/{mine}", headers=delegate)).status_code == 200
    resp = await client.get(f"{API}/secretarial/meetings/{theirs}", headers=delegate)
    # Not found rather than forbidden: that the sibling has a board at all is not this
    # firm's business either.
    assert resp.status_code == 404, resp.text

    # The client's own people see both, the asymmetry that makes this safe to switch on.
    assert (await client.get(f"{API}/secretarial/meetings/{theirs}", headers=admin)).status_code == 200


async def test_a_document_of_another_entity_is_not_found_by_its_id(ctx):
    from app.core.database import async_session_factory, set_company_context
    from app.models.secretarial import SecretarialDocument

    client, company, admin, delegate, granted, sibling = await _confined_delegate(
        ctx, "Doc Scope CS", "DSCS", "docscope@example.com"
    )

    async def document(entity_id: str, title: str) -> str:
        async with async_session_factory() as db:
            await set_company_context(db, company["id"])
            row = SecretarialDocument(
                company_id=uuid.UUID(company["id"]),
                entity_id=uuid.UUID(entity_id),
                title=title,
                document_type="minutes",
                fragment="minutes_narration",
                status="issued",
                version=1,
                is_current=True,
                resolved_blocks=[{"type": "paragraph", "text": "Body."}],
            )
            db.add(row)
            await db.commit()
            return str(row.id)

    mine = await document(granted, "Granted minutes")
    theirs = await document(sibling, "Sibling minutes")

    assert (await client.get(f"{API}/secretarial/documents/{mine}", headers=delegate)).status_code == 200
    assert (await client.get(f"{API}/secretarial/documents/{theirs}", headers=delegate)).status_code == 404
    assert (await client.get(f"{API}/secretarial/documents/{theirs}", headers=admin)).status_code == 200


async def test_a_task_of_another_entity_is_hidden_but_practice_level_work_is_not(ctx):
    """A task with no entity names no client's records, so there is nothing for a
    grant to withhold. Hiding it would just make the board useless to a delegate."""
    client, _company, admin, delegate, granted, sibling = await _confined_delegate(
        ctx, "Task Scope CS", "TSCS", "taskscope@example.com"
    )

    async def task(title: str, entity_id: str | None) -> str:
        resp = await client.post(
            f"{API}/secretarial/tasks",
            json={"title": title, "entity_id": entity_id},
            headers=admin,
        )
        assert resp.status_code == 201, resp.text
        return resp.json()["id"]

    mine = await task("Granted entity task", granted)
    theirs = await task("Sibling task", sibling)
    general = await task("Collect all DSCs", None)

    assert (await client.get(f"{API}/secretarial/tasks/{mine}", headers=delegate)).status_code == 200
    assert (await client.get(f"{API}/secretarial/tasks/{theirs}", headers=delegate)).status_code == 404
    assert (await client.get(f"{API}/secretarial/tasks/{general}", headers=delegate)).status_code == 200

    listed = await client.get(f"{API}/secretarial/tasks", headers=delegate)
    assert listed.status_code == 200, listed.text
    titles = {t["title"] for t in listed.json()["items"]}
    assert titles == {"Granted entity task", "Collect all DSCs"}, titles


async def test_a_person_only_appointed_elsewhere_is_hidden_but_a_new_one_is_reachable(ctx):
    """Persons are tenant-scoped, so scoping is indirect. The subtle half is the last
    assertion: a brand-new person with no appointments must stay reachable, or a
    delegated CS could create a director and then never be able to appoint them."""
    from datetime import date

    from app.core.database import async_session_factory, set_company_context
    from app.models.secretarial import SecretarialAppointment, SecretarialPerson

    client, company, _admin, delegate, granted, sibling = await _confined_delegate(
        ctx, "Person Scope CS", "PSCS", "personscope@example.com"
    )

    async with async_session_factory() as db:
        await set_company_context(db, company["id"])
        cid = uuid.UUID(company["id"])
        elsewhere = SecretarialPerson(company_id=cid, full_name="Only At The Sibling", din="11111111")
        shared = SecretarialPerson(company_id=cid, full_name="At Both", din="22222222")
        fresh = SecretarialPerson(company_id=cid, full_name="Brand New", din="33333333")
        db.add_all([elsewhere, shared, fresh])
        await db.flush()
        for person, entity in ((elsewhere, sibling), (shared, sibling), (shared, granted)):
            db.add(
                SecretarialAppointment(
                    company_id=cid,
                    entity_id=uuid.UUID(entity),
                    person_id=person.id,
                    role_type="director",
                    appointed_on=date(2020, 1, 1),
                )
            )
        await db.commit()
        ids = {"elsewhere": str(elsewhere.id), "shared": str(shared.id), "fresh": str(fresh.id)}

    hidden = await client.get(f"{API}/secretarial/persons/{ids['elsewhere']}", headers=delegate)
    assert hidden.status_code == 404, hidden.text
    assert (await client.get(f"{API}/secretarial/persons/{ids['shared']}", headers=delegate)).status_code == 200
    assert (await client.get(f"{API}/secretarial/persons/{ids['fresh']}", headers=delegate)).status_code == 200


async def test_the_nightly_job_fills_a_delegated_clients_counts_into_the_firms_roster(ctx):
    """The one place in the module that touches two tenants: it reads the client's numbers
    under the *client's* context and writes them into the *firm's* roster row. A delegated
    client lives in another account entirely, so until the job has run the roster honestly
    shows zero rather than a made-up number."""
    from datetime import date, timedelta

    from app.core.database import async_session_factory, set_company_context
    from app.jobs.secretarial_reminders import refresh_practice_rosters
    from app.models.secretarial import SecretarialComplianceItem

    client, client_company, admin_headers = ctx
    firm = await _second_company(client, admin_headers, "Roster Firm Co", "RSTR")
    entity_id = await _client_entity_id(client, admin_headers)
    firm_user, firm_headers = await _new_login(client, admin_headers, "roster-cs@example.com", firm["id"])
    await _grant(client, admin_headers, entity_id=entity_id, firm_id=firm["id"], user_ids=[firm_user["id"]])

    today = date.today()
    async with async_session_factory() as db:
        await set_company_context(db, client_company["id"])
        for i, offset in enumerate((-10, 20)):
            db.add(
                SecretarialComplianceItem(
                    company_id=uuid.UUID(client_company["id"]),
                    entity_id=uuid.UUID(entity_id),
                    rule_code=f"R{i}",
                    title=f"Obligation {i}",
                    fy="2025-26",
                    due_on=today + timedelta(days=offset),
                    status="overdue" if offset < 0 else "upcoming",
                )
            )
        await db.commit()

    async def row() -> dict:
        resp = await client.get(f"{API}/secretarial/practice/clients", headers=firm_headers)
        assert resp.status_code == 200, resp.text
        return next(r for r in resp.json()["items"] if r["entity_id"] == entity_id)

    before = await row()
    assert before["relationship_type"] == "delegated"
    assert (before["open_item_count"], before["overdue_count"]) == (0, 0)

    assert await refresh_practice_rosters() == 1

    after = await row()
    assert (after["open_item_count"], after["overdue_count"]) == (2, 1)
    assert after["next_due_on"] == (today - timedelta(days=10)).isoformat()

