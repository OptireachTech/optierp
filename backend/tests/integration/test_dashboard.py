"""Integration: GET /dashboard returns only the cards the caller may read, with ageing by due
date, period comparison and a 60 second cache."""

from datetime import date, timedelta

import pytest

from tests.integration.analytics_helpers import add_fiscal_year, customer, purchase_invoice, sales_invoice, supplier
from tests.integration.conftest import PW

pytestmark = pytest.mark.asyncio

API = "/api/v1"


async def _user_who_may_read(company_id, email, doctypes):
    from app.core.database import async_session_factory
    from app.core.security import hash_password
    from app.models.core import Role, RolePermission, User, UserRole

    role = f"Reader {email}"
    async with async_session_factory() as db:
        db.add(Role(name=role, is_system=False))
        for doctype in doctypes:
            db.add(RolePermission(role=role, doctype=doctype, company_id=None, can_read=True))
        user = User(email=email, first_name="Reader", hashed_password=hash_password(PW))
        db.add(user)
        await db.flush()
        db.add(UserRole(user_id=user.id, role=role, company_id=company_id))
        await db.commit()


async def _login(client, email, company_id):
    r = await client.post(f"{API}/auth/login", json={"email": email, "password": PW, "company_id": str(company_id)})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _cards(body):
    return {c["key"]: c for c in body["cards"]}


async def test_owner_sees_every_non_practice_card_with_correct_numbers(ctx):
    client, company, admin = ctx
    today = date.today()
    await add_fiscal_year(company["id"], str(today.year), date(today.year, 1, 1), date(today.year, 12, 31))
    cust = await customer(client, admin, "Dash Customer")
    await sales_invoice(client, admin, cust["id"], today.isoformat(), 1000)
    # 70 days old and due 40 days ago: overdue by its due date, in the 31-60 band
    await sales_invoice(client, admin, cust["id"], (today - timedelta(days=70)).isoformat(), 400,
                        due_date=(today - timedelta(days=40)).isoformat())
    sup = await supplier(client, admin, "Dash Supplier")
    await purchase_invoice(client, admin, sup["id"], today.isoformat(), 300)

    r = await client.get(f"{API}/dashboard", params={"period": "fy", "compare": "true"}, headers=admin)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["period"]["from"] == f"{today.year if today.month >= 4 else today.year - 1}-04-01"
    assert body["period"]["to"] == today.isoformat()
    assert {"previous_from", "previous_to"} <= set(body["period"]) and body["as_of"]
    cards = _cards(body)
    # The owner's Home (docs/ROLE_DASHBOARD_PLAN.md §5); no practice or secretarial cards: neither is set up.
    assert body["persona"]["key"] == "owner"
    # Grouped by section (money, compliance, work, stock, production, sales, purchase), persona order inside.
    assert [c["key"] for c in body["cards"]] == [
        "sales", "profit", "cash_bank", "receivables", "payables", "purchases", "collections", "expenses",
        "bank_unreconciled", "tax_due", "drafts", "stock_value", "low_stock", "production", "sales_orders",
        "customers", "purchase_orders", "suppliers"]
    assert [s["key"] for s in body["sections"]] == ["money", "compliance", "work", "stock", "production", "sales", "purchase"]
    in_period = sum(1 for d in (today, today - timedelta(days=70)) if d.isoformat() >= body["period"]["from"])
    assert cards["sales"]["detail"]["invoice_count"] == in_period and "a month on average" in cards["sales"]["summary"]
    assert not [k for k, c in cards.items() if c["detail"].get("unavailable")]
    assert len(cards["sales"]["series"]["points"]) == 12 and cards["sales"]["report"] == "sales-trend"
    # The months of this financial year in the series add up to the year-to-date card.
    in_fy = [p for p in cards["sales"]["series"]["points"] if p["month"] >= body["period"]["from"][:7]]
    assert sum(float(p["value"]) for p in in_fy) == pytest.approx(float(cards["sales"]["value"]))
    assert float(cards["purchases"]["value"]) == 300
    assert cards["sales"]["previous_value"] is not None  # compare=true
    recv = cards["receivables"]
    assert float(recv["value"]) > 0 and recv["detail"]["overdue_basis"] == "due date"
    assert recv["detail"]["overdue_count"] == 1
    assert float(recv["detail"]["ageing"]["overdue_31_60"]) > 0 and float(recv["detail"]["ageing"]["current"]) > 0
    # Both invoices were raised after the same date last year, so a year ago nothing was owed:
    # today's outstanding less the ledger's movement since then.
    assert float(recv["previous_value"]) == 0 and "previous_basis" in recv["detail"]
    assert float(cards["payables"]["previous_value"]) == 0
    assert cards["production"]["value"] is None and cards["production"]["detail"]["open_orders"] == 0


