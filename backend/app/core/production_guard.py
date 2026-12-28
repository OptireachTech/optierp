"""Refuse to run a production deployment on credentials the repository publishes.

docs/SECURITY_AUDIT_2026-11-13.md M1. The dev stack ships working defaults on purpose — a
clone comes up with no configuration — and every one of them is printed in this repo:
``SECRET_KEY=local-dev-secret-key-change-in-production-0001`` (long enough to pass
``min_length=32``), DB roles with password ``milin``, MinIO's ``minioadmin``, the seed
scripts' ``ChangeMe!123`` / ``Demo@12345`` / ``Demo!Pass123``. A deployment that kept any of
them is open to anyone who has read the code: the secret key alone lets them mint a
platform-admin token.

So when ``ENVIRONMENT`` is ``production`` or ``staging``:

* ``enforce()`` (called by ``create_app``) refuses to start and lists **every** problem at
  once, so a deploy is fixed in one pass, not one restart per setting;
* ``refuse_demo_seed()`` stops the demo/showcase seeders, which create users with
  published passwords (and, per the CA/CS pilot decision D4, pilot data becomes
  production data, so there is no "it's only a demo" case);
* ``check_admin_password()`` stops the bootstrap seeder from creating the first admin
  with a default or short password.

Development and test are never blocked. Messages name the setting, never its value.
"""

from __future__ import annotations

import os
import sys
from urllib.parse import urlsplit

from sqlalchemy.engine import make_url

from app.core.config import Settings

ENFORCED_ENVIRONMENTS = frozenset({"production", "staging"})

# Every credential this repository prints, in any file. Compared case-insensitively.
KNOWN_DEFAULT_SECRETS = frozenset(
    s.lower()
    for s in (
        "local-dev-secret-key-change-in-production-0001",
        "milin",
        "erp_app_dev_pw",
        "erp_owner_dev_pw",
        "postgres",
        "minioadmin",
        "ChangeMe!123",
        "Demo@12345",
        "Demo!Pass123",
        "Passw0rd!xyz",
        "password",
        "admin",
        "changeme",
    )
)
# Placeholder wording people leave in a key when they meant to replace it.
_PLACEHOLDER_HINTS = ("change", "local-dev", "example", "placeholder", "secret-key")
_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1", "0.0.0.0"})  # noqa: S104 — a deny-list
_MIN_ADMIN_PASSWORD = 12
# Development mail sinks: in production, consent letters and reset links would never arrive.
_MAIL_CATCHERS = frozenset({"mailhog", "mailpit", "maildev", "smtp4dev"})
_PLACEHOLDER_DOMAINS = frozenset({"example.com", "example.org", "example.net"})


class InsecureConfigurationError(RuntimeError):
    """Raised at startup when a production deployment uses a known or unsafe setting."""


def is_enforced(environment: str | None) -> bool:
    return (environment or "").strip().lower() in ENFORCED_ENVIRONMENTS


def _is_known(value: str | None) -> bool:
    return value is not None and value.strip().lower() in KNOWN_DEFAULT_SECRETS


def _weak_secret_key(key: str) -> bool:
    lowered = key.lower()
    return (
        _is_known(key)
        or any(hint in lowered for hint in _PLACEHOLDER_HINTS)
        or len(set(key)) < 10  # "aaaa…", "abababab…": long but guessable
    )


def _dsn_problem(name: str, dsn: str | None) -> str | None:
    if not dsn:
        return None
    try:
        url = make_url(dsn)
    except Exception:  # noqa: BLE001 — an unparseable DSN fails on connect anyway
        return None
    if not url.password:
        return f"{name} has no password"
    if _is_known(url.password) or (url.username and url.password == url.username):
        return f"{name} uses a published default password"
    return None


def _redis_problem(redis_url: str) -> str | None:
    if redis_url.startswith("unix://"):
        return None
    if not urlsplit(redis_url).password:
        return "REDIS_URL has no password (Redis would accept any client that can reach it)"
    if _is_known(urlsplit(redis_url).password):
        return "REDIS_URL uses a published default password"
    return None


def _local(url: str) -> bool:
    return (urlsplit(url).hostname or "").lower() in _LOCAL_HOSTS


