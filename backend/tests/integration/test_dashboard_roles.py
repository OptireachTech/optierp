"""Integration: each job gets its own Home (docs/ROLE_DASHBOARD_PLAN.md). Built-in roles with their
default permissions (the seeded matrix), real documents, and the secretarial entity restriction."""

import json
import uuid
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from tests.integration.analytics_helpers import customer, purchase_invoice, sales_invoice, supplier, tenant_session
from tests.integration.conftest import PW
from tests.unit.test_dashboard_cards import EXPECTED

pytestmark = pytest.mark.asyncio

API = "/api/v1"
ROLES_JSON = Path(__file__).resolve().parents[2] / "data" / "seeds" / "roles.json"
# On a company with no secretarial entity and no practice profile these hide (the compliance Home
# keeps "Compliance due" with setup_needed, so it is never blank).
HIDDEN_HERE = {"practice_due", "practice_clients", "meetings", "evidence_pending", "sec_tasks", "sec_approvals",
               "dsc_expiring", "obligations"}


async def _seed_builtin_roles():
    """Every built-in role with its classification and default permissions, as scripts/seed.py does."""
    from sqlalchemy import select

    from app.core.database import async_session_factory
    from app.models.core import Role
    from scripts.seed import seed_permissions

    async with async_session_factory() as db:
        have = {r.name: r for r in (await db.execute(select(Role))).scalars()}
        for row in json.loads(ROLES_JSON.read_text(encoding="utf-8")):
            if row["name"] in have:
                for k in ("kind", "module", "level", "assignable"):
                    setattr(have[row["name"]], k, row[k])
            else:
                db.add(Role(**row))
        await db.flush()
        await seed_permissions(db)
        await db.commit()


async def _member(client, admin, company_id, email, roles):
    r = await client.post(f"{API}/users", json={"email": email, "first_name": email.split("@")[0], "password": PW,
                                                 "default_company_id": company_id, "roles": roles}, headers=admin)
    assert r.status_code == 201, r.text
    login = await client.post(f"{API}/auth/login", json={"email": email, "password": PW, "company_id": company_id})
    assert login.status_code == 200, login.text
    return r.json(), {"Authorization": f"Bearer {login.json()['access_token']}"}


