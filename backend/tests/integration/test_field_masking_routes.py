"""Integration: personal data on the hand-written routes follows the caller's clearance, as on
/registry (app/core/field_masking.py; docs/RBAC_SIMULATION_2026-12-29.md, F2).

* An answer hides personal (``pii``) and KYC (``restricted``) fields from a caller whose role
  lacks ``can_read_pii`` / ``can_read_restricted`` on the doctype the route checks.
* A save that sends those fields back blank (what a form shown them masked does) leaves the
  stored values alone. That relies on FastAPI parsing the JSON body before the permission
  dependency runs and validating it after: the PATCH and PUT tests here fail if that ever changes.
"""

import uuid

import pytest

from tests.integration.conftest import PW

pytestmark = pytest.mark.asyncio

API = "/api/v1"


async def _user(company_id, grants: dict[str, dict[str, bool]]) -> str:
    """A fresh role with ``grants`` ({doctype: {flag: True}}) and a user holding it; returns the email."""
    from app.core.database import async_session_factory
    from app.core.security import hash_password
    from app.models.core import Role, RolePermission, User, UserRole

    role_name = f"Masking {uuid.uuid4().hex[:8]}"
    email = f"masking-{uuid.uuid4().hex[:8]}@test.io"
    async with async_session_factory() as db:
        db.add(Role(name=role_name, is_system=False))
        for doctype, flags in grants.items():
            db.add(RolePermission(role=role_name, doctype=doctype, company_id=None, **flags))
        user = User(email=email, first_name="Masking", hashed_password=hash_password(PW))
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


async def _as(client, company, grants) -> dict:
    return await _login(client, await _user(company["id"], grants), company["id"])


READ = {"can_read": True}
EDIT = {"can_read": True, "can_write": True}


async def test_a_list_hides_customer_emails_without_clearance(ctx):
    client, company, admin = ctx
    created = await client.post(
        f"{API}/customers", json={"customer_name": "Globex", "email_id": "buyer@globex.example"}, headers=admin
    )
    assert created.status_code == 201, created.text

    blind = await _as(client, company, {"Customer": READ})
    cleared = await _as(client, company, {"Customer": {**READ, "can_read_pii": True}})

    rows = (await client.get(f"{API}/customers", headers=blind)).json()["items"]
    assert [r["email_id"] for r in rows if r["customer_name"] == "Globex"] == [None]
    rows = (await client.get(f"{API}/customers", headers=cleared)).json()["items"]
    assert [r["email_id"] for r in rows if r["customer_name"] == "Globex"] == ["buyer@globex.example"]


async def test_a_secretarial_person_shows_each_tier_to_whoever_is_cleared_for_it(ctx):
    client, company, admin = ctx
    created = await client.post(
        f"{API}/secretarial/persons",
        json={"full_name": "Asha Rao", "din": "01234567", "pan": "ABCPR1234K", "email": "asha@example.com",
              "date_of_birth": "1980-04-01"},
        headers=admin,
    )
    assert created.status_code == 201, created.text
    person = created.json()["id"]

    def tiers(body):
        return body["email"], body["pan"], body["din"], body["date_of_birth"]

    blind = await _as(client, company, {"Secretarial Person": READ})
    pii = await _as(client, company, {"Secretarial Person": {**READ, "can_read_pii": True}})
    full = await _as(client, company, {"Secretarial Person": {**READ, "can_read_pii": True,
                                                              "can_read_restricted": True}})
    url = f"{API}/secretarial/persons/{person}"
    assert tiers((await client.get(url, headers=blind)).json()) == (None, None, None, None)
    assert tiers((await client.get(url, headers=pii)).json()) == ("asha@example.com", "ABCPR1234K", None, None)
    assert tiers((await client.get(url, headers=full)).json()) == (
        "asha@example.com", "ABCPR1234K", "01234567", "1980-04-01")


async def test_saving_a_masked_person_keeps_din_pan_and_email(ctx):
    client, company, admin = ctx
    created = await client.post(
        f"{API}/secretarial/persons",
        json={"full_name": "Ravi Iyer", "din": "07654321", "pan": "ABCPI1234L", "email": "ravi@example.com"},
        headers=admin,
    )
    assert created.status_code == 201, created.text
    url = f"{API}/secretarial/persons/{created.json()['id']}"
    editor = await _as(client, company, {"Secretarial Person": EDIT})

    seen = (await client.get(url, headers=editor)).json()
    assert seen["din"] is None and seen["pan"] is None and seen["email"] is None
    sent = {k: seen[k] for k in ("full_name", "din", "pan", "email", "mobile", "occupation")}
    resp = await client.patch(url, json={**sent, "occupation": "Director"}, headers=editor)
    assert resp.status_code == 200, resp.text
    assert resp.json()["din"] is None  # still masked in the reply

    stored = (await client.get(url, headers=admin)).json()
    assert stored["occupation"] == "Director"
    assert (stored["din"], stored["pan"], stored["email"]) == ("07654321", "ABCPI1234L", "ravi@example.com")