async def test_a_gst_return_is_overdue_until_someone_marks_it_filed(ctx):
    from datetime import datetime, timezone

    from app.models.core import Company
    from app.services import dashboard as dashboard_service
    from app.services.reminders import filing
    from tests.integration.analytics_helpers import tenant_session

    client, company, admin = ctx
    today = date.today()
    set_up = datetime.now(timezone.utc) - timedelta(days=400)
    async with tenant_session(company["id"]) as db:  # a GST-registered company set up over a year ago
        row = await db.get(Company, company["id"])
        row.tax_id, row.creation = "27AAACD1234F1Z5", set_up
        await db.commit()
    late = filing.gst_obligations(today - timedelta(days=dashboard_service.RETURN_LOOKBACK_DAYS),
                                  today - timedelta(days=1), not_before=set_up.date())
    assert late, "the window always holds past GSTR-1 / GSTR-3B due dates"

    dashboard_service.clear_cache()
    card = _cards((await client.get(f"{API}/dashboard", headers=admin)).json())["tax_due"]
    assert card["detail"]["gst_overdue"] == len(late)
    assert card["detail"]["overdue_items"][0]["area"] == "GST"

    newest = max(late, key=lambda o: o.due_on)
    r = await client.post(f"{API}/compliance/filing-marks", headers=admin,
                          json={"obligation_key": newest.key, "filed_on": today.isoformat(), "reference": "ARN-TEST"})
    assert r.status_code == 201, r.text
    dashboard_service.clear_cache()
    card = _cards((await client.get(f"{API}/dashboard", headers=admin)).json())["tax_due"]
    assert card["detail"]["gst_overdue"] == len(late) - 1  # marked filed: no longer chased
    assert newest.key not in {i["obligation_key"] for i in card["detail"]["overdue_items"]}


async def test_a_company_without_a_gstin_is_not_shown_gst_dates(ctx):
    client, _company, admin = ctx
    from app.services import dashboard as dashboard_service

    dashboard_service.clear_cache()
    card = _cards((await client.get(f"{API}/dashboard", headers=admin)).json())["tax_due"]
    assert card["detail"]["gst_overdue"] == 0
    assert all(i["area"] != "GST" for i in card["detail"]["overdue_items"])
    assert card["detail"]["next_due"] is None or card["detail"]["next_due"]["area"] != "GST"


async def test_compare_is_off_by_default(ctx):
    client, _company, admin = ctx
    body = (await client.get(f"{API}/dashboard", params={"period": "today"}, headers=admin)).json()
    assert body["compare"] is False
    assert all(c["previous_value"] is None and c["change_pct"] is None for c in body["cards"])
    assert (await client.get(f"{API}/dashboard", params={"period": "week"}, headers=admin)).status_code == 422


async def test_a_limited_role_gets_only_its_cards(ctx):
    client, company, _admin = ctx
    await _user_who_may_read(company["id"], "seller@test.io", ["Sales Invoice"])
    await _user_who_may_read(company["id"], "nobody@test.io", [])
    seller = await _login(client, "seller@test.io", company["id"])
    assert set(_cards((await client.get(f"{API}/dashboard", headers=seller)).json())) == {"sales", "receivables"}
    nobody = await _login(client, "nobody@test.io", company["id"])
    assert (await client.get(f"{API}/dashboard", headers=nobody)).json()["cards"] == []


