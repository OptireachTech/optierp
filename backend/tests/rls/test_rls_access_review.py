"""Access review export (docs/USER_AND_ACCESS_MANAGEMENT_PLAN.md §19, Phase 5) under real RLS.

An owner downloads one CSV with everyone on the team and every outside advisor: their roles here,
which of those roles the company customised, and their level in each module, from the same rows
the server checks. Only owners and partners may; each download is audited; another company's
people never appear.
"""

import csv
import io

import pytest
from sqlalchemy import select

from tests.rls.test_rls_organisations import API, PW, _h, _signup, app_client  # noqa: F401

pytestmark = pytest.mark.asyncio


async def _member(client, owner, email, profile):
    resp = await client.post(f"{API}/organisation/team", headers=owner, json={
        "first_name": email.split("@")[0].title(), "email": email, "password": PW, "profile": profile})
    assert resp.status_code == 201, resp.text
    return _h(await client.post(f"{API}/auth/login", json={"email": email, "password": PW}))


async def _review(client, headers):
    resp = await client.get(f"{API}/organisation/access-review", headers=headers)
    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"].startswith("text/csv")
    assert "attachment; filename=\"access-review-" in resp.headers["content-disposition"]
    return {row["Email"]: row for row in csv.DictReader(io.StringIO(resp.text.lstrip("﻿")))}


async def test_an_owner_downloads_who_can_do_what(app_client):  # noqa: F811
    client = app_client
    owner, biz = await _signup(client, "business", "Delta Foods LLP", "owner@delta.in", constitution="llp")
    other, _ = await _signup(client, "business", "Echo Traders", "owner@echo.in")
    rep = await _member(client, owner, "rep@delta.in", "sales_executive")
    await _member(client, owner, "store@delta.in", "store_keeper")
    await _member(client, other, "rep@echo.in", "sales_executive")

    # Customise Sales User here, and connect an advisor.
    url = f"{API}/organisation/roles/Sales%20User"
    detail = (await client.get(url, headers=owner)).json()
    grants = {r["doctype"]: r["current"] for r in detail["rows"] if r["current"]}
    grants["Quotation"] = [a for a in grants["Quotation"] if a != "create"]
    assert (await client.put(url, headers=owner, json={"grants": grants})).status_code == 200
    partner, _firm = await _signup(client, "ca", "Fox and Co", "partner@fox.in")
    code = (await client.post(f"{API}/practice/connections", headers=partner, json={"services": ["books"]})).json()["code"]
    assert (await client.post(f"{API}/organisation/advisors/accept", headers=owner, json={"code": code})).status_code == 200

    rows = await _review(client, owner)
    assert set(rows) == {"owner@delta.in", "rep@delta.in", "store@delta.in", "partner@fox.in"}  # never Echo's
    assert rows["owner@delta.in"]["On"] == "Team" and rows["owner@delta.in"]["Sales"] == "Everything"
    # Signing up is not a sign-in; the rep signed in once.
    assert rows["owner@delta.in"]["Last sign-in"] == "Never" and rows["rep@delta.in"]["Last sign-in"].endswith("UTC")

    sales = rows["rep@delta.in"]
    assert sales["Status"] == "Active" and sales["Roles"] == "Sales User"
    assert sales["Customised here"] == "Sales User" and sales["Sales"] == "Enter"
    assert rows["store@delta.in"]["Customised here"] == "" and rows["store@delta.in"]["Inventory"] == "Enter"
    # Every module column says what Team's "what can they do" says for that person.
    from app.services.access_review import LEVEL_WORDS

    team = {m["email"]: m["user_id"] for m in (await client.get(f"{API}/organisation/team", headers=owner)).json()}
    for email in ("rep@delta.in", "store@delta.in"):
        shown = (await client.get(f"{API}/organisation/team/{team[email]}/access", headers=owner)).json()
        assert {m["label"]: LEVEL_WORDS[m["level"]] for m in shown["modules"]} == {
            m["label"]: rows[email][m["label"]] for m in shown["modules"]}, email

    advisor = rows["partner@fox.in"]
    assert advisor["On"] == "Advisor: Fox and Co" and advisor["Status"] == "Active (Full)"
    assert "Delegated CA Bookkeeping" in advisor["Roles"] and advisor["Accounts"] in ("Enter", "Manage")
    assert "Assigned clients" not in sales  # a business has no clients column

    # Owners only; every download is in the audit log.
    assert (await client.get(f"{API}/organisation/access-review", headers=rep)).status_code == 403
    from app.core.database import async_session_factory, set_company_context
    from app.models.core import AuditLog

    async with async_session_factory() as db:
        await set_company_context(db, biz["company_id"])
        logged = (await db.scalars(select(AuditLog).where(
            AuditLog.doctype == "Access Review", AuditLog.company_id == biz["company_id"]))).all()
    assert len(logged) == 1 and logged[0].action == "EXPORT" and logged[0].data_after == {"people": 4}


async def test_a_partner_sees_assigned_clients_and_firm_roles(app_client):  # noqa: F811
    client = app_client
    partner, _firm = await _signup(client, "ca_cs", "Gupta and Co", "partner@gupta.in")
    x = (await client.post(f"{API}/practice/clients", headers=partner, json={
        "client_name": "G Traders", "services": ["books"]})).json()
    article = await _member(client, partner, "article@gupta.in", "article")
    article_id = next(m["user_id"] for m in (await client.get(f"{API}/organisation/team", headers=partner)).json()
                      if m["email"] == "article@gupta.in")
    assert (await client.put(f"{API}/practice/clients/{x['id']}/team", headers=partner, json={
        "members": [{"user_id": article_id, "access_level": "prepare"}]})).status_code == 200

    rows = await _review(client, partner)
    assert rows["article@gupta.in"]["Roles"] == "Practice Article"
    assert rows["article@gupta.in"]["Assigned clients"] == "1"
    assert rows["partner@gupta.in"]["Assigned clients"] == "0"
    assert (await client.get(f"{API}/organisation/access-review", headers=article)).status_code == 403
