"""Document capture inbox: upload a photo or PDF, review what was read, approve into a draft.

Docs: docs/DOCUMENT_CAPTURE_API.md. Upload returns at once (status ``uploaded``); reading runs in the
background, so the app polls ``GET /captures/{id}`` until ``ready`` or ``failed``. POSTs honour an
``Idempotency-Key`` header, which matters most on approve and save-contact (a retry must not create a
second invoice or contact).
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.core.exceptions import NotFoundError, ValidationError
from app.core.idempotency import IdempotentRoute
from app.core.permissions import require_permission
from app.core.security import CurrentUser, get_tenant_db
from app.models.capture import CAPTURE_STATUSES
from app.schemas.attachments import AttachmentDownloadResponse
from app.schemas.capture import (
    ApproveResult, CaptureApprove, CaptureCreate, CaptureKind, CaptureListItem, CapturePatch, CaptureResponse,
    CaptureStatus, ContactSave, ContactSaveResult, ValidationOut,
)
from app.schemas.common import ListResponse
from app.services import storage
from app.services.capture import cards, invoices, service
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/captures", tags=["captures"], route_class=IdempotentRoute)

DOCTYPE = service.DOCTYPE
Read = Annotated[CurrentUser, Depends(require_permission(DOCTYPE, "read"))]
Write = Annotated[CurrentUser, Depends(require_permission(DOCTYPE, "write"))]
Create = Annotated[CurrentUser, Depends(require_permission(DOCTYPE, "create"))]
Db = Annotated[AsyncSession, Depends(get_tenant_db)]
_URL_TTL = 300


@router.post(
    "", response_model=CaptureResponse, status_code=201, summary="Upload a document or visiting card",
    description="Base64 in JSON, up to 20 MB (the app should shrink photos first). The file is stored at once; "
    "reading runs in the background. Poll GET /captures/{id}. `kind`: card | purchase_invoice | sales_invoice.",
)
async def upload(payload: CaptureCreate, user: Create, db: Db) -> CaptureResponse:
    return await service.to_response(db, await service.create_capture(db, payload, user))


@router.get("", response_model=ListResponse[CaptureListItem], summary="The capture inbox")
async def list_captures(
    user: Read, db: Db,
    status: CaptureStatus | None = None,
    kind: CaptureKind | None = None,
    mine: Annotated[bool, Query(description="Only what I uploaded")] = False,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 50,
) -> ListResponse[CaptureListItem]:
    assert user.company_id is not None and (status is None or status in CAPTURE_STATUSES)
    items, total = await service.list_captures(
        db, user.company_id, status=status, kind=kind, mine_user_id=user.id if mine else None, page=page, page_size=page_size)
    return ListResponse(items=items, total=total, page=page, page_size=page_size)


@router.get("/{capture_id}", response_model=CaptureResponse, summary="One capture: fields, confidence, review choices")
async def get_capture(capture_id: uuid.UUID, user: Read, db: Db) -> CaptureResponse:
    assert user.company_id is not None
    return await service.to_response(db, await service.get_capture(db, capture_id, user.company_id))


@router.get("/{capture_id}/image", response_model=AttachmentDownloadResponse, summary="Short-lived link to the stored image")
async def get_image(
    capture_id: uuid.UUID, user: Read, db: Db,
    page: Annotated[int, Query(ge=0, description="0 is the first file; 1, 2… are further pages (the back of a card)")] = 0,
) -> AttachmentDownloadResponse:
    from app.models.attachments import Attachment  # noqa: PLC0415

    assert user.company_id is not None
    cap = await service.get_capture(db, capture_id, user.company_id)
    ids = [cap.attachment_id, *(uuid.UUID(i) for i in cap.extra_attachment_ids or [])]
    if page >= len(ids):
        raise NotFoundError("There is no such page")
    att = await db.get(Attachment, ids[page]) if ids[page] else None
    if att is None or att.storage_backend != "s3" or not att.storage_ref:
        raise NotFoundError("The image is no longer stored")
    return AttachmentDownloadResponse(url=await storage.presigned_get_url(att.storage_ref, expires_in=_URL_TTL), expires_in=_URL_TTL)


@router.patch("/{capture_id}", response_model=CaptureResponse, summary="Correct what was read, or fill it in by hand",
              description="Allowed while the capture is `ready` or `failed`. A failed capture becomes `ready` once edited.")
async def patch_capture(capture_id: uuid.UUID, payload: CapturePatch, user: Write, db: Db) -> CaptureResponse:
    assert user.company_id is not None
    cap = await service.get_capture(db, capture_id, user.company_id, lock=True)
    return await service.to_response(db, await service.patch_capture(db, cap, payload, user))


@router.post("/{capture_id}/validate", response_model=ValidationOut, summary="Server-side checks before approval",
             description="Invoices: party match, GSTIN, line and grand totals, duplicate bill number. Cards: name, "
             "phone and email sanity. `ok` is false only when something blocks approval.")
async def validate_capture(capture_id: uuid.UUID, user: Write, db: Db) -> ValidationOut:
    assert user.company_id is not None
    cap = await service.get_capture(db, capture_id, user.company_id, lock=True)
    service._require_editable(cap)  # noqa: SLF001
    out = cards.validate(cap) if cap.kind == "card" else await invoices.validate(db, cap)
    await db.commit()
    return out


@router.post("/{capture_id}/approve", response_model=ApproveResult,
             summary="Create the draft invoice from this capture (invoices only)",
             description="Needs `create` on the invoice's own permission as well. Creates a draft, never a submitted "
             "document, links the scan to it and marks the capture `approved`. Send an `Idempotency-Key`.")
async def approve(capture_id: uuid.UUID, payload: CaptureApprove, user: Write, db: Db) -> ApproveResult:
    assert user.company_id is not None
    cap = await service.get_capture(db, capture_id, user.company_id, lock=True)
    if cap.kind == "card":
        raise ValidationError("A visiting card is saved with POST /captures/{id}/save-contact.", code="ERR_CAPTURE_KIND")
    return await invoices.approve(db, cap, payload, user)


@router.post("/{capture_id}/save-contact", response_model=ContactSaveResult,
             summary="Save a visiting card where the person chose",
             description="`save_as`: customer_contact | supplier_contact (with customer_id / supplier_id, or create_party) | "
             "lead | business_contact. `existing_contact_id` adds the card's details to a contact already on file "
             "(blanks only). Send an `Idempotency-Key`.")
async def save_contact(capture_id: uuid.UUID, payload: ContactSave, user: Write, db: Db) -> ContactSaveResult:
    assert user.company_id is not None
    cap = await service.get_capture(db, capture_id, user.company_id, lock=True)
    return await cards.save_contact(db, cap, payload, user)


@router.post("/{capture_id}/retry", response_model=CaptureResponse, summary="Read the file again")
async def retry(capture_id: uuid.UUID, user: Write, db: Db) -> CaptureResponse:
    assert user.company_id is not None
    cap = await service.get_capture(db, capture_id, user.company_id, lock=True)
    return await service.to_response(db, await service.retry_capture(db, cap, user))


@router.post("/{capture_id}/reject", response_model=CaptureResponse, summary="Discard this capture")
async def reject(capture_id: uuid.UUID, user: Write, db: Db) -> CaptureResponse:
    assert user.company_id is not None
    cap = await service.get_capture(db, capture_id, user.company_id, lock=True)
    return await service.to_response(db, await service.reject_capture(db, cap, user))

