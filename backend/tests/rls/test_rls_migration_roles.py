"""Everyone who is meant to import a business's data can, and can undo it.

Importing touches more doctypes than any other screen (accounts, parties, items, bank
accounts, statement lines, invoices, payments, journals), and the roles that do it were
added after the importer: a business's accountant (access profile), a CA firm's partner
and assigned staff on a client the firm keeps (``Practice Accountant``), and the same on
a business that connected to the firm (``Delegated CA Bookkeeping``). Each imports the
same workbook and rolls it back, under real RLS, with the result the owner gets.
"""
# ruff: noqa: F811 -- pytest fixtures are imported by name

import asyncio
import base64

import pytest

from tests.rls.test_rls_organisations import API, _add_member, _h, _login, _signup, _switch, app_client  # noqa: F401

pytestmark = pytest.mark.asyncio

IMPORTS = f"{API}/migration/imports"


async def _accountant(client, tag):
    owner, tok = await _signup(client, "business", f"Books {tag} Pvt Ltd", f"owner@{tag}.in", source_system="zoho")
    _, acct = await _add_member(client, owner, f"acct@{tag}.in", "accountant")
    return acct


async def _managed(client, tag, *, staff: bool):
    partner, _ = await _signup(client, "ca", f"{tag} and Co", f"partner@{tag}.in")
    c = (await client.post(f"{API}/practice/clients", headers=partner, json={
        "client_name": f"{tag} Client Pvt Ltd", "services": ["books", "gst"], "source_system": "zoho"})).json()
    if not staff:
        return _h(await _switch(client, partner, c["books_company_id"]))
    staff_id, _ = await _add_member(client, partner, f"staff@{tag}.in", "staff")
    resp = await client.put(f"{API}/practice/clients/{c['id']}/team", headers=partner, json={"user_ids": [staff_id]})
    assert resp.status_code == 200, resp.text
    return _h(await _switch(client, await _login(client, f"staff@{tag}.in"), c["books_company_id"]))


async def _connected(client, tag, *, staff: bool):
    owner, biz = await _signup(client, "business", f"{tag} Retail Pvt Ltd", f"owner@{tag}.in", source_system="zoho")
    partner, _ = await _signup(client, "ca", f"{tag} Advisors", f"partner@{tag}firm.in")
    code = (await client.post(f"{API}/practice/connections", headers=partner,
                              json={"services": ["books", "gst", "tds"]})).json()["code"]
    assert (await client.post(f"{API}/organisation/advisors/accept", headers=owner,
                              json={"code": code})).status_code == 200
    if not staff:
        return _h(await _switch(client, partner, biz["company_id"]))
    connected = next(c for c in (await client.get(f"{API}/practice/clients", headers=partner)).json()
                     if c["relationship"] == "connected")
    staff_id, _ = await _add_member(client, partner, f"staff@{tag}firm.in", "staff")
    resp = await client.put(f"{API}/practice/clients/{connected['id']}/team", headers=partner,
                            json={"user_ids": [staff_id]})
    assert resp.status_code == 200, resp.text
    return _h(await _switch(client, await _login(client, f"staff@{tag}firm.in"), biz["company_id"]))


ROLES = {
    "accountant": lambda c: _accountant(c, "acctrole"),
    "managed_partner": lambda c: _managed(c, "manpartner", staff=False),
    "managed_staff": lambda c: _managed(c, "manstaff", staff=True),
    "connected_partner": lambda c: _connected(c, "conpartner", staff=False),
    "connected_staff": lambda c: _connected(c, "constaff", staff=True),
}


@pytest.mark.parametrize("role", list(ROLES))
async def test_each_role_imports_a_workbook_and_rolls_it_back(app_client, role):
    from app.services.migration import background
    from tests.integration.test_migration_spreadsheet import zoho_backup

    client = app_client
    headers = await ROLES[role](client)
    resp = await client.post(IMPORTS, headers=headers, json={
        "file_name": "zoho-backup.xlsx", "title": "Zoho backup",
        "content_base64": base64.b64encode(zoho_backup()).decode("ascii")})
    assert resp.status_code == 201, resp.text
    iid = resp.json()["id"]
    assert (await client.post(f"{IMPORTS}/{iid}/automap", headers=headers)).status_code == 200
    assert (await client.post(f"{IMPORTS}/{iid}/validate", headers=headers)).status_code == 200
    assert (await client.post(f"{IMPORTS}/{iid}/run", headers=headers)).status_code == 202

    loop = asyncio.get_running_loop()
    deadline = loop.time() + 120
    while (status := (await client.get(f"{IMPORTS}/{iid}/status", headers=headers)).json())["is_running"]:
        assert loop.time() < deadline, status
        await asyncio.sleep(0.25)
    while background.active_run_count():
        await asyncio.sleep(0.05)

    # Parties, a bank account and its statement lines, invoices, a TDS bill, payments
    # and a journal: all of it, with nothing refused for want of a permission.
    assert status["status"] == "Imported", status
    assert status["error_count"] == 0 and status["imported_count"] > 20, status

    rolled = await client.post(f"{IMPORTS}/{iid}/rollback", headers=headers)
    assert rolled.status_code == 200, rolled.text
    assert rolled.json()["failed"] == [] and rolled.json()["cancelled"] > 0
