"""Redis-backed fixed-window rate limiting.

Scope (Privacy Phase 0): ``/auth/login`` and ``/auth/refresh`` — the two
endpoints an attacker can hit without already holding a valid session, so
they carry the abuse risk everything else behind ``get_current_user`` doesn't.
Keyed by client IP: stops one source from hammering the endpoint (credential
stuffing, refresh-token guessing). It does not stop a slow, distributed
attempt spread across many IPs at one account — that needs account-level
lockout/anomaly detection, a deliberately separate, larger piece of work.

Extended (Privacy Phase 2, docs/DATA_PRIVACY_ARCHITECTURE.md §5's rate-limiting
table): attachment download/export, both authenticated routes, so keyed by
user id rather than IP — the abuse case here is a legitimate-but-compromised
or malicious *account*, not an anonymous source. Export's cap is tighter than
download's: a single download is one record; export is the realistic
bulk-exfiltration path.

Audit H2 (2026-11-20) changed three things:

* **The client is real.** Behind nginx every request used to come from nginx, which made
  each per-IP limit site-wide. ``install_proxy_headers`` believes ``X-Forwarded-For``
  from ``trusted_proxy_ips`` only, as the outermost middleware, so this module, the audit
  trail and the portal logs all see the actual client.
* **Accounts lock.** ``check_account_lockout`` / ``record_login_failure`` /
  ``clear_login_failures`` count failed sign-ins per email across all IPs: the slow,
  distributed attempt the per-IP limit cannot see. Unknown emails behave identically,
  so the lockout does not reveal which accounts exist; the email is hashed before it
  becomes a key.
* **Redis down no longer means no limit.** Counting falls back to an in-process window
  (per worker, so a little looser than Redis, never absent) instead of allowing
  everything. A Redis hiccup still never blocks a request on its own.

Gated by ``auth_rate_limit_enabled`` — one flag for every
rate-limited surface in the app, not just auth (the name is a holdover from
when auth was the only one); tests turn it on for themselves only, same
pattern as test_login_rate_limit.py.
"""

import hashlib
import time
from functools import lru_cache

import redis.asyncio as aioredis
from fastapi import FastAPI, Request

from app.core.config import get_settings
from app.core.exceptions import RateLimitedError
from app.core.logging import get_logger

logger = get_logger(__name__)


@lru_cache
def _redis() -> aioredis.Redis:
    # Short timeouts: a Redis that hangs (rather than refusing) must not stall every
    # sign-in behind it; the in-process fallback takes over instead.
    return aioredis.from_url(
        get_settings().redis_url, decode_responses=True, socket_connect_timeout=0.5, socket_timeout=0.5
    )


# In-process fallback for when Redis is unreachable: key -> (window expiry, count).
_memory: dict[str, tuple[float, int]] = {}


def reset_memory_fallback() -> None:
    """Tests only: forget every in-process count."""
    _memory.clear()


def _memory_incr(key: str, window_seconds: int) -> int:
    now = time.monotonic()
    if len(_memory) > 10_000:  # a flood of distinct keys must not grow without bound
        for k in [k for k, (exp, _) in _memory.items() if exp <= now]:
            del _memory[k]
    expires, count = _memory.get(key, (0.0, 0))
    if expires <= now:
        expires, count = now + window_seconds, 0
    _memory[key] = (expires, count + 1)
    return count + 1


def _memory_get(key: str) -> int:
    expires, count = _memory.get(key, (0.0, 0))
    return count if expires > time.monotonic() else 0


async def _incr(key: str, window_seconds: int, scope: str) -> int:
    try:
        client = _redis()
        count = await client.incr(key)
        if count == 1:
            await client.expire(key, window_seconds)
        return int(count)
    except Exception:  # noqa: BLE001 -- Redis unavailable must not block auth
        logger.warning("rate_limit_backend_unavailable", scope=scope, fallback="memory")
        return _memory_incr(key, window_seconds)


async def _get(key: str, scope: str) -> int:
    try:
        value = await _redis().get(key)
        return int(value) if value is not None else 0
    except Exception:  # noqa: BLE001
        logger.warning("rate_limit_backend_unavailable", scope=scope, fallback="memory")
        return _memory_get(key)


async def _delete(key: str, scope: str) -> None:
    _memory.pop(key, None)
    try:
        await _redis().delete(key)
    except Exception:  # noqa: BLE001
        logger.warning("rate_limit_backend_unavailable", scope=scope, fallback="memory")


async def _check(scope: str, identifier: str, limit: int, window_seconds: int) -> None:
    if not get_settings().auth_rate_limit_enabled:
        return
    count = await _incr(f"rate_limit:{scope}:{identifier}", window_seconds, scope)
    if count > limit:
        raise RateLimitedError(
            f"Too many attempts — try again in under {window_seconds} seconds",
        )


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _login_key(request: Request) -> str:
    """IP, plus the app's own device id when it sends one: phones on one carrier NAT share an
    IP, so they are counted per device. The per-email lockout still applies whatever is sent."""
    device = request.headers.get("x-device-id", "").strip()[:64]
    return f"{_client_ip(request)}|{device}" if device else _client_ip(request)


def install_proxy_headers(app: FastAPI, trusted: str) -> None:
    """Believe ``X-Forwarded-For`` / ``-Proto`` from ``trusted`` (comma-separated IPs or
    CIDRs) only. Call last in ``create_app`` so it wraps everything else. Uvicorn's own
    middleware does the parsing: it takes the right-most address that is not a trusted
    proxy, so an entry the client wrote itself (to the left) cannot win."""
    hosts = [h.strip() for h in trusted.split(",") if h.strip()]
    if not hosts:
        return
    if "*" in hosts:
        logger.warning("trusted_proxy_wildcard", detail="any client can set its own IP")
    from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware  # noqa: PLC0415

    app.add_middleware(ProxyHeadersMiddleware, trusted_hosts=hosts)


