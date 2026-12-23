"""Attachment upload, listing, download and bulk export.

Privacy Phase 2 (docs/DATA_PRIVACY_ARCHITECTURE.md §5): view / download /
export are three separate permissions, not one — a role with only ``read``
sees metadata (this file's list/get routes) but gets 403 on both bytes-moving
routes below. Export's rate limit is meaningfully tighter than download's —
it's the realistic bulk-exfiltration path, a single download is one record.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.idempotency import IdempotentRoute
from app.core.exceptions import NotFoundError
from app.core.permissions import require_permission
from app.core.rate_limit import rate_limit_attachment_download, rate_limit_attachment_export
from app.core.security import CurrentUser, get_tenant_db
from app.schemas.attachments import (
    AttachmentDownloadResponse,
    AttachmentExportItem,
    AttachmentExportResponse,
    AttachmentResponse,
    AttachmentUploadIn,
)
from app.schemas.common import ListResponse, MessageResponse
from app.services import attachments as service
from app.services import storage

router = APIRouter(prefix="/attachments", tags=["attachments"], route_class=IdempotentRoute)

DOCTYPE = "Attachment"

# Export is a hard, non-configurable cap on how many presigned URLs one call can
# mint — bounds the blast radius of a single export request regardless of how
# permissive the role granting can_export otherwise is.
EXPORT_MAX_ITEMS = 100
_DOWNLOAD_URL_TTL_SECONDS = 300


@router.post(
    "",
    response_model=AttachmentResponse,
    status_code=201,
    summary="Upload an attachment",
    description="Base64 in a JSON body, 20 MB cap. Executable formats are refused rather than "
    "stored. Bytes go straight to object storage — the database row never holds them.",
)
async def upload(
    payload: AttachmentUploadIn,
    current_user: Annotated[CurrentUser, Depends(require_permission(DOCTYPE, "create"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> AttachmentResponse:
    return AttachmentResponse.model_validate(await service.upload(db, payload, current_user))


@router.get("", response_model=ListResponse[AttachmentResponse], summary="List attachments")
async def list_attachments(
    current_user: Annotated[CurrentUser, Depends(require_permission(DOCTYPE, "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
    reference_doctype: str | None = None,
    reference_id: uuid.UUID | None = None,
    category: str | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 50,
) -> ListResponse[AttachmentResponse]:
    assert current_user.company_id is not None
    items, total = await service.list_attachments(
        db,
        current_user.company_id,
        reference_doctype=reference_doctype,
        reference_id=reference_id,
        category=category,
        page=page,
        page_size=page_size,
    )
    return ListResponse(
        items=[AttachmentResponse.model_validate(a) for a in items],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/export",
    response_model=AttachmentExportResponse,
    summary="Bulk-export attachments as presigned URLs",
    description=f"Same filters as list, capped at {EXPORT_MAX_ITEMS} attachments per call. "
    "Only object-storage-backed attachments are included — a legacy database-backed row (from "
    "before this phase) has no bucket key to sign a URL for and must be downloaded individually.",
)
async def export_attachments(
    current_user: Annotated[CurrentUser, Depends(require_permission(DOCTYPE, "export"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
    reference_doctype: str | None = None,
    reference_id: uuid.UUID | None = None,
    category: str | None = None,
) -> AttachmentExportResponse:
    assert current_user.company_id is not None
    await rate_limit_attachment_export(str(current_user.id))
    rows, _total = await service.list_attachments(
        db,
        current_user.company_id,
        reference_doctype=reference_doctype,
        reference_id=reference_id,
        category=category,
        page=1,
        page_size=EXPORT_MAX_ITEMS,
    )
    items = [
        AttachmentExportItem(
            id=row.id,
            file_name=row.file_name,
            url=await storage.presigned_get_url(row.storage_ref, expires_in=_DOWNLOAD_URL_TTL_SECONDS),
        )
        for row in rows
        if row.storage_backend == "s3" and row.storage_ref
    ]
    return AttachmentExportResponse(items=items, expires_in=_DOWNLOAD_URL_TTL_SECONDS)


@router.get(
    "/{attachment_id}/download",
    response_model=None,  # heterogeneous return (raw bytes vs. a presigned-URL JSON body) — see docstring
    summary="Download one attachment",
    description="Object-storage-backed attachments return a short-lived presigned URL as JSON "
    "(never a durable bucket URL). A legacy database-backed row (from before this phase) "
    "returns the raw bytes directly instead, served as an attachment with the stored content "
    "type — content is never rendered inline, so an uploaded HTML or SVG can't execute in the "
    "app's origin.",
)
async def download(
    attachment_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(require_permission(DOCTYPE, "download"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> Response | AttachmentDownloadResponse:
    assert current_user.company_id is not None
    await rate_limit_attachment_download(str(current_user.id))
    row = await service.get_attachment(db, attachment_id, current_user.company_id)

    if row.storage_backend == "s3":
        if not row.storage_ref:
            raise NotFoundError("Attachment content is not stored")
        url = await storage.presigned_get_url(row.storage_ref, expires_in=_DOWNLOAD_URL_TTL_SECONDS)
        return AttachmentDownloadResponse(url=url, expires_in=_DOWNLOAD_URL_TTL_SECONDS)

    if row.content is None:
        raise NotFoundError("Attachment content is not stored")
    return Response(
        content=row.content,
        media_type=row.content_type,
        headers={
            "Content-Disposition": f'attachment; filename="{row.file_name}"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get(
    "/{attachment_id}", response_model=AttachmentResponse, summary="Get one attachment's metadata"
)
async def get_attachment(
    attachment_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(require_permission(DOCTYPE, "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> AttachmentResponse:
    assert current_user.company_id is not None
    return AttachmentResponse.model_validate(
        await service.get_attachment(db, attachment_id, current_user.company_id)
    )


@router.delete("/{attachment_id}", response_model=MessageResponse, summary="Delete an attachment")
async def delete_attachment(
    attachment_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(require_permission(DOCTYPE, "delete"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> MessageResponse:
    await service.delete_attachment(db, attachment_id, current_user)
    return MessageResponse(message="Attachment deleted")
