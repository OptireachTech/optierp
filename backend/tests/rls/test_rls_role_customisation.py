"""Access management, Phase 3 (docs/USER_AND_ACCESS_MANAGEMENT_PLAN.md §6), under real RLS.

An owner customises a built-in role for their company: the copy replaces the default there and
nowhere else; reset brings the default back; the rules (prerequisites, the company, owners only,
which roles) hold; every change is audited; and a release that adds a screen to a default reaches
the copy unless the owner had taken it out.
"""

import pytest
from sqlalchemy import select, text

from tests.rls.test_rls_organisations import API, PW, _h, _signup, app_client  # noqa: F401

pytestmark = pytest.mark.asyncio
ROLE = "Sales User"
URL = f"{API}/organisation/roles/Sales%20User"


async def _member(client, owner, email, profile):
    resp = await client.post(f"{API}/organisation/team", headers=owner, json={
        "first_name": email.split("@")[0], "email": email, "password": PW, "profile": profile})
    assert resp.status_code == 201, resp.text
    return _h(await client.post(f"{API}/auth/login", json={"email": email, "password": PW}))


def _grants(detail) -> dict[str, list[str]]:
    return {r["doctype"]: r["current"] for r in detail["rows"] if r["current"]}


async def test_a_copy_applies_in_its_company_only_and_reset_restores(app_client):  # noqa: F811
    client = app_client
    owner_a, token_a = await _signup(client, "business", "Alpha Sales", "owner@alpha.in")
    owner_b, _ = await _signup(client, "business", "Beta Sales", "owner@beta.in")
    rep_a = await _member(client, owner_a, "rep@alpha.in", "sales_executive")
    rep_b = await _member(client, owner_b, "rep@beta.in", "sales_executive")

    roles = {r["name"]: r for r in (await client.get(f"{API}/organisation/roles", headers=owner_a)).json()}
    assert roles[ROLE]["customised"] is False and roles[ROLE]["holders"] == 1
    assert "System Manager" not in roles and "Practice Staff" not in roles and "Delegated CA Bookkeeping" not in roles

    detail = (await client.get(URL, headers=owner_a)).json()
    grants = _grants(detail)
    assert "create" in grants["Quotation"]
    grants["Quotation"] = [a for a in grants["Quotation"] if a not in ("create", "write", "submit")]
    saved = await client.put(URL, headers=owner_a, json={"grants": grants, "note": "Quotes go through the manager"})
    assert saved.status_code == 200, saved.text
    out = saved.json()
    assert out["customised"] is True and out["note"] == "Quotes go through the manager"
    quote = next(r for r in out["rows"] if r["doctype"] == "Quotation")
    assert quote["differs"] and "create" in quote["default"] and "create" not in quote["current"]

    # Alpha's rep: reads quotations, cannot raise one. Beta's rep is untouched.
    assert (await client.get(f"{API}/quotations", headers=rep_a)).status_code == 200
    assert (await client.post(f"{API}/quotations", headers=rep_a, json={})).status_code == 403
    assert (await client.post(f"{API}/quotations", headers=rep_b, json={})).status_code == 422  # past the gate
    mine = (await client.get(f"{API}/auth/me/access", headers=rep_a)).json()
    assert "create" not in mine["doctypes"]["Quotation"] and "create" in mine["doctypes"]["Sales Order"]
    beta_roles = {r["name"]: r for r in (await client.get(f"{API}/organisation/roles", headers=owner_b)).json()}
    assert beta_roles[ROLE]["customised"] is False

    # Reset: the default is back.
    assert (await client.delete(URL, headers=owner_a)).status_code == 204
    assert (await client.post(f"{API}/quotations", headers=rep_a, json={})).status_code == 422
    assert (await client.get(URL, headers=owner_a)).json()["customised"] is False

    from app.core.database import async_session_factory, set_company_context

    async with async_session_factory() as db:
        await set_company_context(db, token_a["company_id"])
        actions = (await db.execute(text(
            "SELECT action FROM audit_logs WHERE doctype = 'Role Permission' ORDER BY creation"))).scalars().all()
    assert actions == ["UPDATE", "DELETE"]


async def test_the_rules_hold(app_client):  # noqa: F811
    client = app_client
    owner, _ = await _signup(client, "business", "Rule Traders", "owner@rule.in")
    rep = await _member(client, owner, "rep@rule.in", "sales_executive")
    grants = _grants((await client.get(URL, headers=owner)).json())

    no_customer = {d: a for d, a in grants.items() if d != "Customer"}
    resp = await client.put(URL, headers=owner, json={"grants": no_customer})
    assert resp.status_code == 422 and "needs read on Customer" in resp.text
    no_company = {d: a for d, a in grants.items() if d != "Company"}
    assert "Every role reads Company" in (await client.put(URL, headers=owner, json={"grants": no_company})).text
    admin = {**grants, "User": ["read"]}
    assert "owners only" in (await client.put(URL, headers=owner, json={"grants": admin})).text

    for name in ("System Manager", "Practice Staff", "Delegated CA Bookkeeping", "Practice Accountant", "Employee"):
        resp = await client.get(f"{API}/organisation/roles/{name}", headers=owner)
        assert resp.status_code == 422 and "cannot be customised" in resp.text, name

    assert (await client.get(URL, headers=rep)).status_code == 403
    assert (await client.put(URL, headers=rep, json={"grants": grants})).status_code == 403


async def test_a_release_reaches_the_copy_but_not_what_the_owner_took_out(app_client):  # noqa: F811
    client = app_client
    owner, token = await _signup(client, "business", "Sync Stores", "owner@sync.in")
    grants = _grants((await client.get(f"{API}/organisation/roles/Viewer", headers=owner)).json())
    del grants["Budget"]  # the owner takes Budget out on purpose
    assert (await client.put(f"{API}/organisation/roles/Viewer", headers=owner, json={"grants": grants})).status_code == 200

    from app.core.database import async_session_factory, set_company_context
    from app.models.core import CompanyRoleCustomisation
    from app.services.role_customisation import sync_company

    company_id = token["company_id"]
    async with async_session_factory() as db:
        await set_company_context(db, company_id)
        # Pretend the copy was made before a release that added Asset Category to the default.
        custom = await db.scalar(select(CompanyRoleCustomisation).where(CompanyRoleCustomisation.role == "Viewer"))
        custom.seen_doctypes = [d for d in custom.seen_doctypes if d != "Asset Category"]
        await db.execute(text("DELETE FROM role_permissions WHERE role = 'Viewer' AND doctype = 'Asset Category' "
                              "AND company_id = :c"), {"c": company_id})
        await db.commit()
        await set_company_context(db, company_id)
        results = await sync_company(db, company_id)
        await db.commit()
    assert [(r.role, r.added) for r in results] == [("Viewer", ["Asset Category"])]

    detail = (await client.get(f"{API}/organisation/roles/Viewer", headers=owner)).json()
    rows = {r["doctype"]: r for r in detail["rows"]}
    assert rows["Asset Category"]["new"] and rows["Asset Category"]["current"] == ["read", "report"]
    assert rows["Budget"]["current"] == []  # still out
    assert detail["new_count"] == 1
