"""Object storage — Privacy Phase 2 (docs/DATA_PRIVACY_ARCHITECTURE.md §5).

S3-compatible (MinIO locally, any S3-compatible endpoint in production — same
client code, only the endpoint/credentials env vars differ). Two different
endpoints on purpose: ``put_object``/``delete_object``/``ensure_bucket`` talk
to ``object_storage_endpoint_url`` (the address this backend process reaches
the store at — e.g. the Docker-network "minio" hostname), while
``presigned_get_url()`` signs against ``object_storage_public_url`` (the
address a *browser* can reach) — signing a URL for a host the browser can't
resolve would make the link useless, even though the signature itself would
be valid.

No public ACLs, no durable bucket URL ever reaches the frontend — only a
short-lived presigned GET (docs/DATA_PRIVACY_ARCHITECTURE.md §5: "access only
through short-lived backend-minted presigned URLs, never a durable bucket URL
to the frontend").
"""

import aioboto3
from botocore.config import Config
from botocore.exceptions import ClientError

from app.core.config import get_settings

# Path-style, not virtual-hosted-style ("bucket.host/key" vs. "host/bucket/key") — a
# custom endpoint like MinIO's Docker-network hostname has no DNS entry for
# "<bucket>.minio", so botocore's default (host-style, auto-detected for anything
# that looks like a real AWS endpoint) produces a URL nothing can actually connect
# to. Found live: a presigned URL generated without this failed every fetch with
# `httpx.ConnectError: All connection attempts failed` — not an auth or signature
# problem, the hostname it built didn't resolve at all. MinIO's own docs recommend
# path-style for exactly this reason.
_ADDRESSING_CONFIG = Config(s3={"addressing_style": "path"})


def _client_kwargs(endpoint_url: str | None) -> dict:
    # endpoint_url is omitted entirely rather than passed as None: aioboto3's own
    # client() treats either the same (falls back to the real AWS endpoint for the
    # region), but tests/unit/test_storage.py's moto_patch_session fixture only
    # injects its mock endpoint when the key is *absent* from kwargs — an explicit
    # None still counts as "the caller decided", so it's left alone.
    settings = get_settings()
    kwargs: dict = {
        "region_name": settings.object_storage_region,
        "aws_access_key_id": settings.object_storage_access_key,
        "aws_secret_access_key": settings.object_storage_secret_key,
        "config": _ADDRESSING_CONFIG,
    }
    if endpoint_url is not None:
        kwargs["endpoint_url"] = endpoint_url
    return kwargs


def attachment_key(company_id: object, attachment_id: object, file_name: str) -> str:
    """Bucket key convention: tenant isolation baked into the path itself — object
    storage has no RLS equivalent, so this is the only isolation layer the bytes
    themselves get (the DB row's RLS is separate, already covered)."""
    return f"{company_id}/{attachment_id}/{file_name}"


async def put_object(key: str, data: bytes, content_type: str) -> None:
    settings = get_settings()
    session = aioboto3.Session()
    async with session.client("s3", **_client_kwargs(settings.object_storage_endpoint_url)) as s3:
        await s3.put_object(
            Bucket=settings.object_storage_bucket, Key=key, Body=data, ContentType=content_type
        )


async def get_object(key: str) -> bytes:
    settings = get_settings()
    session = aioboto3.Session()
    async with session.client("s3", **_client_kwargs(settings.object_storage_endpoint_url)) as s3:
        response = await s3.get_object(Bucket=settings.object_storage_bucket, Key=key)
        return await response["Body"].read()


async def copy_object(src_key: str, dst_key: str) -> None:
    """Server-side copy within the bucket.

    Used when an entity's records change tenant: object keys embed the tenant id, so the
    bytes have to live under the new owner's prefix. Copy-then-delete rather than a
    rename, because S3 has no rename and, more to the point, the copy has to succeed
    *before* the database row is re-pointed at it and the original may only go *after*
    that commit -- a sequence a single "move" call could not honour.
    """
    settings = get_settings()
    session = aioboto3.Session()
    async with session.client("s3", **_client_kwargs(settings.object_storage_endpoint_url)) as s3:
        await s3.copy_object(
            Bucket=settings.object_storage_bucket,
            Key=dst_key,
            CopySource={"Bucket": settings.object_storage_bucket, "Key": src_key},
        )


async def delete_object(key: str) -> None:
    settings = get_settings()
    session = aioboto3.Session()
    async with session.client("s3", **_client_kwargs(settings.object_storage_endpoint_url)) as s3:
        await s3.delete_object(Bucket=settings.object_storage_bucket, Key=key)


async def ensure_bucket() -> None:
    """Idempotent create-if-missing, called once at app startup (app/main.py's
    lifespan) — mirrors infra/init-db.sql's "runs once" role for Postgres, since
    unlike Postgres's roles/extensions there's no separate provisioning step for
    a fresh MinIO volume. Never raises: startup shouldn't hard-fail because
    object storage isn't reachable yet (matches this app's existing posture
    toward Redis/websockets in the same lifespan function)."""
    settings = get_settings()
    session = aioboto3.Session()
    async with session.client("s3", **_client_kwargs(settings.object_storage_endpoint_url)) as s3:
        try:
            await s3.head_bucket(Bucket=settings.object_storage_bucket)
        except ClientError:
            await s3.create_bucket(Bucket=settings.object_storage_bucket)


async def presigned_get_url(key: str, *, expires_in: int = 300) -> str:
    settings = get_settings()
    session = aioboto3.Session()
    async with session.client("s3", **_client_kwargs(settings.object_storage_public_url)) as s3:
        return await s3.generate_presigned_url(
            "get_object",
            Params={"Bucket": settings.object_storage_bucket, "Key": key},
            ExpiresIn=expires_in,
        )