async def test_cards_are_cached_for_a_minute_and_a_cached_card_is_not_shared_across_permissions(ctx):
    client, company, admin = ctx
    first = (await client.get(f"{API}/dashboard", headers=admin)).json()
    second = (await client.get(f"{API}/dashboard", headers=admin)).json()
    assert first["as_of"] == second["as_of"]  # served from the cache, so same refresh time
    await _user_who_may_read(company["id"], "buyer@test.io", ["Purchase Invoice"])
    buyer = await _login(client, "buyer@test.io", company["id"])
    assert set(_cards((await client.get(f"{API}/dashboard", headers=buyer)).json())) == {"purchases", "payables"}


async def _a_firm_with_one_overdue_client_item(client, company, admin):
    from app.models.practice import PracticeClient, PracticeProfile
    from app.models.secretarial.compliance import SecretarialComplianceItem
    from tests.integration.analytics_helpers import tenant_session

    assert (await client.post(f"{API}/secretarial/bootstrap", headers=admin)).status_code == 200
    entity_id = (await client.get(f"{API}/secretarial/entities", headers=admin)).json()["items"][0]["id"]
    today = date.today()
    async with tenant_session(company["id"]) as db:
        db.add(PracticeProfile(company_id=company["id"], kind="ca_cs", display_name="Test Firm"))
        db.add(PracticeClient(company_id=company["id"], client_name="Acme Client Ltd", relationship="managed",
                              secretarial_entity_id=entity_id))
        db.add(SecretarialComplianceItem(
            company_id=company["id"], entity_id=entity_id, rule_code="TEST-1", title="Annual return (test)",
            fy="2025-26", due_on=today - timedelta(days=3), status="overdue"))
        db.add(SecretarialComplianceItem(
            company_id=company["id"], entity_id=entity_id, rule_code="TEST-2", title="Closed one",
            fy="2025-26", due_on=today - timedelta(days=2), status="filed"))
        await db.commit()


async def test_a_practice_sees_the_next_due_dates_across_its_clients(ctx):
    client, company, admin = ctx
    await _a_firm_with_one_overdue_client_item(client, company, admin)
    cards = _cards((await client.get(f"{API}/dashboard", headers=admin)).json())
    card = cards["practice_due"]
    assert card["format"] == "count" and float(card["value"]) == 1  # the filed item is not chased
    assert card["detail"]["overdue"] == 1 and card["detail"]["clients_without_access"] == 0
    row = card["detail"]["next_due"][0]
    assert (row["client_name"], row["obligation"], row["status"], row["days_left"]) == (
        "Acme Client Ltd", "Annual return (test)", "Overdue", -3)


async def test_a_practice_person_without_read_on_the_clients_records_sees_none_of_them(ctx):
    client, company, admin = ctx
    await _a_firm_with_one_overdue_client_item(client, company, admin)
    await _user_who_may_read(company["id"], "staff@test.io", ["Practice Client"])
    staff = await _login(client, "staff@test.io", company["id"])
    # Staff see only the clients they are assigned to; with none assigned there is nothing to check.
    assert _cards((await client.get(f"{API}/dashboard", headers=staff)).json())["practice_due"]["detail"]["clients_checked"] == 0

    from sqlalchemy import select

    from app.models.core import User
    from app.models.practice import PracticeClient, PracticeClientMember
    from tests.integration.analytics_helpers import tenant_session

    async with tenant_session(company["id"]) as db:
        user_id = await db.scalar(select(User.id).where(User.email == "staff@test.io"))
        client_id = await db.scalar(select(PracticeClient.id).where(PracticeClient.company_id == company["id"]))
        db.add(PracticeClientMember(company_id=company["id"], practice_client_id=client_id, user_id=user_id, access_level="view"))
        await db.commit()
    from app.services import dashboard as dashboard_service

    dashboard_service.clear_cache()
    card = _cards((await client.get(f"{API}/dashboard", headers=staff)).json())["practice_due"]
    assert float(card["value"]) == 0 and card["detail"]["next_due"] == []
    assert card["detail"]["clients_without_access"] == 1  # told so, rather than shown a false all-clear
