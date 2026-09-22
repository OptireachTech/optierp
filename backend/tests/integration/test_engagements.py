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
