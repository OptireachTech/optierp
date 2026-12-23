"""Integration: the mobile session — refresh token in the body, not a cookie (X-Client: mobile)."""

import pytest

from tests.integration.conftest import PW

pytestmark = pytest.mark.asyncio

MOBILE = {"X-Client": "mobile", "X-Device-Id": "device-1"}
LOGIN = {"email": "admin@test.io", "password": PW}


async def test_mobile_login_refresh_rotate_and_logout_use_the_body(ctx):
    client, _company, _headers = ctx
    client.cookies.clear()

    r = await client.post("/api/v1/auth/login", json=LOGIN, headers=MOBILE)
    assert r.status_code == 200, r.text
    first = r.json()["refresh_token"]
    assert first and not r.headers.get("set-cookie")

    r = await client.post("/api/v1/auth/refresh", json={"refresh_token": first}, headers=MOBILE)
    assert r.status_code == 200, r.text
    second = r.json()["refresh_token"]
    assert second and second != first and r.json()["access_token"]

    # the first token was rotated away: presenting it again is theft and kills every session
    r = await client.post("/api/v1/auth/refresh", json={"refresh_token": first}, headers=MOBILE)
    assert r.status_code == 401
    r = await client.post("/api/v1/auth/refresh", json={"refresh_token": second}, headers=MOBILE)
    assert r.status_code == 401

    r = await client.post("/api/v1/auth/login", json=LOGIN, headers=MOBILE)
    token = r.json()["refresh_token"]
    r = await client.post("/api/v1/auth/logout", json={"refresh_token": token}, headers=MOBILE)
    assert r.status_code == 200
    r = await client.post("/api/v1/auth/refresh", json={"refresh_token": token}, headers=MOBILE)
    assert r.status_code == 401


async def test_browser_login_still_uses_the_cookie_and_returns_no_token(ctx):
    client, _company, _headers = ctx
    client.cookies.clear()
    r = await client.post("/api/v1/auth/login", json=LOGIN)
    assert r.status_code == 200
    assert r.json()["refresh_token"] is None
    assert "set-cookie" in r.headers
    r = await client.post("/api/v1/auth/refresh")  # cookie only, no body
    assert r.status_code == 200, r.text
