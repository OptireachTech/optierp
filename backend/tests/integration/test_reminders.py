"""Reminders and notifications, Phase 1 (docs/REMINDERS_AND_NOTIFICATIONS_PLAN.md §14).

The daily run end to end against a real schema: finders → stages → people → notifications, once per
stage; resolving when the record closes; bundling; settings, compulsory locks; snooze and mute; mark
filed; the daily summary; "reached nobody".
"""

import uuid
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import func, select

from tests.integration.analytics_helpers import (
    bank_account,
    customer,
    sales_invoice,
    settle,
    tenant_session,
)

API = "/api/v1"
TODAY = date.today()


@pytest.fixture(autouse=True)
def _no_smtp(monkeypatch):
    """Emails are logged, not sent."""
    sent: list[tuple[list[str], str]] = []

    async def fake_send(to, subject, body, **_kw):
        sent.append((list(to), subject))
        return None

    monkeypatch.setattr("app.services.email.send_email", fake_send)
    return sent


async def _overdue_invoice(client, headers, cust_id, days_overdue: int, rate: int = 1000):
    posting = TODAY - timedelta(days=days_overdue + 5)
    return await sales_invoice(client, headers, cust_id, posting.isoformat(), rate,
                               due_date=(TODAY - timedelta(days=days_overdue)).isoformat())


async def _run(company_id, on: date = TODAY):
    from app.jobs.reminders import run_company

    return await run_company(uuid.UUID(company_id), on)


async def _notes(company_id, kind=None):
    from app.models.mobile import Notification

    async with tenant_session(company_id) as db:
        stmt = select(Notification).where(Notification.company_id == uuid.UUID(company_id))
        if kind:
            stmt = stmt.where(Notification.kind == kind)
        return list((await db.execute(stmt)).scalars())


async def _deliveries(company_id, **where):
    from app.models.reminders import ReminderDelivery

    async with tenant_session(company_id) as db:
        stmt = select(ReminderDelivery).where(ReminderDelivery.company_id == uuid.UUID(company_id))
        for k, v in where.items():
            stmt = stmt.where(getattr(ReminderDelivery, k) == v)
        return list((await db.execute(stmt)).scalars())


