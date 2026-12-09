"""OCR extraction endpoints — Data Entry control (scanned invoice / PO → line items)."""

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ValidationError
from app.core.permissions import require_any_permission
from app.core.security import CurrentUser, get_current_user, get_tenant_db
from app.schemas.ocr import OcrExtractRequest, OcrExtractResponse, OcrStatusResponse
from app.services import ocr as ocr_service

router = APIRouter(prefix="/ocr", tags=["core: ocr"])

_OCR_DOCUMENTS = tuple(
    (doctype, "create")
    for doctype in (
        "Sales Invoice", "Purchase Invoice", "Quotation", "Sales Order", "Supplier Quotation",
        "Purchase Order", "Delivery Note", "Purchase Receipt",
    )
)


@router.get(
    "/status",
    response_model=OcrStatusResponse,
    summary="OCR configuration status",
    description="Whether a vision API key is configured. Does not call the provider.",
)
async def ocr_status(
    _current_user: Annotated[CurrentUser, Depends(get_current_user)],
) -> OcrStatusResponse:
    return ocr_service.ocr_status()


@router.post(
    "/extract",
    response_model=OcrExtractResponse,
    summary="Extract line items from a scanned invoice or PO",
    description=(
        "Accepts a JPEG/PNG/WebP/GIF/PDF (base64). Calls the configured OpenAI-compatible "
        "vision API, then matches descriptions against this company's item master. "
        "Nothing is saved — review the rows in the UI and add them to the document."
    ),
)
async def extract(
    payload: OcrExtractRequest,
    # Fills the item rows of a document being created, so only someone who may create one of
    # the documents the scan button is on (frontend DataEntry.vue) may spend the vision API.
    current_user: Annotated[CurrentUser, Depends(require_any_permission(*_OCR_DOCUMENTS))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> OcrExtractResponse:
    company_id = current_user.company_id
    if company_id is None:
        raise ValidationError("An active company is required")
    return await ocr_service.extract_document(
        db,
        company_id=company_id,
        content_base64=payload.content_base64,
        file_name=payload.file_name,
        mime_type=payload.mime_type,
    )
