"""M1 (docs/SECURITY_AUDIT_2026-11-13.md): a production deployment must refuse to start on
credentials anyone who has read the repository knows.

``SECRET_KEY=local-dev-secret-key-change-in-production-0001`` satisfied ``min_length=32`` and
nothing refused it, so a deployment that kept it accepted forged tokens. Same for the DB
roles' ``milin``, MinIO's ``minioadmin``, and the seed scripts' admin/demo passwords.
"""

import pytest

from app.core import production_guard as guard
from app.core.config import Settings

STRONG = "q7Zr2mVx9KpL4sTn8WcY1bHf6JdE3gUa"
GOOD = dict(
    environment="production",
    secret_key=STRONG,
    database_url="postgresql+asyncpg://erp_app:Xk29vLq7mPz@db.internal:5432/erp",
    migrations_database_url="postgresql+asyncpg://erp_owner:Rt84nWc2sJh@db.internal:5432/erp",
    redis_url="redis://:Hy73kQp9zLm@redis.internal:6379/0",
    object_storage_access_key="AKIAREALKEY0001",
    object_storage_secret_key="s3cr3t-Real-Storage-Key-0001",
    refresh_cookie_secure=True,
    debug=False,
    allowed_origins="https://erp.example.in",
    public_base_url="https://erp.example.in",
    trusted_proxy_ips="10.0.0.5",
    smtp_host="smtp.mailprovider.in",
    smtp_from="no-reply@erp.example.in",
)


def _settings(**overrides) -> Settings:
    return Settings(_env_file=None, **{**GOOD, **overrides})


def test_a_properly_configured_production_passes():
    assert guard.production_problems(_settings()) == []


@pytest.mark.parametrize(
    ("override", "fragment"),
    [
        ({"secret_key": "local-dev-secret-key-change-in-production-0001"}, "SECRET_KEY"),
        ({"secret_key": "please-change-me-before-going-live-xx"}, "SECRET_KEY"),
        ({"secret_key": "a" * 40}, "SECRET_KEY"),
        ({"database_url": "postgresql+asyncpg://erp_app:milin@db:5432/erp"}, "DATABASE_URL"),
        ({"database_url": "postgresql+asyncpg://erp_app:erp_app_dev_pw@db:5432/erp"}, "DATABASE_URL"),
        ({"database_url": "postgresql+asyncpg://erp_app@db:5432/erp"}, "DATABASE_URL"),
        ({"migrations_database_url": "postgresql+asyncpg://postgres:postgres@db/erp"}, "MIGRATIONS_DATABASE_URL"),
        ({"redis_url": "redis://redis:6379/0"}, "REDIS_URL"),
        ({"object_storage_access_key": "minioadmin"}, "OBJECT_STORAGE_ACCESS_KEY"),
        ({"object_storage_secret_key": "minioadmin"}, "OBJECT_STORAGE_SECRET_KEY"),
        ({"refresh_cookie_secure": False}, "REFRESH_COOKIE_SECURE"),
        ({"debug": True}, "DEBUG"),
        ({"trusted_proxy_ips": "*"}, "TRUSTED_PROXY_IPS"),
        ({"public_base_url": "http://localhost:8080"}, "PUBLIC_BASE_URL"),
        ({"allowed_origins": "https://erp.example.in,http://localhost:5173"}, "ALLOWED_ORIGINS"),
        ({"public_base_url": "http://erp.example.in"}, "PUBLIC_BASE_URL"),
        ({"smtp_host": "mailhog"}, "SMTP_HOST"),
        ({"smtp_host": "127.0.0.1"}, "SMTP_HOST"),
        ({"smtp_from": "noreply@example.com"}, "SMTP_FROM"),
        ({"otp_delivery": "simulated"}, "OTP_DELIVERY"),
        ({"otp_delivery": " Simulated "}, "OTP_DELIVERY"),
    ],
)
def test_each_known_default_is_reported(override, fragment):
    problems = guard.production_problems(_settings(**override))
    assert any(fragment in p for p in problems), problems


def test_problems_are_reported_together_not_one_at_a_time():
    problems = guard.production_problems(
        _settings(secret_key="local-dev-secret-key-change-in-production-0001", debug=True,
                  object_storage_secret_key="minioadmin")
    )
    assert len(problems) == 3


def test_problems_never_echo_the_secret_itself():
    leaked = "erp_app_dev_pw"
    problems = guard.production_problems(
        _settings(database_url=f"postgresql+asyncpg://erp_app:{leaked}@db:5432/erp")
    )
    assert problems and all(leaked not in p for p in problems)


def test_no_object_storage_configured_is_fine():
    s = _settings(object_storage_access_key=None, object_storage_secret_key=None)
    assert guard.production_problems(s) == []


@pytest.mark.parametrize("env", ["development", "test", "DEVELOPMENT"])
def test_development_is_never_blocked(env):
    s = _settings(environment=env, secret_key="local-dev-secret-key-change-in-production-0001",
                  debug=True, refresh_cookie_secure=False)
    guard.enforce(s)  # does not raise


@pytest.mark.parametrize("env", ["production", "Production", "staging"])
def test_enforce_raises_with_every_problem_listed(env):
    s = _settings(environment=env, secret_key="local-dev-secret-key-change-in-production-0001",
                  debug=True)
    with pytest.raises(guard.InsecureConfigurationError) as info:
        guard.enforce(s)
    assert "SECRET_KEY" in str(info.value) and "DEBUG" in str(info.value)


def test_create_app_refuses_to_start(monkeypatch):
    from app.core.config import get_settings
    from app.main import create_app

    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("SECRET_KEY", "local-dev-secret-key-change-in-production-0001")
    get_settings.cache_clear()
    try:
        with pytest.raises(guard.InsecureConfigurationError):
            create_app()
    finally:
        get_settings.cache_clear()


# --- seed scripts -----------------------------------------------------------------


def test_demo_seeds_refuse_production(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "production")
    with pytest.raises(SystemExit) as info:
        guard.refuse_demo_seed("seed_showcase")
    assert "seed_showcase" in str(info.value)


def test_demo_seeds_run_in_development(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "development")
    guard.refuse_demo_seed("seed_showcase")


@pytest.mark.parametrize("pw", ["ChangeMe!123", "Demo@12345", "Demo!Pass123", "milin", "short1!"])
def test_bootstrap_admin_password_must_not_be_a_default_in_production(monkeypatch, pw):
    monkeypatch.setenv("ENVIRONMENT", "production")
    with pytest.raises(SystemExit):
        guard.check_admin_password(pw)


def test_bootstrap_admin_password_any_in_development(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "development")
    guard.check_admin_password("ChangeMe!123")


def test_every_demo_seed_script_calls_the_guard():
    """A new demo seed that forgets the guard would put known logins into production."""
    from pathlib import Path

    scripts = Path(__file__).resolve().parents[2] / "scripts"
    demo = [p for p in scripts.glob("seed_*.py")]
    assert demo, "no seed scripts found"
    missing = [p.name for p in demo if "refuse_demo_seed(" not in p.read_text(encoding="utf-8")]
    assert missing == [], f"demo seeds without refuse_demo_seed(): {missing}"
    assert "check_admin_password(" in (scripts / "seed.py").read_text(encoding="utf-8")