async def _home(client, headers, **params):
    from app.services.dashboard import clear_cache

    clear_cache()
    r = await client.get(f"{API}/dashboard", params=params, headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert not [c["key"] for c in body["cards"] if c["detail"].get("unavailable")], "every card must compute"
    assert [s["key"] for s in body["sections"]] == list(dict.fromkeys(c["section"] for c in body["cards"]))
    return body


def _cards(body):
    return {c["key"]: c for c in body["cards"]}


async def test_every_builtin_role_gets_a_working_home_of_its_own(ctx):
    client, company, admin = ctx
    await _seed_builtin_roles()
    today = date.today()
    cust = await customer(client, admin, "Role Home Customer")
    await sales_invoice(client, admin, cust["id"], today.isoformat(), 1000)
    sup = await supplier(client, admin, "Role Home Supplier")
    await purchase_invoice(client, admin, sup["id"], today.isoformat(), 300)

    for i, (role, (persona, cards)) in enumerate(sorted(EXPECTED.items())):
        _, headers = await _member(client, admin, company["id"], f"role{i}@home.example.com", [role])
        body = await _home(client, headers)
        expected = _by_section([k for k in cards if k not in HIDDEN_HERE or (k == "obligations" and persona == "compliance")])
        assert [c["key"] for c in body["cards"]] == expected, role
        assert body["persona"]["key"] == persona and body["persona"]["roles"] == [role], role
        assert body["cards"], f"{role} must never get a blank Home"
        if persona == "compliance":
            ob = _cards(body)["obligations"]
            assert ob["detail"]["setup_needed"] is True and "No company or LLP" in ob["summary"]
    # One-role presets carry their Team name for the app to show.
    _, headers = await _member(client, admin, company["id"], "keeper@home.example.com", ["Stock User"])
    who = (await _home(client, headers))["persona"]
    assert (who["profile"], who["profile_label"]) == ("store_keeper", "Store keeper")


def _by_section(keys: list[str]) -> list[str]:
    """The server's order: the persona's cards, grouped by section in order of first appearance."""
    from app.services.dashboard import CARDS

    section = {d.key: d.section for d in CARDS}
    first: list[str] = []
    for k in keys:
        if section[k] not in first:
            first.append(section[k])
    return sorted(keys, key=lambda k: first.index(section[k]))


async def _warehouse_and_items(client, admin):
    r = await client.post(f"{API}/warehouses", json={"warehouse_name": "Main Store"}, headers=admin)
    assert r.status_code == 201, r.text
    wh = r.json()
    items = {}
    for code in ("BOLT-ORDERED", "NUT-RESERVED"):
        r = await client.post(f"{API}/items", json={"item_code": code, "item_name": code.title(), "standard_rate": "50",
                                                    "valuation_rate": "20", "default_warehouse_id": wh["id"]}, headers=admin)
        assert r.status_code == 201, r.text
        items[code] = r.json()
    return wh, items


async def _submit(client, admin, path, payload):
    r = await client.post(f"{API}/{path}", json=payload, headers=admin)
    assert r.status_code == 201, r.text
    doc = r.json()
    s = await client.post(f"{API}/{path}/{doc['id']}/submit", headers=admin)
    assert s.status_code == 200, s.text
    return s.json()


async def test_a_store_keeper_sees_goods_in_and_out_but_no_order_details(ctx):
    client, company, admin = ctx
    await _seed_builtin_roles()
    today = date.today().isoformat()
    wh, items = await _warehouse_and_items(client, admin)
    bolt, nut = items["BOLT-ORDERED"], items["NUT-RESERVED"]
    await _submit(client, admin, "stock-entries", {
        "purpose": "Material Receipt", "posting_date": today, "to_warehouse_id": wh["id"],
        "items": [{"item_id": nut["id"], "qty": "2", "basic_rate": "20"}]})
    sup = await supplier(client, admin, "Secret Supplier Pvt Ltd")
    await _submit(client, admin, "purchase-orders", {
        "supplier_id": sup["id"], "posting_date": today, "schedule_date": today,
        "items": [{"item_id": bolt["id"], "qty": "10", "rate": "30", "warehouse_id": wh["id"]}]})
    cust = await customer(client, admin, "Secret Customer Pvt Ltd")
    await _submit(client, admin, "sales-orders", {
        "customer_id": cust["id"], "posting_date": today, "delivery_date": today,
        "items": [{"item_id": nut["id"], "qty": "5", "rate": "50", "warehouse_id": wh["id"]}]})

    _, keeper = await _member(client, admin, company["id"], "keeper@store.example.com", ["Stock User"])
    r_body = await _home(client, keeper, compare="true")
    cards = _cards(r_body)
    assert list(cards) == ["stock_value", "low_stock", "goods_to_receive", "goods_to_dispatch", "material_requests", "drafts"]
    inbound = cards["goods_to_receive"]
    assert float(inbound["value"]) == 1 and inbound["detail"]["items"][0]["item_code"] == "BOLT-ORDERED"
    assert float(inbound["detail"]["items"][0]["qty"]) == 10 and inbound["detail"]["draft_receipts"] == 0
    outbound = cards["goods_to_dispatch"]
    assert float(outbound["value"]) == 1 and outbound["detail"]["short_items"] == 1 and outbound["tone"] == "warning"
    assert outbound["detail"]["items"][0]["short"] is True and float(outbound["detail"]["items"][0]["on_hand"]) == 2
    stock = cards["stock_value"]
    assert float(stock["value"]) == pytest.approx(40) and stock["detail"]["items_in_stock"] == 1
    points = stock["series"]["points"]
    assert stock["series"]["basis"] == "last_12_months" and len(points) == 12
    assert float(points[-1]["value"]) == pytest.approx(40) and points[-1]["month"] == today[:7]
    assert stock["previous_value"] is not None  # compare=true: the value at the previous period's end
    # A store keeper may not read orders: no supplier, customer or order value reaches them.
    raw = json.dumps(r_body)
    assert "Secret Supplier" not in raw and "Secret Customer" not in raw
    assert "purchase_orders" not in cards and "sales_orders" not in cards

    # The buyer, who may read purchase orders, sees the order itself.
    _, buyer = await _member(client, admin, company["id"], "buyer@store.example.com", ["Purchase User"])
    po = _cards(await _home(client, buyer))["purchase_orders"]
    assert float(po["value"]) == 1 and po["detail"]["next_expected"][0]["supplier_name"] == "Secret Supplier Pvt Ltd"
    assert float(po["detail"]["to_receive_value"]) == pytest.approx(300)
    # The seller sees the order to deliver; a report link only where the seller may open it.
    _, seller = await _member(client, admin, company["id"], "seller@store.example.com", ["Sales Manager"])
    so = _cards(await _home(client, seller))["sales_orders"]
    assert float(so["value"]) == 1 and so["report"] == "open-sales-orders"
    assert so["detail"]["next_due"][0]["customer_name"] == "Secret Customer Pvt Ltd"


async def _secretarial_book(company_id, cs_user_id, admin_id):
    """Two companies under secretarial care, with something due, a meeting, a task, a DSC and an approval."""
    from app.models.secretarial import (
        SecretarialApproval,
        SecretarialComplianceItem,
        SecretarialDsc,
        SecretarialEntity,
        SecretarialMeeting,
        SecretarialTask,
    )

    cid, today = uuid.UUID(company_id), date.today()
    fy = f"{today.year if today.month >= 4 else today.year - 1}-{str((today.year if today.month >= 4 else today.year - 1) + 1)[2:]}"
    async with tenant_session(company_id) as db:
        e1 = SecretarialEntity(company_id=cid, entity_name="Alpha Pvt Ltd")
        e2 = SecretarialEntity(company_id=cid, entity_name="Beta Pvt Ltd")
        db.add_all([e1, e2])
        await db.flush()

        def item(entity, code, due, status="upcoming", **kw):
            return SecretarialComplianceItem(company_id=cid, entity_id=entity.id, rule_code=code, title=code, fy=fy,
                                             due_on=due, status=status, **kw)

        db.add_all([
            item(e1, "MGT-7", today - timedelta(days=5), "overdue"),
            item(e1, "DIR-3 KYC", today + timedelta(days=3), "due"),
            item(e2, "AOC-4", today - timedelta(days=2), "overdue"),
            item(e1, "ADT-1", today - timedelta(days=10), "filed", filed_on=today - timedelta(days=10)),
        ])
        when = datetime.combine(today + timedelta(days=10), time(11), tzinfo=ZoneInfo("Asia/Kolkata"))
        db.add(SecretarialMeeting(company_id=cid, entity_id=e1.id, meeting_type="board", fy=fy, scheduled_at=when,
                                  status="scheduled", notice_due_on=today - timedelta(days=1)))
        db.add(SecretarialTask(company_id=cid, entity_id=e1.id, title="File MGT-7", status="open",
                               assigned_to_user_id=uuid.UUID(cs_user_id), due_on=today - timedelta(days=1)))
        db.add(SecretarialDsc(company_id=cid, entity_id=e1.id, holder_name="A. Director", status="active",
                              expires_on=today - timedelta(days=1)))
        db.add(SecretarialApproval(company_id=cid, entity_id=e1.id, action="issue_ctc", doctype="Secretarial Certified True Copy",
                                   document_id=uuid.uuid4(), status="pending", requested_by=uuid.UUID(admin_id)))
        await db.commit()
        return e1.id, e2.id


async def test_a_company_secretary_gets_a_full_home_and_a_restricted_associate_only_their_entities(ctx):
    from app.models.secretarial import UserEntityAccess

    client, company, admin = ctx
    await _seed_builtin_roles()
    me = await client.get(f"{API}/auth/me", headers=admin)
    cs, cs_headers = await _member(client, admin, company["id"], "cs@sec.example.com", ["Company Secretary"])
    assoc, _ = await _member(client, admin, company["id"], "assoc@sec.example.com", ["CS Associate"])
    _, e2 = await _secretarial_book(company["id"], cs["id"], me.json()["id"])

    body = await _home(client, cs_headers)
    cards = _cards(body)
    assert body["persona"]["key"] == "compliance" and body["persona"]["profile"] == "company_secretary"
    assert list(cards) == ["obligations", "meetings", "evidence_pending", "sec_tasks", "sec_approvals", "dsc_expiring"]
    ob = cards["obligations"]
    assert float(ob["value"]) == 3 and ob["detail"]["overdue"] == 2 and ob["detail"]["due_within_7_days"] == 1
    assert ob["tone"] == "critical" and ob["series"]["basis"] == "next_12_months" and len(ob["series"]["points"]) == 12
    assert ob["detail"]["next_items"][0]["obligation"] == "MGT-7" and ob["detail"]["next_items"][0]["status"] == "Overdue"
    meet = cards["meetings"]
    assert float(meet["value"]) == 1 and meet["detail"]["notices_overdue"] == 1 and meet["tone"] == "critical"
    assert meet["detail"]["next"][0]["entity_name"] == "Alpha Pvt Ltd"
    assert cards["evidence_pending"]["detail"]["done_without_evidence"] == 1
    tasks = cards["sec_tasks"]
    assert float(tasks["value"]) == 1 and tasks["detail"]["mine_overdue"] == 1 and tasks["tone"] == "critical"
    appr = cards["sec_approvals"]
    assert float(appr["value"]) == 1 and appr["detail"]["awaiting_my_decision"] == 1  # the CS may decide
    dsc = cards["dsc_expiring"]
    assert dsc["detail"]["expired"] == 1 and dsc["tone"] == "critical"

    # An associate confined to Beta counts only Beta, and cannot decide approvals.
    async with tenant_session(company["id"]) as db:
        db.add(UserEntityAccess(company_id=uuid.UUID(company["id"]), user_id=uuid.UUID(assoc["id"]), entity_id=e2,
                                source="manual"))
        await db.commit()
    login = await client.post(f"{API}/auth/login", json={"email": "assoc@sec.example.com", "password": PW, "company_id": company["id"]})
    a_cards = _cards(await _home(client, {"Authorization": f"Bearer {login.json()['access_token']}"}))
    assert float(a_cards["obligations"]["value"]) == 1 and a_cards["obligations"]["detail"]["overdue"] == 1
    assert float(a_cards["meetings"]["value"]) == 0 and a_cards["dsc_expiring"]["detail"]["expired"] == 0
    assert a_cards["sec_approvals"]["detail"]["awaiting_my_decision"] is None
    assert float(a_cards["evidence_pending"]["value"]) == 0

    # The owner's Home includes the compliance headline once there are secretarial records.
    owner = _cards(await _home(client, admin))
    assert {"obligations", "meetings", "sec_approvals"} <= set(owner) and "sec_tasks" not in owner


async def test_persona_switch_view_all_and_own_documents_caching(ctx):
    from app.models.core import MemberDocumentScope
    from app.services import dashboard

    client, company, admin = ctx
    await _seed_builtin_roles()
    owner_home = await _home(client, admin)
    assert owner_home["persona"]["key"] == "owner" and owner_home["persona"]["all"] == ["owner"]
    stock_view = await _home(client, admin, persona="stock")
    assert stock_view["persona"]["key"] == "stock"
    assert [c["key"] for c in stock_view["cards"]] == ["stock_value", "low_stock", "goods_to_receive", "goods_to_dispatch",
                                                       "material_requests", "drafts"]

    keeper, headers = await _member(client, admin, company["id"], "keeper@switch.example.com", ["Stock User"])
    r = await client.get(f"{API}/dashboard", params={"persona": "accounts"}, headers=headers)
    assert r.status_code == 422, r.text
    everything = await _home(client, headers, view="all")
    keys = [c["key"] for c in everything["cards"]]
    # Still grouped by section, the job's own sections first.
    assert everything["view"] == "all" and keys[:4] == ["stock_value", "low_stock", "goods_to_receive", "goods_to_dispatch"]
    assert {c["key"] for c in stock_view["cards"]} <= set(keys)
    assert {"customers", "suppliers"} <= set(keys)  # they may read them, so view=all shows them

    # Someone limited to their own documents gets figures of their own, never a shared cached copy.
    seller, s_headers = await _member(client, admin, company["id"], "own@switch.example.com", ["Sales User"])
    async with tenant_session(company["id"]) as db:
        db.add(MemberDocumentScope(company_id=uuid.UUID(company["id"]), user_id=uuid.UUID(seller["id"]), area="selling"))
        await db.commit()
    dashboard.clear_cache()
    assert (await client.get(f"{API}/dashboard", headers=admin)).status_code == 200
    assert (await client.get(f"{API}/dashboard", headers=s_headers)).status_code == 200
    sales_keys = [k for k in dashboard._cache if len(k) > 4 and k[4] == "sales"]
    assert any(uuid.UUID(seller["id"]) in k for k in sales_keys) and any(len(k) == 5 for k in sales_keys)
