"""Integration: device registration and the in-app alert feed."""

import uuid

import pytest

from tests.integration.analytics_helpers import API, tenant_session
from tests.integration.test_me_pending import _login, _user

pytestmark = pytest.mark.asyncio

TOKEN = "fcm-token-abcdefghijklmnop"


async def test_devices_register_move_and_unregister(ctx):
    client, company, admin = ctx
    r = await client.post(f"{API}/devices", json={"token": TOKEN, "platform": "android", "device_id": "d1"},
                          headers=admin)
    assert r.status_code == 200, r.text
    again = await client.post(f"{API}/devices", json={"token": TOKEN, "platform": "android", "app_version": "1.2"},
                              headers=admin)
    assert again.status_code == 200 and again.json()["app_version"] == "1.2"

    # a second login on the same phone takes the token over
    await _user(company["id"], "other@test.io", {"Sales Invoice": {"read"}})
    other = await _login(client, "other@test.io", company["id"])
    assert (await client.post(f"{API}/devices", json={"token": TOKEN, "platform": "ios"}, headers=other)).status_code == 200

    from sqlalchemy import select

    from app.core.database import async_session_factory
    from app.models.mobile import DeviceToken

    async with async_session_factory() as db:
        rows = (await db.scalars(select(DeviceToken))).all()
    assert len(rows) == 1 and rows[0].platform == "ios"

    # the earlier owner can no longer remove it; its holder can
    assert (await client.delete(f"{API}/devices", params={"token": TOKEN}, headers=admin)).status_code == 204
    async with async_session_factory() as db:
        assert len((await db.scalars(select(DeviceToken))).all()) == 1
    assert (await client.delete(f"{API}/devices", params={"token": TOKEN}, headers=other)).status_code == 204
    async with async_session_factory() as db:
        assert (await db.scalars(select(DeviceToken))).all() == []


async def test_the_feed_lists_only_my_alerts_and_tracks_read(ctx):
    client, company, admin = ctx
    me = (await client.get(f"{API}/auth/me", headers=admin)).json()
    await _user(company["id"], "other@test.io", {"Sales Invoice": {"read"}})

    from sqlalchemy import select

    from app.core.database import async_session_factory
    from app.models.core import User
    from app.services.notification_feed import notify

    async with async_session_factory() as db:
        other_id = (await db.scalar(select(User.id).where(User.email == "other@test.io")))
    cid = uuid.UUID(company["id"])
    async with tenant_session(company["id"]) as db:
        await notify(db, company_id=cid, user_ids=[uuid.UUID(me["id"])], kind="approval_needed",
                     title="3 drafts need approval", reference_doctype="Sales Invoice")
        await notify(db, company_id=cid, user_ids=[uuid.UUID(me["id"])], kind="compliance_due", title="GSTR-3B due")
        await notify(db, company_id=cid, user_ids=[other_id], kind="x", title="not yours")
        await db.commit()

    got = (await client.get(f"{API}/notifications", headers=admin)).json()
    assert got["total"] == 2 and got["unread_count"] == 2
    assert {n["kind"] for n in got["items"]} == {"approval_needed", "compliance_due"}
    first = got["items"][0]["id"]

    assert (await client.post(f"{API}/notifications/{first}/read", headers=admin)).json()["read_at"]
    assert (await client.get(f"{API}/notifications/unread-count", headers=admin)).json() == {"unread_count": 1}
    assert (await client.get(f"{API}/notifications", params={"unread_only": True}, headers=admin)).json()["total"] == 1
    assert (await client.post(f"{API}/notifications/read-all", headers=admin)).json() == {"marked": 1}
    assert (await client.get(f"{API}/notifications/unread-count", headers=admin)).json()["unread_count"] == 0

    # someone else's alert is not found, not forbidden
    other = await _login(client, "other@test.io", company["id"])
    mine = (await client.get(f"{API}/notifications", headers=other)).json()
    assert mine["total"] == 1
    assert (await client.post(f"{API}/notifications/{first}/read", headers=other)).status_code == 404
