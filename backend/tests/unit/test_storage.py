"""Object-storage unit tests — Privacy Phase 2 (app/services/storage.py).

Uses pytest-aioboto3's ``moto_patch_session`` fixture: a real local
``moto_server`` process (S3-API-compatible), not moto's in-process
``mock_aws`` decorator — the latter has a known, currently-unresolved
incompatibility with aiobotocore's async response handling
(github.com/getmoto/moto/issues/8694, "object bytes can't be used in
'await' expression"), reproduced when this test was first written. Routing
through a real local HTTP server sidesteps that entirely: ``aioboto3.Session``
is patched process-wide to point at it, so ``app/services/storage.py``'s own
``aioboto3.Session()`` calls need no changes and no awareness of being tested.
No live MinIO/external network needed either way.
"""

import os

import aioboto3
import pytest


def test_attachment_key_bakes_in_tenant_isolation():
    from app.services.storage import attachment_key

    key = attachment_key("company-1", "attachment-1", "minutes.pdf")
    assert key == "company-1/attachment-1/minutes.pdf"
    # A different company never shares a prefix with this one — the isolation
    # this key convention exists for.
    assert attachment_key("company-2", "attachment-1", "minutes.pdf") != key


@pytest.fixture()
def _no_real_object_storage_configured():
    """moto_patch_session only injects its mock endpoint when app/services/storage.py
    doesn't pass one of its own (see its _client_kwargs docstring) — so this test needs
    OBJECT_STORAGE_ENDPOINT_URL genuinely unset, not just untouched, regardless of
    whether the ambient environment (e.g. a local `.env`, or running the full suite
    alongside tests/integration/test_attachments.py, which needs a real endpoint) has
    it set. In real CI this never collides — unit and integration tests run in separate
    jobs (docs/CI_TEST_PERFORMANCE_PLAN.md Phase 3) — but the test should be correct on
    its own, not correct by accident of which job happens to run it."""
    from app.core.config import get_settings

    keys = ["OBJECT_STORAGE_ENDPOINT_URL", "OBJECT_STORAGE_PUBLIC_ENDPOINT_URL"]
    originals = {k: os.environ.get(k) for k in keys}
    for k in keys:
        os.environ.pop(k, None)
    get_settings.cache_clear()
    # A developer who runs MinIO keeps the endpoint in a local .env, which the settings read as well.
    fresh = get_settings()
    fresh.object_storage_endpoint_url = None
    fresh.object_storage_public_endpoint_url = None
    try:
        yield
    finally:
        for k, v in originals.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        get_settings.cache_clear()


async def test_put_get_delete_round_trip(moto_patch_session, _no_real_object_storage_configured):
    from app.core.config import get_settings
    from app.services import storage

    settings = get_settings()
    session = aioboto3.Session()
    async with session.client("s3", region_name=settings.object_storage_region) as s3:
        await s3.create_bucket(Bucket=settings.object_storage_bucket)

    key = storage.attachment_key("c1", "a1", "evidence.pdf")
    await storage.put_object(key, b"hello world", "application/pdf")

    async with session.client("s3", region_name=settings.object_storage_region) as s3:
        obj = await s3.get_object(Bucket=settings.object_storage_bucket, Key=key)
        body = await obj["Body"].read()
    assert body == b"hello world"

    url = await storage.presigned_get_url(key, expires_in=60)
    assert key in url
    assert settings.object_storage_bucket in url

    await storage.delete_object(key)
    async with session.client("s3", region_name=settings.object_storage_region) as s3:
        with pytest.raises(Exception):  # noqa: PT011 — botocore's ClientError, not worth importing
            await s3.get_object(Bucket=settings.object_storage_bucket, Key=key)
