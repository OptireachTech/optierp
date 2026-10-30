"""Fixtures for tests that must run under REAL row-level security.

Why this directory exists. ``tests/integration`` builds its schema with
``Base.metadata.create_all`` and connects as a table owner, so **no RLS policy exists
in that schema at all** -- every isolation rule, every policy, every FORCE ROW LEVEL
SECURITY is invisible to it. That is fine for testing business logic and useless for
testing anything whose correctness *depends* on a policy: cross-tenant delegation,
the engagement handshake's unscoped lookups, and moving rows between tenants. Those can
pass every integration test and fail in production. (The first cross-tenant ownership
transfer did exactly that: ``new row violates row-level security policy``.)

So these tests run against a database built the way production is: by ``alembic
upgrade head`` as a table-owner role, and used by the application as a **separate,
non-owner, non-superuser** role, exactly like CI's ``erp_owner`` / ``erp_app`` split.

Two connection strings, both required (the suite skips otherwise, so a plain
``pytest`` run is unaffected):

    RLS_OWNER_URL  the migration role; used ONLY to TRUNCATE between tests
    RLS_APP_URL    the application role; must equal DATABASE_URL for the run

    DATABASE_URL=$RLS_APP_URL RLS_APP_URL=... RLS_OWNER_URL=... pytest tests/rls

``ctx`` has the same contract as tests/integration's -- ``(client, company, headers)``
-- so the delegation tests can be re-run here unchanged (see test_rls_delegation.py).
"""

import os

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

PW = "Passw0rd!xyz"
OWNER_URL = os.environ.get("RLS_OWNER_URL")
APP_URL = os.environ.get("RLS_APP_URL")


def _configured() -> bool:
    # DATABASE_URL must be the app role: app.core.database binds its engine to it at
    # import time, so a mismatch would silently run these tests as the wrong role.
    return bool(OWNER_URL and APP_URL and os.environ.get("DATABASE_URL") == APP_URL)


async def _reset() -> None:
    engine = create_async_engine(OWNER_URL)
    try:
        async with engine.begin() as conn:
            tables = (
                await conn.execute(
                    text(
                        "SELECT quote_ident(schemaname) || '.' || quote_ident(tablename) "
                        "FROM pg_tables WHERE schemaname IN ('public', 'statutory') "
                        "AND tablename <> 'alembic_version'"
                    )
                )
            ).scalars().all()
            await conn.execute(text(f"TRUNCATE TABLE {', '.join(tables)} RESTART IDENTITY CASCADE"))
    finally:
        await engine.dispose()


@pytest_asyncio.fixture()
async def ctx():
    """Migrated DB as the app role; returns (client, company, headers)."""
    if not _configured():
        pytest.skip("RLS_OWNER_URL / RLS_APP_URL not set, or DATABASE_URL is not RLS_APP_URL")

    from app.core.database import async_session_factory, engine
    from app.core.security import hash_password
    from app.main import app
    from app.models.core import Currency, Role, User, UserRole

    await _reset()

    async with async_session_factory() as db:
        db.add(Currency(code="INR", currency_name="Indian Rupee", symbol="₹"))
        db.add(Role(name="System Manager", is_system=True))
        admin = User(email="admin@test.io", first_name="Admin", hashed_password=hash_password(PW))
        db.add(admin)
        await db.flush()
        db.add(UserRole(user_id=admin.id, role="System Manager", company_id=None))
        await db.commit()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.post("/api/v1/auth/login", json={"email": "admin@test.io", "password": PW})
        assert resp.status_code == 200, resp.text
        headers = {"Authorization": f"Bearer {resp.json()['access_token']}"}

        resp = await client.post(
            "/api/v1/companies",
            json={"company_name": "Acme India", "abbr": "ACME", "default_currency": "INR", "country_code": "IN"},
            headers=headers,
        )
        assert resp.status_code == 201, resp.text
        company = resp.json()

        resp = await client.post(
            "/api/v1/auth/switch-company", json={"company_id": company["id"]}, headers=headers
        )
        headers = {"Authorization": f"Bearer {resp.json()['access_token']}"}
        yield client, company, headers
    await engine.dispose()
