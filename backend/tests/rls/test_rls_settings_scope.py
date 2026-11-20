# ruff: noqa: F811 — test parameters named after the imported ``two_tenants`` fixture
"""Settings and print branding must stay inside one company — and must not reach the network.

Two findings, tested together because the second one turns the first into a platform-wide
problem:

* docs/SECURITY_AUDIT_2026-11-13.md **H1** — ``logo_data_uri`` / ``signature_data_uri`` were
  only length-checked and went straight into ``<img src>`` for WeasyPrint, whose default
  fetcher follows ``http(s)://`` and ``file://``. Every PDF render could hit internal hosts.
* Found while fixing H1 (2026-11-20): ``PUT /settings`` stored whatever ``company_id`` the
  body named, and ``GET /settings/{key}?company_id=`` read whichever company was asked for.
  ``system_settings`` has no RLS policy (audit M4), so a company admin could write the
  **instance-wide** ``print_settings`` every company inherits, overwrite another company's,
  or read another company's bank details. Same class as C2.

Runs under real RLS (see conftest).
"""

import pytest
from sqlalchemy import select

from tests.rls.test_rls_tenant_admin import two_tenants  # noqa: F401 — shared fixture

pytestmark = pytest.mark.asyncio

EVIL = "http://169.254.169.254/latest/meta-data/"
PNG = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="


async def _settings_rows(key: str) -> list[tuple[str | None, object]]:
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from app.models.core import SystemSetting
    from tests.rls.conftest import OWNER_URL

    # Read as the owner role, so the check sees every row whichever tenant wrote it.
    engine = create_async_engine(OWNER_URL)
    try:
        async with async_sessionmaker(engine)() as db:
            rows = await db.execute(
                select(SystemSetting.company_id, SystemSetting.value).where(SystemSetting.key == key)
            )
            return [(str(c) if c else None, v) for c, v in rows.all()]
    finally:
        await engine.dispose()


# --- cross-tenant settings ---------------------------------------------------------


async def test_scoped_admin_cannot_write_an_instance_wide_setting(two_tenants):
    client, company_a, _b, _admin, attacker, *_ = two_tenants
    resp = await client.put(
        "/api/v1/settings",
        json={"key": "print_settings", "value": {"logo_data_uri": EVIL}, "company_id": None},
        headers=attacker,
    )
    assert resp.status_code in (200, 403), resp.text
    rows = await _settings_rows("print_settings")
    assert all(c is not None for c, _v in rows), "a company admin wrote an instance-wide setting"
    if resp.status_code == 200:
        assert [c for c, _v in rows] == [company_a["id"]]


async def test_scoped_admin_cannot_write_another_companys_setting(two_tenants):
    client, _a, company_b, _admin, attacker, *_ = two_tenants
    resp = await client.put(
        "/api/v1/settings",
        json={"key": "print_settings", "value": {"signatory_name": "Mallory"}, "company_id": company_b["id"]},
        headers=attacker,
    )
    assert resp.status_code == 403, resp.text
    assert all(c != company_b["id"] for c, _v in await _settings_rows("print_settings"))


async def test_scoped_admin_cannot_read_another_companys_setting(two_tenants):
    client, _a, company_b, admin, attacker, *_ = two_tenants
    resp = await client.put(
        "/api/v1/settings",
        json={"key": "print_settings", "value": {"bank": {"account_no": "000123456789"}},
              "company_id": company_b["id"]},
        headers=admin,
    )
    assert resp.status_code == 200, resp.text

    resp = await client.get(
        "/api/v1/settings/print_settings", params={"company_id": company_b["id"]}, headers=attacker
    )
    assert resp.status_code in (403, 404), resp.text
    assert "000123456789" not in resp.text


async def test_platform_admin_can_still_write_instance_wide(two_tenants):
    client, _a, _b, admin, *_ = two_tenants
    resp = await client.put(
        "/api/v1/settings", json={"key": "some_default", "value": {"x": 1}, "company_id": None}, headers=admin
    )
    assert resp.status_code == 200, resp.text
    assert await _settings_rows("some_default") == [(None, {"x": 1})]


async def test_scoped_admin_can_still_write_own_setting(two_tenants):
    client, company_a, _b, _admin, attacker, *_ = two_tenants
    resp = await client.put(
        "/api/v1/settings",
        json={"key": "own_pref", "value": {"y": 2}, "company_id": company_a["id"]},
        headers=attacker,
    )
    assert resp.status_code == 200, resp.text
    resp = await client.get("/api/v1/settings/own_pref", headers=attacker)
    assert resp.status_code == 200 and resp.json()["value"] == {"y": 2}


# --- H1: print profile images -------------------------------------------------------


@pytest.mark.parametrize(
    "uri",
    [
        EVIL,
        "file:///etc/passwd",
        "https://example.com/logo.png",
        "data:image/svg+xml;base64,PHN2Zy8+",
        "data:text/html;base64,PGgxPg==",
        "data:image/png;base64,not base64 at all <>",
    ],
)
async def test_print_profile_rejects_non_raster_data_uris(two_tenants, uri):
    client, _a, _b, _admin, attacker, *_ = two_tenants
    for field in ("logo_data_uri", "signature_data_uri"):
        resp = await client.put("/api/v1/print-settings", json={field: uri}, headers=attacker)
        assert resp.status_code == 422, (field, uri, resp.text)


async def test_print_profile_accepts_a_png(two_tenants):
    client, _a, _b, _admin, attacker, *_ = two_tenants
    resp = await client.put("/api/v1/print-settings", json={"logo_data_uri": PNG}, headers=attacker)
    assert resp.status_code == 200, resp.text
    assert resp.json()["logo_data_uri"] == PNG


async def test_a_stored_bad_image_is_dropped_but_the_rest_of_the_profile_survives(two_tenants):
    """A value written around the schema (an older row, or the raw settings route) must not
    reach the renderer -- and must not wipe the company's bank details and signatory either."""
    client, company_a, _b, admin, attacker, *_ = two_tenants
    resp = await client.put(
        "/api/v1/settings",
        json={"key": "print_settings", "company_id": company_a["id"],
              "value": {"logo_data_uri": EVIL, "signature_data_uri": PNG,
                        "signatory_name": "A. Partner", "theme": "modern"}},
        headers=admin,
    )
    assert resp.status_code == 200, resp.text

    resp = await client.get("/api/v1/print-settings", headers=attacker)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["logo_data_uri"] is None
    assert body["signature_data_uri"] == PNG
    assert body["signatory_name"] == "A. Partner"
    assert body["theme"] == "modern"

