"""Integration: attachments end to end — Privacy Phase 2
(docs/PRIVACY_IMPLEMENTATION_PLAN.md Phase 2 / DATA_PRIVACY_ARCHITECTURE.md §5).

Full lifecycle against real Postgres + object storage (MinIO locally/CI):
upload -> metadata read -> download (a real presigned URL, actually fetched)
-> delete (asserts the object is actually gone from storage, not just the DB
row). Plus the two new permission actions (view/download/export are separate,
not one flag), tenant isolation over the renamed table, and the two new
rate limits.

Skips without a reachable object store (mirrors test_login_rate_limit.py's
Redis-reachability skip) — fails open with a warning otherwise, so an
assertion here would fail for the wrong reason.
"""

import os
import uuid

import httpx
import pytest
import pytest_asyncio

from tests.integration.conftest import PW

pytestmark = pytest.mark.asyncio

API = "/api/v1"


async def _object_storage_reachable() -> bool:
    try:
        from app.services import storage

        await storage.ensure_bucket()
        return True
    except Exception:  # noqa: BLE001
        return False


@pytest_asyncio.fixture()
async def _bucket_ready():
    if not await _object_storage_reachable():
        pytest.skip("Object storage not reachable — see docker compose up minio")


@pytest_asyncio.fixture()
async def _rate_limiting_enabled():
    from app.core.config import get_settings

    original = os.environ.get("AUTH_RATE_LIMIT_ENABLED")
    os.environ["AUTH_RATE_LIMIT_ENABLED"] = "true"
    get_settings.cache_clear()
    try:
        yield
    finally:
        if original is None:
            os.environ.pop("AUTH_RATE_LIMIT_ENABLED", None)
        else:
            os.environ["AUTH_RATE_LIMIT_ENABLED"] = original
        get_settings.cache_clear()


