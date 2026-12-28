"""Integration: sign in by mobile number with a one-time code (migration 0155).

In development the code is simulated: nothing is sent and the API hands it back, so the app shows it
and the person copies it in. These tests run in simulation unless they switch it.
"""

import random
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select, update

from app.core.config import get_settings
from tests.integration.conftest import PW

pytestmark = pytest.mark.asyncio

API = "/api/v1"
MOBILE = {"X-Client": "mobile", "X-Device-Id": "device-otp"}
NUMBER = "+919812345678"


@pytest.fixture(autouse=True)
def _simulated(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "otp_delivery", "simulated")
    monkeypatch.setattr(s, "whatsapp_enabled", False)
    monkeypatch.setattr(s, "whatsapp_provider", "")


async def _confirm(client, headers, number="98123 45678") -> None:
    r = await client.put(f"{API}/me/mobile", json={"mobile": number}, headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["code_sent"] is True and body["verified"] is False
    assert body["simulated_code"] and len(body["simulated_code"]) == 6
    assert body["note"].startswith("Simulation")
    r = await client.post(f"{API}/me/mobile/verify", json={"code": body["simulated_code"]}, headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["verified"] is True


async def _ask(client, number=NUMBER) -> dict:
    r = await client.post(f"{API}/auth/otp/request", json={"mobile": number}, headers=MOBILE)
    assert r.status_code == 200, r.text
    return r.json()


async def test_sign_in_by_mobile_number_in_simulation(ctx):
    client, company, headers = ctx
    await _confirm(client, headers)
    client.cookies.clear()

    asked = await _ask(client, "+91 98123 45678")
    assert asked["mobile"] == NUMBER
    assert asked["channel"] == "simulated" and asked["simulated"] is True
    assert asked["expires_in"] == 300 and asked["resend_after"] == 60
    code = asked["simulated_code"]
    assert code and code.isdigit() and len(code) == 6

    r = await client.post(f"{API}/auth/otp/verify", json={"mobile": "9812345678", "code": code}, headers=MOBILE)
    assert r.status_code == 200, r.text
    token = r.json()
    assert token["email"] == "admin@test.io"
    assert token["access_token"] and token["refresh_token"]
    assert not r.headers.get("set-cookie")

    # the session is a normal one: it refreshes and reaches the company
    r = await client.post(f"{API}/auth/refresh", json={"refresh_token": token["refresh_token"]}, headers=MOBILE)
    assert r.status_code == 200, r.text
    r = await client.post(f"{API}/auth/switch-company", json={"company_id": company["id"]},
                          headers={"Authorization": f"Bearer {r.json()['access_token']}"})
    assert r.status_code == 200, r.text

    # a code works once
    r = await client.post(f"{API}/auth/otp/verify", json={"mobile": NUMBER, "code": code}, headers=MOBILE)
    assert r.status_code == 401
    assert r.json()["detail"] == "That code is wrong or has expired. Ask for a new one."


async def test_the_browser_gets_the_cookie_as_with_a_password(ctx):
    client, _company, headers = ctx
    await _confirm(client, headers)
    client.cookies.clear()
    code = (await _ask(client))["simulated_code"]
    r = await client.post(f"{API}/auth/otp/verify", json={"mobile": NUMBER, "code": code})
    assert r.status_code == 200, r.text
    assert r.json()["refresh_token"] is None
    assert "set-cookie" in r.headers


async def test_three_wrong_tries_end_the_code(ctx):
    client, _company, headers = ctx
    await _confirm(client, headers)
    code = (await _ask(client))["simulated_code"]
    wrong = f"{(int(code) + 1) % 1_000_000:06d}"
    for _ in range(3):
        r = await client.post(f"{API}/auth/otp/verify", json={"mobile": NUMBER, "code": wrong}, headers=MOBILE)
        assert r.status_code == 401
    r = await client.post(f"{API}/auth/otp/verify", json={"mobile": NUMBER, "code": code}, headers=MOBILE)
    assert r.status_code == 401  # the right code no longer works
    code = (await _ask(client))["simulated_code"]
    r = await client.post(f"{API}/auth/otp/verify", json={"mobile": NUMBER, "code": code}, headers=MOBILE)
    assert r.status_code == 200, r.text


async def test_asking_again_replaces_the_code_and_an_old_code_expires(ctx):
    from app.core.database import async_session_factory
    from app.models.core import AuthOtpCode

    client, _company, headers = ctx
    await _confirm(client, headers)
    first = (await _ask(client))["simulated_code"]
    second = (await _ask(client))["simulated_code"]
    if first != second:
        r = await client.post(f"{API}/auth/otp/verify", json={"mobile": NUMBER, "code": first}, headers=MOBILE)
        assert r.status_code == 401

    async with async_session_factory() as db:
        await db.execute(update(AuthOtpCode).where(AuthOtpCode.closed_at.is_(None))
                         .values(expires_at=datetime.now(UTC) - timedelta(seconds=1)))
        await db.commit()
    r = await client.post(f"{API}/auth/otp/verify", json={"mobile": NUMBER, "code": second}, headers=MOBILE)
    assert r.status_code == 401

    async with async_session_factory() as db:
        rows = (await db.execute(select(AuthOtpCode).order_by(AuthOtpCode.creation))).scalars().all()
    assert [r.closed_reason for r in rows] == ["replaced", None]
    assert all(r.code_hash not in (first, second) and len(r.code_hash) == 64 for r in rows)  # only hashes kept
    assert rows[-1].device_id == "device-otp"


async def test_a_number_nobody_confirmed_gets_no_code(ctx):
    from app.core.database import async_session_factory
    from app.models.core import AuthOtpCode

    client, _company, headers = ctx
    # saved but never confirmed: not enough to sign in
    r = await client.put(f"{API}/me/mobile", json={"mobile": "98123 45678"}, headers=headers)
    assert r.status_code == 200
    asked = await _ask(client)
    assert asked["simulated_code"] is None
    assert "no active account" in asked["message"]
    r = await client.post(f"{API}/auth/otp/verify", json={"mobile": NUMBER, "code": "123456"}, headers=MOBILE)
    assert r.status_code == 401
    async with async_session_factory() as db:
        assert await db.scalar(select(func.count()).select_from(AuthOtpCode)) == 0


async def test_a_disabled_account_cannot_sign_in_by_code(ctx):
    from app.core.database import async_session_factory
    from app.models.core import User

    client, _company, headers = ctx
    await _confirm(client, headers)
    async with async_session_factory() as db:
        await db.execute(update(User).where(User.email == "admin@test.io").values(is_active=False))
        await db.commit()
    asked = await _ask(client)
    assert asked["simulated_code"] is None


async def test_confirming_a_number_moves_it_from_another_account(ctx):
    from app.core.database import async_session_factory
    from app.core.security import hash_password
    from app.models.core import User

    client, _company, headers = ctx
    async with async_session_factory() as db:
        other = User(email="old-holder@test.io", first_name="Old", hashed_password=hash_password(PW),
                     mobile=NUMBER, mobile_verified_at=datetime.now(UTC), mobile_verified_via="simulated")
        db.add(other)
        await db.commit()
        other_id = other.id

    await _confirm(client, headers)
    async with async_session_factory() as db:
        other = await db.get(User, other_id)
        assert other.mobile == NUMBER and other.mobile_verified_at is None
    code = (await _ask(client))["simulated_code"]
    r = await client.post(f"{API}/auth/otp/verify", json={"mobile": NUMBER, "code": code}, headers=MOBILE)
    assert r.json()["email"] == "admin@test.io"


async def test_with_codes_switched_off_nothing_is_sent(ctx, monkeypatch):
    client, _company, headers = ctx
    monkeypatch.setattr(get_settings(), "otp_delivery", "off")
    r = await client.post(f"{API}/auth/otp/request", json={"mobile": NUMBER}, headers=MOBILE)
    assert r.status_code == 409 and r.json()["code"] == "ERR_OTP_OFF"
    r = await client.post(f"{API}/auth/otp/verify", json={"mobile": NUMBER, "code": "123456"}, headers=MOBILE)
    assert r.status_code == 409 and r.json()["code"] == "ERR_OTP_OFF"
    r = await client.put(f"{API}/me/mobile", json={"mobile": "98123 45678"}, headers=headers)
    assert r.json() == {"number": NUMBER, "verified": False, "code_sent": False,
                        "note": "Saved. Codes cannot be sent yet, so it is not confirmed.", "simulated_code": None}


async def test_a_number_confirmed_in_simulation_does_not_sign_in_once_codes_are_real(ctx, monkeypatch):
    from app.core.database import async_session_factory
    from app.models.core import AuthOtpCode

    client, _company, headers = ctx
    await _confirm(client, headers)
    s = get_settings()
    monkeypatch.setattr(s, "otp_delivery", "whatsapp")
    monkeypatch.setattr(s, "whatsapp_enabled", True)
    monkeypatch.setattr(s, "whatsapp_provider", "meta_cloud")
    asked = await _ask(client)
    assert asked["channel"] == "whatsapp" and asked["simulated"] is False and asked["simulated_code"] is None
    assert asked["message"] == "If this number is confirmed on an account, a code is on its way."
    async with async_session_factory() as db:
        assert await db.scalar(select(func.count()).select_from(AuthOtpCode)) == 0


async def test_one_code_a_minute_per_number(ctx, monkeypatch):
    from app.core import rate_limit

    client, _company, _headers = ctx
    monkeypatch.setattr(get_settings(), "auth_rate_limit_enabled", True)
    rate_limit.reset_memory_fallback()
    number = f"+9199{random.randrange(10**8):08d}"  # fresh number: no count left over in Redis
    r = await client.post(f"{API}/auth/otp/request", json={"mobile": number},
                          headers={**MOBILE, "X-Device-Id": f"rl-{number}"})
    assert r.status_code == 200, r.text
    r = await client.post(f"{API}/auth/otp/request", json={"mobile": number},
                          headers={**MOBILE, "X-Device-Id": f"rl-{number}"})
    assert r.status_code == 429
    assert "Ask again in 60 seconds" in r.json()["detail"]


# --- a number given at sign-up (POST /auth/signup "mobile") ---------------------------------------


async def _signup(client, email: str, **extra):
    return await client.post(f"{API}/auth/signup", json={
        "org_type": "business", "org_name": f"Shop of {email.split('@')[0]}", "first_name": "Mita",
        "email": email, "password": PW, **extra})


async def _stored_mobile(email: str):
    from app.core.database import async_session_factory
    from app.models.core import User

    async with async_session_factory() as db:
        return (await db.execute(select(User.mobile, User.mobile_verified_at).where(User.email == email))).one()


async def test_a_number_given_at_sign_up_signs_in_only_once_confirmed(ctx):
    client, _company, _headers = ctx
    client.cookies.clear()
    r = await _signup(client, "mita@mobiletraders.in", mobile="98123 45678")
    assert r.status_code == 201, r.text
    owner = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert await _stored_mobile("mita@mobiletraders.in") == (NUMBER, None)

    # My reminders shows it, not confirmed; it cannot sign in yet
    mine = (await client.get(f"{API}/me/reminders", headers=owner)).json()["general"]["mobile"]
    assert mine["number"] == NUMBER and mine["verified"] is False
    assert (await _ask(client))["simulated_code"] is None

    # confirmed with a code, it signs her in
    await _confirm(client, owner)
    code = (await _ask(client))["simulated_code"]
    r = await client.post(f"{API}/auth/otp/verify", json={"mobile": NUMBER, "code": code}, headers=MOBILE)
    assert r.status_code == 200, r.text
    assert r.json()["email"] == "mita@mobiletraders.in"


async def test_sign_up_checks_the_number_before_it_creates_anything(ctx):
    client, _company, _headers = ctx
    for bad, says in (("12345", "Enter a mobile number"), ("98123 456789", "Add the country code")):
        r = await _signup(client, "ravi@numbers.in", mobile=bad)
        assert r.status_code == 422, r.text
        assert r.json()["field"] == "mobile" and says in r.json()["detail"]
    # nothing was left behind by the refused tries: the same email signs up
    r = await _signup(client, "ravi@numbers.in", mobile="+44 7700 900123")
    assert r.status_code == 201, r.text
    assert (await _stored_mobile("ravi@numbers.in"))[0] == "+447700900123"
    # the number stays optional for the API (older clients, invitations)
    r = await _signup(client, "no.number@numbers.in")
    assert r.status_code == 201, r.text
    assert await _stored_mobile("no.number@numbers.in") == (None, None)


async def test_a_number_confirmed_on_another_account_is_not_taken_at_sign_up(ctx):
    client, _company, headers = ctx
    await _confirm(client, headers)  # the admin holds NUMBER, confirmed
    r = await _signup(client, "late@numbers.in", mobile=NUMBER)
    assert r.status_code == 201, r.text
    assert await _stored_mobile("late@numbers.in") == (NUMBER, None)
    asked = await _ask(client)
    r = await client.post(f"{API}/auth/otp/verify", json={"mobile": NUMBER, "code": asked["simulated_code"]},
                          headers=MOBILE)
    assert r.status_code == 200 and r.json()["email"] == "admin@test.io"
