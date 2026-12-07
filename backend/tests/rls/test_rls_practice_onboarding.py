"""CA/CS client onboarding POC end to end, under real RLS (docs/CA_CS_CLIENT_ONBOARDING_PLAN.md §11).

The actor is a firm administrator — a company-scoped System Manager of the firm, *not* the
platform admin — because that is what a real CA or CS gets. What has to hold:

* adding a client creates its books company (a separate tenant the firm user can open) and
  a managed secretarial entity in the firm's tenant, linked by one practice client;
* the checklist's probes read the client's tenant through their own scoped session, while
  the answers and tie-outs live in the firm's tenant;
* another firm sees none of it.
"""

import base64

import pytest
from sqlalchemy import select

from tests.rls.conftest import PW

pytestmark = pytest.mark.asyncio


async def _login(client, email, company_id=None):
    body = {"email": email, "password": PW}
    if company_id:
        body["company_id"] = company_id
    resp = await client.post("/api/v1/auth/login", json=body)
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


async def _firm_admin(client, admin, company_id, email):
    resp = await client.post(
        "/api/v1/users",
        json={"email": email, "first_name": "Partner", "password": PW,
              "default_company_id": company_id, "roles": ["System Manager"]},
        headers=admin,
    )
    assert resp.status_code == 201, resp.text
    return await _login(client, email)


@pytest.fixture()
async def firm(ctx):
    client, company, admin = ctx
    return client, company, admin, await _firm_admin(client, admin, company["id"], "partner@firm.in")


async def _add(client, headers, **overrides):
    body = {"client_name": "Sharma Traders Pvt Ltd", "constitution": "company",
            "gstin": "27ABCDE1234F1Z5", "cin": "U51909MH2015PTC123456",
            "services": ["books", "gst", "itr", "secretarial"], **overrides}
    return await client.post("/api/v1/practice/clients", json=body, headers=headers)


async def _a_leaf_account_name(company_id: str) -> str:
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from app.core.database import set_company_context
    from app.models.accounts import Account
    from tests.rls.conftest import OWNER_URL

    engine = create_async_engine(OWNER_URL)
    try:
        async with async_sessionmaker(engine)() as db:
            # FORCE ROW LEVEL SECURITY applies to the owner role too: scope the session.
            await set_company_context(db, company_id)
            name = await db.scalar(
                select(Account.account_name).where(
                    Account.company_id == company_id, Account.is_group.is_(False)
                ).order_by(Account.account_name).limit(1)
            )
            assert name, "client books have no ledgers"
            return name
    finally:
        await engine.dispose()


async def test_firm_setup_turns_on_secretarial_practice(firm):
    client, _company, _admin, partner = firm
    resp = await client.put("/api/v1/practice/firm", json={"firm_type": "both"}, headers=partner)
    assert resp.status_code == 200, resp.text
    assert resp.json()["configured"] is True
    flags = await client.get("/api/v1/settings/module-flags", headers=partner)
    assert flags.json()["secretarial"] is True


