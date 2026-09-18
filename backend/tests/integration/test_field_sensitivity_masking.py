"""Integration: field-level RBAC actually masks Tier-2 data over the real API
(Privacy Phase 1 — see docs/PRIVACY_IMPLEMENTATION_PLAN.md §2, Phase 1).

The unit guards (test_sensitivity_coverage.py, test_audit_redaction.py) prove the
tagging and the audit-log redaction; this proves the other half — that a role
without ``can_read_pii`` genuinely gets ``null`` back for a Tier-2 field over
GET /registry/{doctype}, not just that the plumbing compiles. Uses Contact
(email_id/mobile_no/phone are all tagged "pii" — see app/registry/descriptors.py)
since it's registry-served and needs no RLS/CREATE POLICY SQL the create_all-based
test schema doesn't apply (this is pure application-layer masking).
"""

import uuid

import pytest

from tests.integration.conftest import PW

pytestmark = pytest.mark.asyncio

API = "/api/v1"


async def _create_role_and_user(company_id, *, role_name: str, can_read_pii: bool, email: str):
    from app.core.database import async_session_factory
    from app.core.security import hash_password
    from app.models.core import Role, RolePermission, User, UserRole

    async with async_session_factory() as db:
        db.add(Role(name=role_name, is_system=False))
        db.add(
            RolePermission(
                role=role_name, doctype="Contact", company_id=None,
                can_read=True, can_read_pii=can_read_pii,
            )
        )
        user = User(email=email, first_name="Viewer", hashed_password=hash_password(PW))
        db.add(user)
        await db.flush()
        db.add(UserRole(user_id=user.id, role=role_name, company_id=company_id))
        await db.commit()
    return user


async def _login(client, email: str, company_id) -> dict:
    resp = await client.post(
        f"{API}/auth/login", json={"email": email, "password": PW, "company_id": str(company_id)}
    )
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


async def test_role_without_can_read_pii_gets_masked_fields(ctx):
    client, company, headers = ctx

    created = await client.post(
        f"{API}/registry/contact",
        json={"first_name": "Asha", "last_name": "Rao", "email_id": "asha@example.com",
              "mobile_no": "9000000000", "phone": "8000000000", "designation": "CFO"},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    contact_id = created.json()["id"]

    # Sanity: the admin (System Manager -> superuser -> full clearance) sees it all.
    assert created.json()["email_id"] == "asha@example.com"

    no_pii_email = f"no-pii-{uuid.uuid4().hex[:8]}@test.io"
    await _create_role_and_user(
        company["id"], role_name=f"Contact Viewer NoPII {uuid.uuid4().hex[:6]}",
        can_read_pii=False, email=no_pii_email,
    )
    no_pii_headers = await _login(client, no_pii_email, company["id"])

    resp = await client.get(f"{API}/registry/contact/{contact_id}", headers=no_pii_headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["email_id"] is None
    assert body["mobile_no"] is None
    assert body["phone"] is None
    # Tier-1 fields are unaffected — masking is per-field, not per-doctype.
    assert body["first_name"] == "Asha"
    assert body["designation"] == "CFO"

    resp = await client.get(f"{API}/registry/contact", headers=no_pii_headers)
    assert resp.status_code == 200, resp.text
    listed = next(r for r in resp.json()["items"] if r["id"] == contact_id)
    assert listed["email_id"] is None
    assert listed["first_name"] == "Asha"


async def test_role_with_can_read_pii_sees_the_real_values(ctx):
    client, company, headers = ctx

    created = await client.post(
        f"{API}/registry/contact",
        json={"first_name": "Vikram", "email_id": "vikram@example.com", "mobile_no": "9111111111"},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    contact_id = created.json()["id"]

    with_pii_email = f"with-pii-{uuid.uuid4().hex[:8]}@test.io"
    await _create_role_and_user(
        company["id"], role_name=f"Contact Viewer PII {uuid.uuid4().hex[:6]}",
        can_read_pii=True, email=with_pii_email,
    )
    with_pii_headers = await _login(client, with_pii_email, company["id"])

    resp = await client.get(f"{API}/registry/contact/{contact_id}", headers=with_pii_headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["email_id"] == "vikram@example.com"
    assert body["mobile_no"] == "9111111111"