# --- Per-account lockout (audit H2) -------------------------------------------------


def _account_key(email: str) -> str:
    digest = hashlib.sha256(email.strip().lower().encode("utf-8")).hexdigest()[:32]
    return f"login_fail:{digest}"


async def check_account_lockout(email: str) -> None:
    """Refuse a sign-in for an email that has failed too often in the window, before
    the password is checked, so a locked account gives a guesser nothing."""
    settings = get_settings()
    if not settings.auth_rate_limit_enabled:
        return
    if await _get(_account_key(email), "login_account") >= settings.login_lockout_attempts:
        minutes = max(1, settings.login_lockout_window_seconds // 60)
        raise RateLimitedError(
            f"Too many failed sign-in attempts for this account — try again in up to {minutes} minutes",
        )


async def record_login_failure(email: str) -> None:
    settings = get_settings()
    if not settings.auth_rate_limit_enabled:
        return
    await _incr(_account_key(email), settings.login_lockout_window_seconds, "login_account")


async def clear_login_failures(email: str) -> None:
    if not get_settings().auth_rate_limit_enabled:
        return
    await _delete(_account_key(email), "login_account")


async def rate_limit_login(request: Request) -> None:
    settings = get_settings()
    await _check(
        "login", _login_key(request), settings.auth_rate_limit_attempts, settings.auth_rate_limit_window_seconds
    )


async def rate_limit_refresh(request: Request) -> None:
    settings = get_settings()
    await _check(
        "refresh", _login_key(request), settings.auth_rate_limit_attempts, settings.auth_rate_limit_window_seconds
    )


async def rate_limit_otp_request(request: Request) -> None:
    """Asking for a sign-in code: the login budget, per IP (and device), counted separately."""
    settings = get_settings()
    await _check(
        "otp_request", _login_key(request), settings.auth_rate_limit_attempts, settings.auth_rate_limit_window_seconds
    )


async def rate_limit_otp_number(number: str) -> None:
    """Per mobile number, whoever asks: one code a minute and a few an hour, so nobody can flood a
    person's phone (or our bill). Counted the same for numbers with and without an account."""
    settings = get_settings()
    if not settings.auth_rate_limit_enabled:
        return
    key = hashlib.sha256(number.encode("utf-8")).hexdigest()[:32]
    if await _incr(f"rate_limit:otp_number:{key}", settings.otp_resend_seconds, "otp_number") > 1:
        raise RateLimitedError(f"A code was just sent to this number. Ask again in {settings.otp_resend_seconds} seconds.")
    if await _incr(f"rate_limit:otp_number_hour:{key}", 3600, "otp_number") > settings.otp_codes_per_number_per_hour:
        raise RateLimitedError("Too many codes for this number. Try again in an hour.")


async def rate_limit_attachment_download(user_id: str) -> None:
    settings = get_settings()
    await _check(
        "attachment_download",
        user_id,
        settings.attachment_download_rate_limit_attempts,
        settings.attachment_download_rate_limit_window_seconds,
    )


async def rate_limit_attachment_export(user_id: str) -> None:
    settings = get_settings()
    await _check(
        "attachment_export",
        user_id,
        settings.attachment_export_rate_limit_attempts,
        settings.attachment_export_rate_limit_window_seconds,
    )


async def rate_limit_invitation_redeem(request: Request) -> None:
    """Engagement invitation codes are 60 bits and single-use, but they are also
    short enough to type, which is the point of them — so the guessing budget has to
    be capped rather than merely improbable. Keyed by IP like the auth limiters
    rather than by user, because an attacker holding one throwaway account would
    otherwise get a fresh budget per account they create."""
    settings = get_settings()
    await _check(
        "invitation_redeem",
        _client_ip(request),
        settings.invitation_redeem_rate_limit_attempts,
        settings.invitation_redeem_rate_limit_window_seconds,
    )


async def rate_limit_email_link(request: Request, token: str) -> None:
    """Emailed consent links (docs/CA_CS_ADVISOR_CONSENT_PLAN.md §10). The preview runs
    before sign-in, so it gets the portal's two budgets: per link (a leaked link cannot be
    hammered) and per IP (one source cannot sweep for valid links)."""
    settings = get_settings()
    fingerprint = hashlib.sha256(token.encode("utf-8")).hexdigest()[:32]
    await _check("email_link_token", fingerprint, settings.portal_rate_limit_attempts,
                 settings.portal_rate_limit_window_seconds)
    await _check("email_link_ip", _client_ip(request), settings.portal_ip_rate_limit_attempts,
                 settings.portal_rate_limit_window_seconds)


async def rate_limit_portal(request: Request, token: str) -> None:
    """The portal is the only unauthenticated surface in the product, and plan §2.9
    lists rate limiting among its non-negotiables. Keyed by **both** token and IP:

    * by token, so a leaked link cannot be hammered to enumerate a company's papers;
    * by IP, so one source cannot sweep for valid tokens across many of them.

    A director opening their notice, reading it and acknowledging trips neither
    limit; a script does.
    """
    settings = get_settings()
    # Hash rather than the raw token, so the secret never lands in a Redis key that
    # might be dumped or logged.
    fingerprint = hashlib.sha256(token.encode("utf-8")).hexdigest()[:32]
    await _check(
        "portal_token",
        fingerprint,
        settings.portal_rate_limit_attempts,
        settings.portal_rate_limit_window_seconds,
    )
    await _check(
        "portal_ip",
        _client_ip(request),
        settings.portal_ip_rate_limit_attempts,
        settings.portal_rate_limit_window_seconds,
    )