async def test_onboard_a_client_end_to_end(firm):
    client, company, _admin, partner = firm
    await client.put("/api/v1/practice/firm", json={"firm_type": "both"}, headers=partner)

    resp = await _add(client, partner)
    assert resp.status_code == 201, resp.text
    pc = resp.json()
    assert pc["books_company_id"] and pc["secretarial_entity_id"]

    # The partner can open the client's books (a separate tenant).
    switched = await client.post(
        "/api/v1/auth/switch-company", json={"company_id": pc["books_company_id"]}, headers=partner
    )
    assert switched.status_code == 200, switched.text

    # Checklist: the probes see the new company from the firm's request.
    resp = await client.get(f"/api/v1/practice/clients/{pc['id']}/checklist", headers=partner)
    assert resp.status_code == 200, resp.text
    items = {i["key"]: i for i in resp.json()["items"]}
    assert items["books_company"]["status"] == "done"
    assert items["coa_ready"]["status"] == "done", items["coa_ready"]
    assert items["gstin_set"]["status"] == "done"
    assert items["cs_entity"]["status"] == "done"
    assert items["import_done"]["status"] == "todo"
    assert items["print_settings"]["status"] == "pending"
    assert "tds_26q" not in items  # TDS not in scope for this client
    done_before = resp.json()["done"]

    # A manual answer counts; an automatic item cannot be answered by hand.
    resp = await client.put(
        f"/api/v1/practice/clients/{pc['id']}/checklist/print_settings",
        json={"status": "pass", "note": "Logo and bank details print correctly"}, headers=partner,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["done"] == done_before + 1
    resp = await client.put(
        f"/api/v1/practice/clients/{pc['id']}/checklist/coa_ready", json={"status": "pass"}, headers=partner
    )
    assert resp.status_code == 422, resp.text

    # Progress snapshot shows on the list.
    listing = (await client.get("/api/v1/practice/clients", headers=partner)).json()
    assert listing[0]["progress_done"] == done_before + 1

    # Tie-out: one ledger that exists (zero balance both sides), one that does not.
    ledger = await _a_leaf_account_name(pc["books_company_id"])
    csv = f'Particulars,Debit,Credit\n"{ledger}",0,0\nMystery Suspense,500,\n'
    resp = await client.post(
        f"/api/v1/practice/clients/{pc['id']}/tie-outs",
        json={"as_of_date": "2026-03-31", "file_name": "tb.csv",
              "content_base64": base64.b64encode(csv.encode()).decode()},
        headers=partner,
    )
    assert resp.status_code == 201, resp.text
    summary = resp.json()["summary"]
    assert summary["matched"] == 1 and summary["only_in_source"] == 1, summary

    items = {i["key"]: i for i in
             (await client.get(f"/api/v1/practice/clients/{pc['id']}/checklist", headers=partner)).json()["items"]}
    assert items["tie_out"]["status"] == "todo" and "do not tie out" in items["tie_out"]["detail"]


async def test_scope_rules(firm):
    client, _company, _admin, partner = firm
    resp = await _add(client, partner, client_name="Ramesh Kumar", constitution="individual",
                      services=["books", "secretarial"])
    assert resp.status_code == 422 and "companies and LLPs" in resp.text
    resp = await _add(client, partner, client_name="Gupta & Sons", constitution="partnership",
                      services=["books", "itr"])
    assert resp.status_code == 422 and "ITR-6" in resp.text
    resp = await _add(client, partner, client_name="Books Only Prop", constitution="proprietorship",
                      services=["books", "gst"], cin=None)
    assert resp.status_code == 201, resp.text
    assert resp.json()["secretarial_entity_id"] is None
    assert (await _add(client, partner, client_name="Books Only Prop", constitution="proprietorship",
                       services=["books"], cin=None)).status_code == 409


async def test_another_firm_sees_nothing(firm):
    client, _company, admin, partner = firm
    pc = (await _add(client, partner, services=["books"], cin=None)).json()

    other = await client.post(
        "/api/v1/companies",
        json={"company_name": "Other Firm LLP", "abbr": "OTHF", "default_currency": "INR", "country_code": "IN"},
        headers=admin,
    )
    rival = await _firm_admin(client, admin, other.json()["id"], "partner@rival.in")

    assert (await client.get("/api/v1/practice/clients", headers=rival)).json() == []
    assert (await client.get(f"/api/v1/practice/clients/{pc['id']}", headers=rival)).status_code == 404
    assert (await client.get(f"/api/v1/practice/clients/{pc['id']}/checklist", headers=rival)).status_code == 404
    switched = await client.post(
        "/api/v1/auth/switch-company", json={"company_id": pc["books_company_id"]}, headers=rival
    )
    assert switched.status_code in (401, 403), switched.text