async def test_a_typed_value_is_still_saved_without_clearance(ctx):
    client, company, admin = ctx
    created = await client.post(f"{API}/secretarial/persons", json={"full_name": "Meera Das"}, headers=admin)
    assert created.status_code == 201, created.text
    url = f"{API}/secretarial/persons/{created.json()['id']}"
    editor = await _as(client, company, {"Secretarial Person": EDIT})

    resp = await client.patch(url, json={"email": "meera@example.com", "din": ""}, headers=editor)
    assert resp.status_code == 200, resp.text
    stored = (await client.get(url, headers=admin)).json()
    assert stored["email"] == "meera@example.com" and stored["din"] is None


async def _company_assessee_class() -> None:
    """The statutory catalogue row the registration validates the PAN against (seeded on a real
    database by the statutory seed, absent from the test schema)."""
    from sqlalchemy import select

    from app.core.database import async_session_factory
    from app.models import statutory as stat

    async with async_session_factory() as db:
        if await db.scalar(select(stat.AssesseeClass).where(stat.AssesseeClass.code == "Company")) is None:
            db.add(stat.AssesseeClass(code="Company", title="Company", default_itr_form="ITR-6", pan_4th_chars="C"))
            await db.commit()


async def test_saving_the_tax_registration_without_clearance_keeps_the_pan(ctx):
    client, company, admin = ctx
    await _company_assessee_class()
    put = await client.put(
        f"{API}/tax/registrations",
        json={"pan": "AABCM1234F", "assessee_class_code": "Company", "residential_status": "Resident"},
        headers=admin,
    )
    assert put.status_code == 200, put.text

    # Through require_any_permission: Income Tax Computation is the doctype this role holds.
    preparer = await _as(client, company, {"Income Tax Computation": EDIT})
    seen = (await client.get(f"{API}/tax/registrations", headers=preparer)).json()
    assert seen["pan"] is None

    sent = {k: v for k, v in seen.items() if k in {
        "pan", "tan", "cin", "assessee_class_code", "residential_status", "incorporation_date",
        "nature_of_business_codes", "jurisdiction", "default_assessment_year", "itr_efile_provider", "remarks"}}
    resp = await client.put(f"{API}/tax/registrations", json={**sent, "remarks": "checked"}, headers=preparer)
    assert resp.status_code == 200, resp.text

    stored = (await client.get(f"{API}/tax/registrations", headers=admin)).json()
    assert stored["remarks"] == "checked"
    assert stored["pan"] == "AABCM1234F"


# --- answers built as plain dicts (masked_as, masked_in_route) ---------------------------------------


