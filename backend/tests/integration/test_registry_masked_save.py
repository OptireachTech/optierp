"""Integration: saving a master you cannot fully see leaves the hidden fields alone.

GET /registry/{doctype}/{id} masks personal-data fields to null for a role without
``can_read_pii`` (test_field_sensitivity_masking.py), and the master form sends the whole
record back on save. Before the fix the update wrote those nulls: a Sales Manager saving a
customer erased its email, an Accounts Manager saving a bank account erased the account
number, and an address (first line required) could not be saved at all ("A record with these
values already exists"). See docs/RBAC_SIMULATION_2026-12-29.md, F1.

Each test saves exactly what the masked GET returned, as the form does.
"""

import uuid

import pytest

from tests.integration.conftest import PW

pytestmark = pytest.mark.asyncio

API = "/api/v1"


async def _user_with_role(company_id, doctype: str, *, can_read_pii: bool) -> str:
    """A fresh role that may read and write ``doctype``, and a user holding it; returns the email."""
    from app.core.database import async_session_factory
    from app.core.security import hash_password
    from app.models.core import Role, RolePermission, User, UserRole

    role_name = f"{doctype} Editor {'PII' if can_read_pii else 'NoPII'} {uuid.uuid4().hex[:6]}"
    email = f"editor-{uuid.uuid4().hex[:8]}@test.io"
    async with async_session_factory() as db:
        db.add(Role(name=role_name, is_system=False))
        db.add(
            RolePermission(
                role=role_name, doctype=doctype, company_id=None,
                can_read=True, can_write=True, can_read_pii=can_read_pii,
            )
        )
        user = User(email=email, first_name="Editor", hashed_password=hash_password(PW))
        db.add(user)
        await db.flush()
        db.add(UserRole(user_id=user.id, role=role_name, company_id=company_id))
        await db.commit()
    return email


async def _login(client, email: str, company_id) -> dict:
    resp = await client.post(
        f"{API}/auth/login", json={"email": email, "password": PW, "company_id": str(company_id)}
    )
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


async def _contact(client, headers) -> str:
    created = await client.post(
        f"{API}/registry/contact",
        json={"first_name": "Asha", "last_name": "Rao", "email_id": "asha@example.com",
              "mobile_no": "9000000000", "phone": "8000000000", "designation": "CFO"},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    return created.json()["id"]


async def test_saving_a_masked_record_unchanged_keeps_the_hidden_values(ctx):
    client, company, admin = ctx
    contact_id = await _contact(client, admin)
    editor = await _login(client, await _user_with_role(company["id"], "Contact", can_read_pii=False), company["id"])

    seen = (await client.get(f"{API}/registry/contact/{contact_id}", headers=editor)).json()
    assert seen["email_id"] is None and seen["mobile_no"] is None  # masked, as before

    # The form sends back everything it was given, plus the one field the user changed.
    resp = await client.patch(
        f"{API}/registry/contact/{contact_id}", json={**seen, "designation": "Director"}, headers=editor
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["email_id"] is None  # still masked in the reply

    stored = (await client.get(f"{API}/registry/contact/{contact_id}", headers=admin)).json()
    assert stored["designation"] == "Director"
    assert stored["email_id"] == "asha@example.com"
    assert stored["mobile_no"] == "9000000000"
    assert stored["phone"] == "8000000000"


async def test_an_address_with_a_masked_first_line_can_be_saved(ctx):
    client, company, admin = ctx
    created = await client.post(
        f"{API}/registry/address",
        json={"address_title": "Head office", "address_line1": "12 MG Road", "pincode": "560001",
              "city": "Bengaluru"},
        headers=admin,
    )
    assert created.status_code == 201, created.text
    address_id = created.json()["id"]
    editor = await _login(client, await _user_with_role(company["id"], "Address", can_read_pii=False), company["id"])

    seen = (await client.get(f"{API}/registry/address/{address_id}", headers=editor)).json()
    assert seen["address_line1"] is None

    resp = await client.patch(
        f"{API}/registry/address/{address_id}", json={**seen, "city": "Mysuru"}, headers=editor
    )
    assert resp.status_code == 200, resp.text  # was 409: the null broke the NOT NULL first line

    stored = (await client.get(f"{API}/registry/address/{address_id}", headers=admin)).json()
    assert stored["city"] == "Mysuru"
    assert stored["address_line1"] == "12 MG Road"
    assert stored["pincode"] == "560001"


async def test_a_value_typed_without_clearance_is_written_and_blank_keeps_the_old_one(ctx):
    client, company, admin = ctx
    contact_id = await _contact(client, admin)
    editor = await _login(client, await _user_with_role(company["id"], "Contact", can_read_pii=False), company["id"])

    resp = await client.patch(
        f"{API}/registry/contact/{contact_id}",
        json={"email_id": "asha.rao@example.com", "mobile_no": ""},
        headers=editor,
    )
    assert resp.status_code == 200, resp.text

    stored = (await client.get(f"{API}/registry/contact/{contact_id}", headers=admin)).json()
    assert stored["email_id"] == "asha.rao@example.com"  # typed: written, as on create
    assert stored["mobile_no"] == "9000000000"  # blank: "not shown to me", kept


async def test_someone_who_can_see_a_field_can_still_clear_it(ctx):
    client, company, admin = ctx
    contact_id = await _contact(client, admin)
    editor = await _login(client, await _user_with_role(company["id"], "Contact", can_read_pii=True), company["id"])

    seen = (await client.get(f"{API}/registry/contact/{contact_id}", headers=editor)).json()
    assert seen["email_id"] == "asha@example.com"

    resp = await client.patch(
        f"{API}/registry/contact/{contact_id}", json={**seen, "email_id": None}, headers=editor
    )
    assert resp.status_code == 200, resp.text

    stored = (await client.get(f"{API}/registry/contact/{contact_id}", headers=admin)).json()
    assert stored["email_id"] is None
    assert stored["mobile_no"] == "9000000000"