def production_problems(settings: Settings) -> list[str]:
    """Every reason this configuration is unsafe to run in production (empty if none)."""
    problems: list[str] = []

    if _weak_secret_key(settings.secret_key):
        problems.append(
            "SECRET_KEY is a published default or a placeholder; anyone holding it can sign "
            "tokens. Generate one: python -c \"import secrets; print(secrets.token_urlsafe(48))\""
        )
    for name, dsn in (
        ("DATABASE_URL", settings.database_url),
        ("MIGRATIONS_DATABASE_URL", settings.migrations_database_url),
    ):
        if problem := _dsn_problem(name, dsn):
            problems.append(problem)
    if problem := _redis_problem(settings.redis_url):
        problems.append(problem)
    for name, value in (
        ("OBJECT_STORAGE_ACCESS_KEY", settings.object_storage_access_key),
        ("OBJECT_STORAGE_SECRET_KEY", settings.object_storage_secret_key),
        ("SMTP_PASSWORD", settings.smtp_password or None),
    ):
        if _is_known(value):
            problems.append(f"{name} is a published default")

    if not settings.refresh_cookie_secure:
        problems.append("REFRESH_COOKIE_SECURE is false; the refresh token would travel over plain HTTP")
    if settings.debug:
        problems.append("DEBUG is on")
    if "*" in [h.strip() for h in settings.trusted_proxy_ips.split(",")]:
        problems.append("TRUSTED_PROXY_IPS is '*'; any client could choose its own IP (audit H2)")
    if _local(settings.public_base_url):
        problems.append("PUBLIC_BASE_URL points at localhost; links emailed to directors would not open")
    elif urlsplit(settings.public_base_url).scheme != "https":
        problems.append("PUBLIC_BASE_URL is not https; consent and password links must open over TLS")
    if any(_local(origin) for origin in settings.cors_origins):
        problems.append("ALLOWED_ORIGINS includes a localhost origin")
    if (settings.otp_delivery or "").strip().lower() == "simulated":
        problems.append(
            "OTP_DELIVERY is simulated: sign-in codes are handed back to whoever asks, so anyone who knows "
            "a person's mobile number could sign in as them. Set it to whatsapp or off"
        )
    problems.extend(email_problems(settings))
    return problems


def email_problems(settings: Settings) -> list[str]:
    """Consent letters, password resets and invitations are the product's front door
    (docs/CA_CS_ADVISOR_CONSENT_PLAN.md D9). Mail that never arrives, or arrives from a domain
    that fails SPF / DKIM / DMARC, breaks them. DNS cannot be checked from here; the sender
    and host can."""
    problems: list[str] = []
    host = (settings.smtp_host or "").strip().lower()
    if not host or host in _LOCAL_HOSTS or host in _MAIL_CATCHERS:
        problems.append("SMTP_HOST is a local mail catcher; consent letters and password links would never arrive")
    sender = (settings.smtp_from or "").strip().lower()
    domain = sender.rsplit("@", 1)[-1] if "@" in sender else ""
    if not domain or domain in _PLACEHOLDER_DOMAINS:
        problems.append("SMTP_FROM is a placeholder; send from your own domain, with SPF, DKIM and DMARC set up")
    return problems


def enforce(settings: Settings) -> None:
    """Raise if this is a production/staging deployment with any problem. No-op otherwise."""
    if not is_enforced(settings.environment):
        return
    problems = production_problems(settings)
    if problems:
        lines = "\n".join(f"  - {p}" for p in problems)
        raise InsecureConfigurationError(
            f"Refusing to start: ENVIRONMENT={settings.environment} but the configuration is "
            f"unsafe ({len(problems)} problem{'s' if len(problems) != 1 else ''}):\n{lines}"
        )


# --- seed scripts -------------------------------------------------------------------


def _current_environment() -> str:
    """The environment a script runs in: the process env first, then ``.env`` via settings
    (a script may be started with neither ``SECRET_KEY`` nor ``DATABASE_URL`` set yet)."""
    if os.environ.get("ENVIRONMENT"):
        return os.environ["ENVIRONMENT"]
    try:
        from app.core.config import get_settings  # noqa: PLC0415

        return get_settings().environment
    except Exception:  # noqa: BLE001
        return "development"


def refuse_demo_seed(script: str) -> None:
    """First line of every demo/showcase seeder's ``main``: they create users with
    passwords printed in this repository."""
    if is_enforced(_current_environment()):
        sys.exit(
            f"{script}: refusing to seed demo data with ENVIRONMENT={_current_environment()}. "
            "Demo seeders create logins whose passwords are published in the repository. "
            "Use `python -m scripts.seed` with a strong --admin-password instead."
        )


def check_admin_password(password: str | None) -> None:
    """The bootstrap seeder's first admin is a platform admin: never a default password."""
    if not is_enforced(_current_environment()):
        return
    if not password or _is_known(password) or len(password) < _MIN_ADMIN_PASSWORD:
        sys.exit(
            "seed: refusing to create the platform admin with a default or short password "
            f"(production needs at least {_MIN_ADMIN_PASSWORD} characters, not one published "
            "in the repository). Pass --admin-password or set ADMIN_PASSWORD."
        )