async def _entity(client, admin, name="Masking Pvt Ltd", cin="U29308MH2019PTC654321") -> str:
    resp = await client.post(
        f"{API}/secretarial/entities",
        json={"entity_name": name, "kind": "company", "entity_class": "private", "cin": cin},
        headers=admin,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


async def test_the_kyc_tracker_hides_din_email_and_kyc_from_whoever_is_not_cleared(ctx):
    client, company, admin = ctx
    entity = await _entity(client, admin)
    person = await client.post(
        f"{API}/secretarial/persons",
        json={"full_name": "Priya Sharma", "din": "07123456", "email": "priya@example.com",
              "kyc_status": "verified", "kyc_verified_on": "2026-06-01"},
        headers=admin,
    )
    assert person.status_code == 201, person.text
    seat = await client.post(
        f"{API}/secretarial/appointments",
        json={"entity_id": entity, "person_id": person.json()["id"], "role_type": "director", "appointed_on": "2020-04-01"},
        headers=admin,
    )
    assert seat.status_code == 201, seat.text

    async def fetch(headers):
        resp = await client.get(f"{API}/secretarial/kyc-tracker", headers=headers)
        assert resp.status_code == 200, resp.text
        return [r for r in resp.json() if r["name"] == "Priya Sharma"][0]

    blind = await fetch(await _as(client, company, {"Secretarial Person": READ}))
    assert (blind["din"], blind["email"], blind["kyc_status"], blind["kyc_verified_on"], blind["next_due_basis"]) == (
        None, None, None, None, None)
    assert blind["next_due"] == "2029-06-30"  # the compliance date stays
    pii = await fetch(await _as(client, company, {"Secretarial Person": {**READ, "can_read_pii": True}}))
    assert (pii["email"], pii["din"]) == ("priya@example.com", None)
    full = await fetch(await _as(client, company, {"Secretarial Person": {**READ, "can_read_pii": True,
                                                                         "can_read_restricted": True}}))
    assert (full["din"], full["kyc_status"]) == ("07123456", "verified")
    assert "2026" in full["next_due_basis"]


async def test_the_members_register_follows_the_clearance_on_members_screen_export_and_save(ctx):
    client, company, admin = ctx
    entity = await _entity(client, admin, name="Register Pvt Ltd", cin="U29308MH2019PTC654322")
    created = await client.post(
        f"{API}/secretarial/registers/members",
        json={"entity_id": entity, "member_name": "Asha Rao", "folio_no": "F-1", "shares_held": 100,
              "share_class": "Equity", "pan": "ABCPR1234K", "email": "asha@example.com"},
        headers=admin,
    )
    assert created.status_code in (200, 201), created.text
    row_id = created.json()["id"]

    # The route checks Secretarial Entity; the rows follow the register's own doctype.
    blind = await _as(client, company, {"Secretarial Entity": {**READ, "can_read_pii": True},
                                        "Secretarial Member": EDIT})
    cleared = await _as(client, company, {"Secretarial Entity": READ,
                                          "Secretarial Member": {**READ, "can_read_pii": True}})
    url = f"{API}/secretarial/registers/members"

    rows = (await client.get(url, params={"entity_id": entity}, headers=blind)).json()["items"]
    assert [(r["pan"], r["email"]) for r in rows] == [(None, None)]
    rows = (await client.get(url, params={"entity_id": entity}, headers=cleared)).json()["items"]
    assert [(r["pan"], r["email"]) for r in rows] == [("ABCPR1234K", "asha@example.com")]

    export = await client.get(f"{url}/export", params={"entity_id": entity}, headers=blind)
    assert export.status_code == 200 and "Asha Rao" in export.text
    assert "ABCPR1234K" not in export.text and "asha@example.com" not in export.text
    export = await client.get(f"{url}/export", params={"entity_id": entity}, headers=cleared)
    assert "ABCPR1234K" in export.text

    # Saved back as shown: the blanks leave the stored PAN and email alone.
    shown = (await client.get(url, params={"entity_id": entity}, headers=blind)).json()["items"][0]
    sent = {k: shown[k] for k in ("member_name", "folio_no", "pan", "email")}
    resp = await client.patch(f"{url}/{row_id}", json={**sent, "folio_no": "F-1A"}, headers=blind)
    assert resp.status_code == 200, resp.text
    assert resp.json()["pan"] is None  # still masked in the reply
    stored = (await client.get(url, params={"entity_id": entity}, headers=admin)).json()["items"][0]
    assert (stored["folio_no"], stored["pan"], stored["email"]) == ("F-1A", "ABCPR1234K", "asha@example.com")


async def test_a_client_request_hides_who_it_was_sent_to(ctx):
    client, company, admin = ctx
    entity = await _entity(client, admin, name="Request Pvt Ltd", cin="U29308MH2019PTC654323")
    created = await client.post(
        f"{API}/secretarial/client-requests", json={"entity_id": entity, "title": "Year-end papers", "items": [{"label": "Bank statements"}]},
        headers=admin,
    )
    assert created.status_code == 201, created.text
    request_id = created.json()["id"]
    sent = await client.post(
        f"{API}/secretarial/client-requests/{request_id}/send",
        json={"recipient_email": "owner@client.example", "recipient_name": "Kiran Shah", "send_email": False},
        headers=admin,
    )
    assert sent.status_code == 200, sent.text

    blind = await _as(client, company, {"Secretarial Entity": READ})
    cleared = await _as(client, company, {"Secretarial Entity": {**READ, "can_read_pii": True}})
    one = f"{API}/secretarial/client-requests/{request_id}"
    body = (await client.get(one, headers=blind)).json()
    assert (body["recipient_email"], body["recipient_name"], body["title"]) == (None, None, "Year-end papers")
    listed = (await client.get(f"{API}/secretarial/client-requests", headers=blind)).json()
    assert [r["recipient_email"] for r in listed if r["id"] == request_id] == [None]
    body = (await client.get(one, headers=cleared)).json()
    assert body["recipient_email"] == "owner@client.example"


async def test_the_owner_sees_everything(ctx):
    client, _company, admin = ctx
    await client.post(f"{API}/customers", json={"customer_name": "Initech", "email_id": "ap@initech.example"},
                      headers=admin)
    rows = (await client.get(f"{API}/customers", headers=admin)).json()["items"]
    assert [r["email_id"] for r in rows if r["customer_name"] == "Initech"] == ["ap@initech.example"]
