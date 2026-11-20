"""H2 end to end: a slow attempt on one account, spread across many IPs, locks that account.

The per-IP limit cannot see this: every attempt below comes from a different address.
Runs on the RLS harness because it is a migrated database with real auth; the limiter is
switched on for this file only, on a client IP range nothing else in the suite uses.
Without Redis the limiter's in-process fallback is what gets exercised, which is itself
part of the fix (it used to allow everything).
"""

import itertools

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from tests.rls.conftest import PW

pytestmark = pytest.mark.asyncio

_ips = (f"198.18.{i // 250}.{i % 250 + 1}" for i in itertools.count())


@pytest_asyncio.fixture()
async def limiter_on(ctx, monkeypatch):
    from app.core import rate_limit
    from app.core.config import get_settings

    monkeypatch.setenv("AUTH_RATE_LIMIT_ENABLED", "true")
    monkeypatch.setenv("LOGIN_LOCKOUT_ATTEMPTS", "5")
    get_settings.cache_clear()
    rate_limit.reset_memory_fallback()
    yield ctx
    get_settings.cache_clear()
    rate_limit.reset_memory_fallback()


async def _attempt(email: str, password: str) -> int:
    from app.main import app

    transport = ASGITransport(app=app, client=(next(_ips), 1))
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        resp = await c.post("/api/v1/auth/login", json={"email": email, "password": password})
        return resp.status_code


ADMIN = "admin@test.io"  # created by the ctx fixture


async def test_distributed_guessing_locks_the_account(limiter_on):
    email = ADMIN
    statuses = [await _attempt(email, "wrong-password") for _ in range(5)]
    assert statuses == [401] * 5
    # Locked now — even the right password, from yet another address, is refused.
    assert await _attempt(email, PW) == 429


async def test_unknown_email_locks_the_same_way(limiter_on):
    """Same response for an account that does not exist: the lockout reveals nothing."""
    statuses = [await _attempt("nobody@nowhere.io", "x") for _ in range(6)]
    assert statuses == [401] * 5 + [429]


async def test_success_resets_the_count(limiter_on):
    email = ADMIN
    for _ in range(4):
        assert await _attempt(email, "wrong-password") == 401
    assert await _attempt(email, PW) == 200
    for _ in range(4):
        assert await _attempt(email, "wrong-password") == 401
    assert await _attempt(email, PW) == 200
