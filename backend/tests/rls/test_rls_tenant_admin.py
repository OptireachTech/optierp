"""A company's own administrator must stay inside that company.

Reproduces docs/SECURITY_AUDIT_2026-11-13.md C1-C3. Every company creator holds a
``System Manager`` role *scoped to that company*, and that role passes every
``require_permission`` check. Before the fix, it could:

* C1 — create a user with ``default_company_id: null``, whose roles were then stored with
  ``company_id NULL`` (a platform-wide superuser), and log that user — or itself —
  into any other company via ``/auth/login {company_id}``;
* C2 — upsert a ``role_permissions`` row with no company, which every tenant falls back to;
* C3 — list every user on the platform, and reset another company's user's password.

Runs under real RLS (see conftest). ``users``, ``user_roles`` and ``role_permissions``
carry no RLS policy, so the application code is the only line of defence here.
"""

import uuid

import pytest
from sqlalchemy import select

from tests.rls.conftest import PW

pytestmark = pytest.mark.asyncio


async def _login(client, email, company_id=None):
    body = {"email": email, "password": PW}
    if company_id:
        body["company_id"] = company_id
    return await client.post("/api/v1/auth/login", json=body)


def _auth(resp):
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


async def _create_user(client, headers, email, company_id, roles=("System Manager",)):
    resp = await client.post(
        "/api/v1/users",
        json={"email": email, "first_name": email.split("@")[0], "password": PW,
              "default_company_id": company_id, "roles": list(roles)},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


@pytest.fixture()
async def two_tenants(ctx):
    """Company A (from ctx) with a company-scoped System Manager; company B with its own
    user. Everything is set up by the platform admin, which is legitimate."""
    client, company_a, admin = ctx
    resp = await client.post(
        "/api/v1/companies",
        json={"company_name": "Beta Ltd", "abbr": "BETA", "default_currency": "INR", "country_code": "IN"},
        headers=admin,
    )
    assert resp.status_code == 201, resp.text
    company_b = resp.json()

    scoped = await _create_user(client, admin, "scoped@a.io", company_a["id"])
    victim = await _create_user(client, admin, "victim@b.io", company_b["id"])
    attacker = _auth(await _login(client, "scoped@a.io"))
    return client, company_a, company_b, admin, attacker, scoped, victim


async def _role_rows(user_id: str):
    from app.core.database import async_session_factory
    from app.models.core import UserRole

    async with async_session_factory() as db:
        rows = await db.execute(
            select(UserRole.role, UserRole.company_id).where(UserRole.user_id == uuid.UUID(user_id))
        )
        return [(r, str(c) if c else None) for r, c in rows.all()]


# --- C1: login ------------------------------------------------------------------------


async def test_login_refuses_a_company_the_user_has_no_role_in(two_tenants):
    client, _a, company_b, *_ = two_tenants
    resp = await _login(client, "scoped@a.io", company_b["id"])
    assert resp.status_code == 403, resp.text


async def test_login_into_own_company_still_works(two_tenants):
    client, company_a, *_ = two_tenants
    resp = await _login(client, "scoped@a.io", company_a["id"])
    assert resp.status_code == 200, resp.text
    assert resp.json()["company_id"] == company_a["id"]


# --- C1: minting a platform-wide role -------------------------------------------------


async def test_scoped_admin_cannot_mint_a_global_role(two_tenants):
    client, company_a, company_b, _admin, attacker, *_ = two_tenants
    resp = await client.post(
        "/api/v1/users",
        json={"email": "evil@a.io", "first_name": "Evil", "password": PW,
              "default_company_id": None, "roles": ["System Manager"]},
        headers=attacker,
    )
    if resp.status_code == 201:
        # Accepted only if the role landed in the attacker's own company, never NULL.
        assert await _role_rows(resp.json()["id"]) == [("System Manager", company_a["id"])]
    else:
        assert resp.status_code == 403, resp.text

    # Either way, the new account must not get into company B.
    assert (await _login(client, "evil@a.io", company_b["id"])).status_code in (401, 403)


async def test_scoped_admin_cannot_create_a_user_in_another_company(two_tenants):
    client, _a, company_b, _admin, attacker, *_ = two_tenants
    resp = await client.post(
        "/api/v1/users",
        json={"email": "plant@b.io", "first_name": "Plant", "password": PW,
              "default_company_id": company_b["id"], "roles": ["System Manager"]},
        headers=attacker,
    )
    assert resp.status_code == 403, resp.text


async def test_scoped_admin_cannot_move_a_member_to_another_company(two_tenants):
    client, company_a, company_b, admin, attacker, *_ = two_tenants
    member = await _create_user(client, admin, "member@a.io", company_a["id"])
    resp = await client.patch(
        f"/api/v1/users/{member['id']}",
        json={"default_company_id": company_b["id"], "roles": ["System Manager"]},
        headers=attacker,
    )
    assert resp.status_code == 403, resp.text
    assert all(c == company_a["id"] for _r, c in await _role_rows(member["id"]))


# --- C3: user administration across tenants ------------------------------------------


async def test_scoped_admin_lists_only_its_own_company(two_tenants):
    client, *_rest, attacker, _scoped, _victim = two_tenants
    resp = await client.get("/api/v1/users", params={"page_size": 200}, headers=attacker)
    assert resp.status_code == 200, resp.text
    emails = {u["email"] for u in resp.json()["items"]}
    assert "scoped@a.io" in emails
    assert "victim@b.io" not in emails
    assert resp.json()["total"] == len(emails)


async def test_scoped_admin_cannot_read_or_change_another_companys_user(two_tenants):
    client, *_rest, attacker, _scoped, victim = two_tenants
    assert (await client.get(f"/api/v1/users/{victim['id']}", headers=attacker)).status_code == 404
    resp = await client.patch(
        f"/api/v1/users/{victim['id']}", json={"password": "Pwned!23456"}, headers=attacker
    )
    assert resp.status_code == 404, resp.text
    # The victim's own password still works, the attacker's does not.
    assert (await _login(client, "victim@b.io")).status_code == 200
    resp = await client.post(
        "/api/v1/auth/login", json={"email": "victim@b.io", "password": "Pwned!23456"}
    )
    assert resp.status_code == 401


async def test_scoped_admin_cannot_touch_the_platform_admin(two_tenants):
    """The platform admin created company A in the fixture, so it holds a role there
    (services/company.py gives a company's creator one) and A can see it — but it also
    holds platform-wide and B roles, so its credentials are not A's to change."""
    client, _a, _b, admin, attacker, *_ = two_tenants
    me = (await client.get("/api/v1/auth/me", headers=admin)).json()
    for change in ({"password": "Pwned!23456"}, {"is_active": False}, {"default_company_id": None}):
        resp = await client.patch(f"/api/v1/users/{me['id']}", json=change, headers=attacker)
        assert resp.status_code == 403, (change, resp.text)
    assert (await _login(client, "admin@test.io")).status_code == 200


async def test_scoped_admin_cannot_reset_credentials_of_a_user_shared_with_another_company(two_tenants):
    """A CA-firm member delegated into A also belongs to the firm. A's admin may manage
    their roles in A, but resetting their password would hand A the firm's account."""
    from app.core.database import async_session_factory
    from app.models.core import UserRole

    client, company_a, _b, _admin, attacker, _scoped, victim = two_tenants
    async with async_session_factory() as db:
        db.add(UserRole(user_id=uuid.UUID(victim["id"]), role="System Manager",
                        company_id=uuid.UUID(company_a["id"])))
        await db.commit()

    # Now a member of A, so visible ...
    assert (await client.get(f"/api/v1/users/{victim['id']}", headers=attacker)).status_code == 200
    # ... but credentials are not A's to change.
    for change in ({"password": "Pwned!23456"}, {"is_active": False}):
        resp = await client.patch(f"/api/v1/users/{victim['id']}", json=change, headers=attacker)
        assert resp.status_code == 403, (change, resp.text)
    assert (await _login(client, "victim@b.io")).status_code == 200

    # Their roles *in A* are A's business, and must not disturb their roles in B.
    resp = await client.patch(f"/api/v1/users/{victim['id']}", json={"roles": []}, headers=attacker)
    assert resp.status_code == 200, resp.text
    remaining = await _role_rows(victim["id"])
    assert all(c != company_a["id"] for _r, c in remaining)
    assert any(c is not None and c != company_a["id"] for _r, c in remaining)


async def test_scoped_admin_can_still_manage_its_own_members(two_tenants):
    client, company_a, _b, _admin, attacker, *_ = two_tenants
    member = await _create_user(client, attacker, "new@a.io", None)  # defaults to A
    assert await _role_rows(member["id"]) == [("System Manager", company_a["id"])]
    resp = await client.patch(
        f"/api/v1/users/{member['id']}", json={"password": "N3w!password", "first_name": "Renamed"},
        headers=attacker,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["first_name"] == "Renamed"


# --- C2: the permission matrix --------------------------------------------------------


async def test_scoped_admin_permission_rows_stay_in_its_company(two_tenants):
    client, company_a, company_b, admin, attacker, *_ = two_tenants
    # B's own row, written by the platform admin.
    resp = await client.put(
        "/api/v1/roles/permissions",
        json={"role": "System Manager", "doctype": "Probe B", "can_read": True, "company_id": company_b["id"]},
        headers=admin,
    )
    assert resp.status_code == 200, resp.text

    resp = await client.put(
        "/api/v1/roles/permissions",
        json={"role": "System Manager", "doctype": "Probe", "can_read": True},
        headers=attacker,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["company_id"] == company_a["id"]  # not NULL, i.e. not every tenant

    resp = await client.put(
        "/api/v1/roles/permissions",
        json={"role": "System Manager", "doctype": "Probe", "can_read": True, "company_id": company_b["id"]},
        headers=attacker,
    )
    assert resp.status_code == 403, resp.text

    rows = (await client.get("/api/v1/roles/permissions", headers=attacker)).json()
    assert all(r["company_id"] in (None, company_a["id"]) for r in rows)
    assert "Probe B" not in {r["doctype"] for r in rows}


# --- the platform admin keeps platform powers -----------------------------------------


async def test_global_admin_keeps_platform_powers(two_tenants):
    client, _a, company_b, admin, *_rest, victim = two_tenants
    resp = await client.put(
        "/api/v1/roles/permissions",
        json={"role": "System Manager", "doctype": "Global Probe", "can_read": True},
        headers=admin,
    )
    assert resp.status_code == 200 and resp.json()["company_id"] is None, resp.text
    emails = {u["email"] for u in (await client.get("/api/v1/users", params={"page_size": 200}, headers=admin)).json()["items"]}
    assert {"victim@b.io", "scoped@a.io"} <= emails
    assert (await client.get(f"/api/v1/users/{victim['id']}", headers=admin)).status_code == 200
    assert (await _login(client, "admin@test.io", company_b["id"])).status_code == 200