@pytest.mark.asyncio
async def test_overdue_invoice_once_per_stage_then_resolved_when_paid(ctx):
    client, company, headers = ctx
    cust = await customer(client, headers, "Sharma Retail")
    inv = await _overdue_invoice(client, headers, cust["id"], 10, rate=48500)

    out = await _run(company["id"])
    assert out.notified == 1
    rows = await _notes(company["id"], "receivable.invoice_overdue")
    assert len(rows) == 1
    n = rows[0]
    assert n.stage and n.stage.startswith("after_")
    assert n.record_key == f"Sales Invoice:{inv['id']}"
    assert n.link["web_path"] == f"/sales-invoices/{inv['id']}"
    assert n.link["company_id"] == company["id"]
    assert "10 days overdue" in n.title
    assert n.why and "owner" in n.why

    # the same day again: nothing new
    again = await _run(company["id"])
    assert again.notified == 0
    assert len(await _notes(company["id"], "receivable.invoice_overdue")) == 1
    assert len(await _deliveries(company["id"], channel="in_app", type_key="receivable.invoice_overdue")) == 1
    # email defaults to the daily summary
    assert [d.status for d in await _deliveries(company["id"], channel="email")] == ["digest"]

    r = await client.get(f"{API}/notifications", headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["unread_count"] == 1
    item = body["items"][0]
    assert item["kind"] == "receivable.invoice_overdue"
    assert item["category"] == "money_in"
    assert item["type_label"] == "Customer invoice overdue"
    assert item["due_label"] == "10 days overdue"
    assert item["company_name"] == company["company_name"]
    assert "open" in item["actions"]

    # paid: resolved with the reason on the next run
    bank = await bank_account(client, company, headers)
    await settle(client, headers, bank, inv, TODAY.isoformat(), 48500)
    await _run(company["id"])
    n = (await _notes(company["id"], "receivable.invoice_overdue"))[0]
    assert n.resolved_at is not None
    assert n.resolved_reason == "Paid"
    r = await client.get(f"{API}/notifications/unread-count", headers=headers)
    assert r.json()["unread_count"] == 0


@pytest.mark.asyncio
async def test_three_new_overdue_invoices_come_as_one_bundle(ctx):
    client, company, headers = ctx
    cust = await customer(client, headers, "Bulk Buyer")
    for days in (5, 9, 20):
        await _overdue_invoice(client, headers, cust["id"], days)
    await _run(company["id"])
    rows = await _notes(company["id"], "receivable.invoice_overdue")
    assert len(rows) == 1
    group = rows[0]
    assert group.group_count == 3
    assert group.record_key.startswith("group:")
    assert group.link["screen"] == "notification_group"

    r = await client.get(f"{API}/notifications/{group.id}/group", headers=headers)
    assert r.status_code == 200, r.text
    assert len(r.json()["items"]) == 3
    assert r.json()["notification"]["group"] == {"count": 3, "label": "3 invoices"}
    # every record is logged, so tomorrow's stages go one by one
    assert len(await _deliveries(company["id"], channel="in_app", type_key="receivable.invoice_overdue")) == 3


@pytest.mark.asyncio
async def test_settings_switch_off_and_compulsory_lock(ctx):
    client, company, headers = ctx
    r = await client.get(f"{API}/me/reminders", headers=headers)
    assert r.status_code == 200, r.text
    data = r.json()
    assert [c["key"] for c in data["channels"]] == ["in_app", "email"]
    types = {t["key"]: t for t in data["types"]}
    t = types["receivable.invoice_overdue"]
    assert t["setting"]["enabled"] is True and t["source"] == "role_default"
    assert set(t["supports"]["channels"]) == {"in_app", "email"}
    assert types["access.consent_waiting"]["locked"] is True

    # a channel that is not listed is refused
    r = await client.put(f"{API}/me/reminders/types/receivable.invoice_overdue",
                         json={"channels": {"whatsapp": "instant"}}, headers=headers)
    assert r.status_code == 422

    r = await client.put(f"{API}/me/reminders/types/receivable.invoice_overdue",
                         json={"enabled": False, "channels": {"email": "off"}}, headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["setting"]["enabled"] is False and r.json()["source"] == "this_company"

    cust = await customer(client, headers, "Quiet Co")
    await _overdue_invoice(client, headers, cust["id"], 4)
    await _run(company["id"])
    assert await _notes(company["id"], "receivable.invoice_overdue") == []
    assert [d.status for d in await _deliveries(company["id"], type_key="receivable.invoice_overdue")] == ["nobody"]

    # the weekly note tells the owners
    from app.jobs.reminders import run_weekly

    assert await run_weekly(on_date=TODAY) == 1
    assert len(await _notes(company["id"], "account.reminders_nobody")) == 1

    # compulsory for System Manager: switched on again and locked
    r = await client.put(f"{API}/settings/reminders",
                         json={"compulsory": {"receivable.invoice_overdue": ["System Manager"]}}, headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["compulsory"] == {"receivable.invoice_overdue": ["System Manager"]}
    r = await client.get(f"{API}/me/reminders", headers=headers)
    t = next(x for x in r.json()["types"] if x["key"] == "receivable.invoice_overdue")
    assert t["locked"] is True and t["setting"]["enabled"] is True
    assert "Required by" in t["locked_reason"]
    r = await client.put(f"{API}/me/reminders/types/receivable.invoice_overdue", json={"enabled": False},
                         headers=headers)
    assert r.status_code == 422
    assert r.json()["code"] == "ERR_REMINDER_LOCKED"
    # a locked type cannot be made compulsory, and an unknown one is refused
    r = await client.put(f"{API}/settings/reminders", json={"compulsory": {"team.role_changed": ["Viewer"]}},
                         headers=headers)
    assert r.status_code == 422

    # reset goes back to the default
    r = await client.delete(f"{API}/me/reminders/types/receivable.invoice_overdue", headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["source"] in ("role_default", "compulsory")


@pytest.mark.asyncio
async def test_snooze_mute_unread_and_why(ctx):
    client, company, headers = ctx
    cust = await customer(client, headers, "Snoozy Ltd")
    await _overdue_invoice(client, headers, cust["id"], 3)
    await _run(company["id"])
    n = (await _notes(company["id"], "receivable.invoice_overdue"))[0]

    r = await client.get(f"{API}/notifications/{n.id}/why", headers=headers)
    assert r.status_code == 200 and "owner" in r.json()["why"]
    assert r.json()["settings_path"] == "/notifications/settings?type=receivable.invoice_overdue"

    r = await client.post(f"{API}/notifications/{n.id}/snooze", json={"preset": "tomorrow"}, headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["snoozed_until"] is not None
    assert (await client.get(f"{API}/notifications/unread-count", headers=headers)).json()["unread_count"] == 0
    assert (await client.get(f"{API}/notifications", headers=headers)).json()["total"] == 0

    # it comes back when its time comes
    from app.jobs.reminders import wake_snoozed
    from app.models.mobile import Notification

    async with tenant_session(company["id"]) as db:
        row = await db.get(Notification, n.id)
        row.snoozed_until = datetime.now(UTC) - timedelta(minutes=1)
        await db.commit()
    assert await wake_snoozed() == 1
    assert (await client.get(f"{API}/notifications/unread-count", headers=headers)).json()["unread_count"] == 1

    r = await client.post(f"{API}/notifications/{n.id}/read", headers=headers)
    assert r.json()["read_at"] is not None
    r = await client.post(f"{API}/notifications/{n.id}/unread", headers=headers)
    assert r.json()["read_at"] is None

    r = await client.post(f"{API}/notifications/{n.id}/mute", json={"this_type_only": True}, headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["resolved_reason"] == "You stopped these reminders"
    mutes = (await client.get(f"{API}/me/reminders/mutes", headers=headers)).json()
    assert len(mutes) == 1 and mutes[0]["type_key"] == "receivable.invoice_overdue"
    r = await client.delete(f"{API}/me/reminders/mutes/{mutes[0]['id']}", headers=headers)
    assert r.status_code == 204

    # someone else's notification is not found
    r = await client.post(f"{API}/notifications/{uuid.uuid4()}/read", headers=headers)
    assert r.status_code == 404


@pytest.mark.asyncio
async def test_gst_reminders_stop_when_marked_filed(ctx):
    client, company, headers = ctx
    from app.models.core import Company

    async with tenant_session(company["id"]) as db:
        row = await db.get(Company, uuid.UUID(company["id"]))
        row.tax_id = "27AAAAA0000A1Z5"
        row.creation = datetime(2026, 10, 1, tzinfo=UTC)
        await db.commit()

    on = date(2026, 12, 17)  # GSTR-3B for November is due on 20 Dec
    await _run(company["id"], on)
    due = {n.record_key: n for n in await _notes(company["id"], "gst.return_due")}
    assert "GSTR3B:2026-11" in due
    assert due["GSTR3B:2026-11"].stage == "before_3"
    assert due["GSTR3B:2026-11"].actions == ["open", "mark_filed", "snooze", "mute"]

    r = await client.get(f"{API}/compliance/returns-filed", headers=headers)
    assert r.status_code == 200, r.text
    assert any(x["obligation_key"] == "GSTR3B:2026-11" for x in r.json())

    r = await client.post(f"{API}/compliance/filing-marks",
                          json={"obligation_key": "GSTR3B:2026-11", "filed_on": "2026-12-18", "reference": "AA2712261234567"},
                          headers=headers)
    assert r.status_code == 201, r.text
    mark_id = r.json()["id"]
    n = next(x for x in await _notes(company["id"], "gst.return_due") if x.record_key == "GSTR3B:2026-11")
    assert n.resolved_at is not None and n.resolved_reason.startswith("Marked filed")

    # after the due date a filed return is never "late"
    await _run(company["id"], date(2026, 12, 23))
    assert "GSTR3B:2026-11" not in {n.record_key for n in await _notes(company["id"], "gst.return_late")}

    r = await client.post(f"{API}/compliance/filing-marks", json={"obligation_key": "NOPE:1", "filed_on": "2026-12-18"},
                          headers=headers)
    assert r.status_code == 422
    r = await client.delete(f"{API}/compliance/filing-marks/{mark_id}", headers=headers)
    assert r.status_code == 204


@pytest.mark.asyncio
async def test_alert_to_one_person_and_cross_company_reading(ctx):
    client, company, headers = ctx
    from app.core.security import hash_password
    from app.models.core import Role, User, UserRole
    from app.services.reminders import alerts

    async with tenant_session(company["id"]) as db:
        if await db.scalar(select(Role.id).where(Role.name == "Accounts User")) is None:
            db.add(Role(name="Accounts User"))
        clerk = User(email="clerk@test.io", first_name="Clerk", hashed_password=hash_password("Passw0rd!xyz"))
        db.add(clerk)
        await db.flush()
        db.add(UserRole(user_id=clerk.id, role="Accounts User", company_id=uuid.UUID(company["id"])))
        await db.commit()
        clerk_id = clerk.id

    await alerts.role_changed(uuid.UUID(company["id"]), company["company_name"], clerk_id, ["Accounts User"])
    rows = await _notes(company["id"], "team.role_changed")
    assert [r.user_id for r in rows] == [clerk_id]

    # the owner sees none of the clerk's; companies list counts mine only
    r = await client.get(f"{API}/notifications?all_companies=true", headers=headers)
    assert r.status_code == 200, r.text
    assert all(i["kind"] != "team.role_changed" for i in r.json()["items"])
    r = await client.get(f"{API}/notifications/companies", headers=headers)
    assert r.status_code == 200, r.text
    assert [c["company_id"] for c in r.json()] == [company["id"]]

    # the clerk does not get money types they have no permission for... but does get invoice reminders
    r = await client.post(f"{API}/auth/login", json={"email": "clerk@test.io", "password": "Passw0rd!xyz"})
    assert r.status_code == 200, r.text
    clerk_headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
    r = await client.get(f"{API}/notifications?all_companies=true", headers=clerk_headers)
    assert [i["kind"] for i in r.json()["items"]] == ["team.role_changed"]
    r = await client.post(f"{API}/auth/switch-company", json={"company_id": company["id"]}, headers=clerk_headers)
    assert r.status_code == 200, r.text
    clerk_headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
    r = await client.get(f"{API}/notifications", headers=clerk_headers)
    assert r.status_code == 200, r.text
    assert [i["kind"] for i in r.json()["items"]] == ["team.role_changed"]
    r = await client.get(f"{API}/me/reminders", headers=clerk_headers)
    keys = {t["key"] for t in r.json()["types"]}
    assert "team.role_changed" in keys
    assert "access.consent_waiting" not in keys  # owners only
    # a person cannot change company settings
    assert (await client.get(f"{API}/settings/reminders", headers=clerk_headers)).status_code == 403


@pytest.mark.asyncio
async def test_preview_writes_nothing_and_log_lists(ctx):
    client, company, headers = ctx
    cust = await customer(client, headers, "Preview Pvt")
    await _overdue_invoice(client, headers, cust["id"], 2)
    r = await client.get(f"{API}/settings/reminders/preview", params={"on": TODAY.isoformat()}, headers=headers)
    assert r.status_code == 200, r.text
    rows = [x for x in r.json()["rows"] if x["type_key"] == "receivable.invoice_overdue"]
    assert len(rows) == 1 and rows[0]["already_sent"] is False
    assert await _notes(company["id"]) == []
    assert await _deliveries(company["id"]) == []

    await _run(company["id"])
    r = await client.get(f"{API}/settings/reminders/log", headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["total"] >= 1
    r = await client.get(f"{API}/settings/reminders/preview", params={"on": TODAY.isoformat()}, headers=headers)
    rows = [x for x in r.json()["rows"] if x["type_key"] == "receivable.invoice_overdue"]
    assert rows[0]["already_sent"] is True


@pytest.mark.asyncio
async def test_daily_summary_email_once_a_day(ctx, _no_smtp):
    client, company, headers = ctx
    from app.jobs.reminders import send_digests
    from app.models.core import EmailLog

    cust = await customer(client, headers, "Digest Co")
    await _overdue_invoice(client, headers, cust["id"], 6)
    await _run(company["id"])

    r = await client.put(f"{API}/me/reminders/general", json={"digest": {"enabled": True, "time": "00:00"}},
                         headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["digest"] == {"enabled": True, "time": "00:00"}

    assert await send_digests() == 1
    assert len(_no_smtp) == 1
    assert "summary" in _no_smtp[0][1]
    assert await send_digests() == 0  # once a day
    async with tenant_session(company["id"]) as db:
        n = await db.scalar(select(func.count()).select_from(EmailLog).where(
            EmailLog.reference_doctype == "Reminder Digest"))
    assert n == 1

    # pause
    r = await client.put(f"{API}/me/reminders/general", json={"paused_until": (TODAY + timedelta(days=3)).isoformat()},
                         headers=headers)
    assert r.status_code == 200 and r.json()["paused_until"] == (TODAY + timedelta(days=3)).isoformat()


@pytest.mark.asyncio
async def test_mobile_saved_but_not_verified_while_codes_are_off(ctx, monkeypatch):
    # With WhatsApp off and no development simulation (OTP_DELIVERY=off) no code can go out.
    # Simulation is covered in test_otp_login.py.
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "otp_delivery", "off")
    client, _company, headers = ctx
    r = await client.put(f"{API}/me/mobile", json={"mobile": "98123 45678"}, headers=headers)
    assert r.status_code == 200, r.text
    assert r.json() == {"number": "+919812345678", "verified": False, "code_sent": False,
                        "note": "Saved. Codes cannot be sent yet, so it is not confirmed.", "simulated_code": None}
    r = await client.post(f"{API}/me/mobile/verify", json={"code": "123456"}, headers=headers)
    assert r.status_code == 409
    assert r.json()["code"] == "ERR_WHATSAPP_OFF"