async def _create_role_and_user(
    company_id, *, role_name: str, can_read: bool = True, can_download: bool = False,
    can_export: bool = False, email: str,
):
    from app.core.database import async_session_factory
    from app.core.security import hash_password
    from app.models.core import Role, RolePermission, User, UserRole

    async with async_session_factory() as db:
        db.add(Role(name=role_name, is_system=False))
        db.add(
            RolePermission(
                role=role_name, doctype="Attachment", company_id=None,
                can_read=can_read, can_download=can_download, can_export=can_export,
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


async def _upload(client, headers, *, file_name="minutes.pdf", content=b"board minutes evidence"):
    import base64

    resp = await client.post(
        f"{API}/attachments",
        json={
            "file_name": file_name,
            "content_base64": base64.b64encode(content).decode(),
            "content_type": "application/pdf",
            "category": "board-minutes",
        },
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def test_upload_download_delete_round_trip(ctx, _bucket_ready):
    client, _company, headers = ctx
    content = b"board minutes evidence " + uuid.uuid4().bytes

    created = await _upload(client, headers, content=content)
    assert created["file_name"] == "minutes.pdf"
    assert created["file_size"] == len(content)

    resp = await client.get(f"{API}/attachments/{created['id']}", headers=headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["sha256"] == created["sha256"]

    resp = await client.get(f"{API}/attachments/{created['id']}/download", headers=headers)
    assert resp.status_code == 200, resp.text
    url = resp.json()["url"]
    async with httpx.AsyncClient() as raw:
        fetched = await raw.get(url)
    assert fetched.status_code == 200
    assert fetched.content == content

    resp = await client.delete(f"{API}/attachments/{created['id']}", headers=headers)
    assert resp.status_code == 200, resp.text

    resp = await client.get(f"{API}/attachments/{created['id']}", headers=headers)
    assert resp.status_code == 404

    # The object is actually gone from storage, not just the DB row.
    async with httpx.AsyncClient() as raw:
        fetched_after_delete = await raw.get(url)
    assert fetched_after_delete.status_code == 404


async def test_role_without_can_download_is_blocked_from_bytes_not_metadata(ctx, _bucket_ready):
    client, company, headers = ctx
    created = await _upload(client, headers)

    email = f"no-download-{uuid.uuid4().hex[:8]}@test.io"
    await _create_role_and_user(
        company["id"], role_name=f"Attachment Viewer {uuid.uuid4().hex[:6]}",
        can_read=True, can_download=False, email=email,
    )
    limited_headers = await _login(client, email, company["id"])

    resp = await client.get(f"{API}/attachments/{created['id']}", headers=limited_headers)
    assert resp.status_code == 200, resp.text

    resp = await client.get(f"{API}/attachments/{created['id']}/download", headers=limited_headers)
    assert resp.status_code == 403, resp.text


async def test_role_without_can_export_is_blocked_from_bulk_export(ctx, _bucket_ready):
    client, company, headers = ctx
    await _upload(client, headers)

    email = f"no-export-{uuid.uuid4().hex[:8]}@test.io"
    await _create_role_and_user(
        company["id"], role_name=f"Attachment Viewer {uuid.uuid4().hex[:6]}",
        can_read=True, can_export=False, email=email,
    )
    limited_headers = await _login(client, email, company["id"])

    resp = await client.get(f"{API}/attachments/export", headers=limited_headers)
    assert resp.status_code == 403, resp.text


async def test_role_with_can_export_gets_presigned_urls_for_matching_attachments(ctx, _bucket_ready):
    client, company, headers = ctx
    created = await _upload(client, headers, file_name="exportable.pdf")

    email = f"exporter-{uuid.uuid4().hex[:8]}@test.io"
    await _create_role_and_user(
        company["id"], role_name=f"Attachment Exporter {uuid.uuid4().hex[:6]}",
        can_read=True, can_export=True, email=email,
    )
    exporter_headers = await _login(client, email, company["id"])

    resp = await client.get(f"{API}/attachments/export", headers=exporter_headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    match = next(i for i in body["items"] if i["id"] == created["id"])
    async with httpx.AsyncClient() as raw:
        fetched = await raw.get(match["url"])
    assert fetched.status_code == 200


async def test_second_tenant_gets_404_not_another_tenants_attachment(ctx, _bucket_ready):
    client, _company, headers = ctx
    created = await _upload(client, headers)

    resp = await client.post(
        f"{API}/companies",
        json={"company_name": "Other Co", "abbr": "OTHATT", "default_currency": "INR",
              "country_code": "IN"},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    other_company = resp.json()
    resp = await client.post(
        f"{API}/auth/switch-company", json={"company_id": other_company["id"]}, headers=headers
    )
    other_headers = {"Authorization": f"Bearer {resp.json()['access_token']}"}

    resp = await client.get(f"{API}/attachments/{created['id']}", headers=other_headers)
    assert resp.status_code == 404, resp.text


async def test_download_rate_limit_trips_after_configured_attempts(
    ctx, _bucket_ready, _rate_limiting_enabled
):
    from app.core.config import get_settings

    client, _company, headers = ctx
    created = await _upload(client, headers)
    settings = get_settings()

    last_status = None
    for _ in range(settings.attachment_download_rate_limit_attempts + 1):
        resp = await client.get(f"{API}/attachments/{created['id']}/download", headers=headers)
        last_status = resp.status_code
    assert last_status == 429, f"expected the final download to be throttled, got {last_status}"


async def test_export_rate_limit_is_tighter_than_download(ctx, _bucket_ready, _rate_limiting_enabled):
    from app.core.config import get_settings

    client, _company, headers = ctx
    await _upload(client, headers)
    settings = get_settings()
    assert settings.attachment_export_rate_limit_attempts < settings.attachment_download_rate_limit_attempts

    last_status = None
    for _ in range(settings.attachment_export_rate_limit_attempts + 1):
        resp = await client.get(f"{API}/attachments/export", headers=headers)
        last_status = resp.status_code
    assert last_status == 429, f"expected the final export to be throttled, got {last_status}"
