"""H2 (docs/SECURITY_AUDIT_2026-11-13.md): rate limiting must see the real client, lock an
account under repeated failures, and keep working when Redis does not.

* Behind nginx every request came from nginx's address, so the 10/min login limit was
  site-wide (one script locked everyone out) and the audit trail recorded nginx's IP.
* There was no per-account lockout: a slow attempt spread across many IPs was unlimited.
* With Redis down the limiter allowed everything.

No Redis or database needed: Redis is replaced by a stub, or made to fail.
"""

import pytest
from fastapi import FastAPI, Request
from httpx import ASGITransport, AsyncClient

from app.core import rate_limit
from app.core.config import get_settings
from app.core.exceptions import RateLimitedError

pytestmark = pytest.mark.asyncio

NGINX = "172.28.0.10"


def _echo_app(trusted: str) -> FastAPI:
    app = FastAPI()

    @app.get("/ip")
    async def ip(request: Request) -> dict[str, str | None]:
        return {"ip": request.client.host if request.client else None}

    rate_limit.install_proxy_headers(app, trusted)
    return app


async def _ip_seen(app: FastAPI, peer: str, xff: str | None) -> str:
    headers = {"X-Forwarded-For": xff} if xff else {}
    transport = ASGITransport(app=app, client=(peer, 1234))
    async with AsyncClient(transport=transport, base_url="http://t") as c:
        return (await c.get("/ip", headers=headers)).json()["ip"]


# --- real client IP ---------------------------------------------------------------


async def test_forwarded_for_is_honoured_from_the_trusted_proxy():
    assert await _ip_seen(_echo_app(NGINX), NGINX, "198.51.100.7") == "198.51.100.7"


async def test_forwarded_for_is_ignored_from_anyone_else():
    # Someone reaching the published backend port directly cannot pick their own IP.
    assert await _ip_seen(_echo_app(NGINX), "172.28.0.1", "198.51.100.7") == "172.28.0.1"


async def test_a_spoofed_left_hand_entry_does_not_win():
    # nginx appends the real peer; whatever the client sent sits to its left.
    seen = await _ip_seen(_echo_app(NGINX), NGINX, "6.6.6.6, 198.51.100.7")
    assert seen == "198.51.100.7"


async def test_cidr_ranges_are_accepted():
    assert await _ip_seen(_echo_app("172.28.0.0/24"), NGINX, "198.51.100.8") == "198.51.100.8"


async def test_no_trusted_proxies_means_headers_are_ignored():
    assert await _ip_seen(_echo_app(""), NGINX, "198.51.100.7") == NGINX


def test_create_app_installs_the_middleware_only_when_configured(monkeypatch):
    from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

    from app.main import create_app

    def has_proxy(app: FastAPI) -> bool:
        return any(m.cls is ProxyHeadersMiddleware for m in app.user_middleware)

    monkeypatch.setenv("TRUSTED_PROXY_IPS", NGINX)
    get_settings.cache_clear()
    try:
        app = create_app()
        assert has_proxy(app)
        # Outermost, so the trace/audit middleware and every limiter see the real client.
        assert app.user_middleware[0].cls is ProxyHeadersMiddleware
        monkeypatch.setenv("TRUSTED_PROXY_IPS", "")
        get_settings.cache_clear()
        assert not has_proxy(create_app())
    finally:
        get_settings.cache_clear()


# --- account lockout + Redis fallback ---------------------------------------------


class _FakeRedis:
    def __init__(self) -> None:
        self.store: dict[str, int] = {}

    async def incr(self, key: str) -> int:
        self.store[key] = self.store.get(key, 0) + 1
        return self.store[key]

    async def expire(self, key: str, seconds: int) -> None:
        pass

    async def get(self, key: str) -> str | None:
        return str(self.store[key]) if key in self.store else None

    async def delete(self, key: str) -> None:
        self.store.pop(key, None)


class _DeadRedis:
    async def _boom(self, *a, **k):
        raise ConnectionError("redis down")

    incr = expire = get = delete = _boom


@pytest.fixture()
def enabled(monkeypatch):
    monkeypatch.setenv("AUTH_RATE_LIMIT_ENABLED", "true")
    monkeypatch.setenv("LOGIN_LOCKOUT_ATTEMPTS", "3")
    get_settings.cache_clear()
    rate_limit.reset_memory_fallback()
    yield
    get_settings.cache_clear()
    rate_limit.reset_memory_fallback()


@pytest.fixture(params=["redis", "redis-down"])
def backend(request, monkeypatch, enabled):
    fake = _FakeRedis() if request.param == "redis" else _DeadRedis()
    monkeypatch.setattr(rate_limit, "_redis", lambda: fake)
    return fake


async def test_account_locks_after_repeated_failures(backend):
    for _ in range(3):
        await rate_limit.check_account_lockout("Victim@Example.com")
        await rate_limit.record_login_failure("Victim@Example.com")
    with pytest.raises(RateLimitedError):
        await rate_limit.check_account_lockout("victim@example.com")  # case-insensitive


async def test_lockout_is_per_account(backend):
    for _ in range(3):
        await rate_limit.record_login_failure("a@example.com")
    await rate_limit.check_account_lockout("b@example.com")  # unaffected


async def test_success_clears_the_counter(backend):
    for _ in range(2):
        await rate_limit.record_login_failure("c@example.com")
    await rate_limit.clear_login_failures("c@example.com")
    for _ in range(2):
        await rate_limit.record_login_failure("c@example.com")
    await rate_limit.check_account_lockout("c@example.com")  # 2 < 3, not locked


async def test_the_raw_email_never_lands_in_a_key(enabled, monkeypatch):
    fake = _FakeRedis()
    monkeypatch.setattr(rate_limit, "_redis", lambda: fake)
    await rate_limit.record_login_failure("secret.person@example.com")
    assert fake.store and not any("secret" in k or "example" in k for k in fake.store)


async def test_ip_limit_still_enforced_when_redis_is_down(enabled, monkeypatch):
    monkeypatch.setattr(rate_limit, "_redis", lambda: _DeadRedis())
    limit = get_settings().auth_rate_limit_attempts
    for _ in range(limit):
        await rate_limit._check("login", "203.0.113.9", limit, 60)
    with pytest.raises(RateLimitedError):
        await rate_limit._check("login", "203.0.113.9", limit, 60)


async def test_disabled_flag_still_disables_everything(monkeypatch):
    monkeypatch.setenv("AUTH_RATE_LIMIT_ENABLED", "false")
    get_settings.cache_clear()
    try:
        for _ in range(50):
            await rate_limit.record_login_failure("d@example.com")
        await rate_limit.check_account_lockout("d@example.com")
    finally:
        get_settings.cache_clear()
