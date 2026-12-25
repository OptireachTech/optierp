"""Capture lifecycle: upload, read in the background, edit, list, retry, reject.

States: ``uploaded`` -> ``processing`` -> ``ready`` | ``failed``; a person then ``approved`` it (a
draft invoice or a saved contact exists) or ``rejected`` it. A ``failed`` capture is not a dead end:
it stays in the inbox and can be filled in by hand (PATCH moves it to ``ready``) or retried.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.exceptions import ConflictError, NotFoundError, PermissionDeniedError, RateLimitedError, ValidationError
from app.core.logging import get_logger
from app.core.security import CurrentUser
from app.models.attachments import Attachment
from app.models.capture import DocumentCapture
from app.models.stock import Item
from app.schemas.attachments import AttachmentUploadIn
from app.schemas.capture import CaptureCreate, CaptureListItem, CapturePatch, CaptureResponse, FieldOut, ValidationOut
from app.services import attachments as attachment_service
from app.services import ocr, storage
from app.services.audit import log_audit
from app.services.capture import background
from app.services.capture.extractors import CallContext, Document, run_chain
from app.services.capture.schemas import SCHEMAS, DocTypeSchema
from app.services.pagination import paginate

logger = get_logger(__name__)
DOCTYPE = "Document Capture"
ATTACHMENT_CATEGORY = "capture"
EDITABLE = ("ready", "failed")
_ACCEPTED = {"image/jpeg", "image/png", "image/webp", "application/pdf"}


def schema_of(cap: DocumentCapture) -> DocTypeSchema:
    return SCHEMAS[cap.kind]


def _now() -> datetime:
    return datetime.now(timezone.utc)


# --------------------------------------------------------------------------- upload


async def _check_allowed(db: AsyncSession, company_id: uuid.UUID) -> None:
    """The company's own switch, then its monthly allowance."""
    from app.services.module_flags import get_module_flags  # noqa: PLC0415

    if not (await get_module_flags(db, company_id)).get("document_capture", True):
        raise PermissionDeniedError("Document capture is switched off for this company. An administrator can turn it on in Settings.")
    limit = get_settings().capture_monthly_limit
    if limit > 0:
        now = _now()
        month_start = datetime(now.year, now.month, 1, tzinfo=timezone.utc)
        used = await db.scalar(select(func.count()).select_from(DocumentCapture).where(
            DocumentCapture.company_id == company_id, DocumentCapture.creation >= month_start)) or 0
        if used >= limit:
            raise RateLimitedError(f"This company has used its {limit} captures for this month. It resets on the 1st.")


async def create_capture(db: AsyncSession, payload: CaptureCreate, user: CurrentUser) -> DocumentCapture:
    assert user.company_id is not None
    await _check_allowed(db, user.company_id)
    raw, mime = ocr.decode_upload(
        payload.content_base64, max_bytes=attachment_service.MAX_UPLOAD_BYTES,
        file_name=payload.file_name, mime_type=payload.content_type,
    )
    if mime not in _ACCEPTED:
        raise ValidationError("Upload a JPEG, PNG or WebP photo, or a PDF.", field="content_type",
                              code="capture_unsupported_type")
    capture_id = uuid.uuid4()
    att = await attachment_service.upload(
        db,
        AttachmentUploadIn(
            file_name=payload.file_name, content_base64=payload.content_base64, content_type=mime,
            reference_doctype=DOCTYPE, reference_id=capture_id, category=ATTACHMENT_CATEGORY,
        ),
        user,
    )
    extra_ids: list[str] = []
    for page in payload.extra_pages:
        _, page_mime = ocr.decode_upload(
            page.content_base64, max_bytes=attachment_service.MAX_UPLOAD_BYTES,
            file_name=page.file_name, mime_type=page.content_type,
        )
        if page_mime not in _ACCEPTED:
            raise ValidationError("Every page must be a JPEG, PNG or WebP photo, or a PDF.", field="extra_pages",
                                  code="capture_unsupported_type")
        extra = await attachment_service.upload(
            db,
            AttachmentUploadIn(
                file_name=page.file_name, content_base64=page.content_base64, content_type=page_mime,
                reference_doctype=DOCTYPE, reference_id=capture_id, category=ATTACHMENT_CATEGORY,
            ),
            user,
        )
        extra_ids.append(str(extra.id))
    cap = DocumentCapture(
        id=capture_id, company_id=user.company_id, owner=user.id, modified_by=user.id,
        attachment_id=att.id, extra_attachment_ids=extra_ids, kind=payload.kind, status="uploaded", file_name=payload.file_name,
        content_type=mime, file_sha256=att.sha256, reference_date=date.today(),
    )
    db.add(cap)
    await db.flush()
    await log_audit(db, doctype=DOCTYPE, document_id=cap.id, action="INSERT", user_id=user.id,
                    company_id=user.company_id, data_after={"kind": cap.kind, "file_sha256": cap.file_sha256})
    await db.commit()
    background.start(cap.id, user.company_id, user.id)
    return cap


async def _load_bytes(att: Attachment) -> bytes:
    if att.storage_backend == "s3" and att.storage_ref:
        return await storage.get_object(att.storage_ref)
    if att.content is not None:
        return bytes(att.content)
    raise ValidationError("The stored file is missing.", code="capture_file_missing")


# --------------------------------------------------------------------------- background work


def _extracted_from(result, schema: DocTypeSchema) -> dict[str, Any]:
    fields = {
        name: {"value": res.value, "confidence": res.confidence, "p_null": res.p_null}
        for name, res in result.fields.items()
    }
    return {"fields": fields, "lines": result.lines, "warnings": result.warnings}


async def process_capture(
    db: AsyncSession, capture_id: uuid.UUID, company_id: uuid.UUID, user_id: uuid.UUID | None,
    *, settings: Settings | None = None, extractors: dict | None = None,
) -> None:
    """Read one capture. Never raises for a document that cannot be read: that is ``failed``."""
    from app.services.capture import invoices  # noqa: PLC0415

    cfg = settings or get_settings()
    cap = await db.get(DocumentCapture, capture_id)
    if cap is None or cap.company_id != company_id or cap.status not in ("uploaded", "processing"):
        return
    cap.status, cap.started_at, cap.heartbeat_at, cap.error = "processing", _now(), _now(), None
    await db.commit()

    schema = schema_of(cap)
    att = await db.get(Attachment, cap.attachment_id) if cap.attachment_id else None
    try:
        if att is None:
            raise ValidationError("The stored file is missing.", code="capture_file_missing")
        doc = Document(await _load_bytes(att), cap.content_type, cap.file_name)
        for extra_id in cap.extra_attachment_ids or []:
            extra_att = await db.get(Attachment, uuid.UUID(extra_id))
            if extra_att is None:
                raise ValidationError("A stored page is missing.", code="capture_file_missing")
            doc.extra.append(Document(await _load_bytes(extra_att), extra_att.content_type, extra_att.file_name))
    except ValidationError as exc:
        cap.status, cap.error, cap.finished_at = "failed", exc.detail, _now()
        await db.commit()
        return

    chain = await run_chain(
        doc, schema, reference_date=cap.reference_date, settings=cfg,
        ctx=CallContext(company_id, user_id, cap.id), extractors=extractors,
    )
    cap.attempts = chain.attempts
    cap.heartbeat_at = cap.finished_at = _now()
    if chain.extraction is None:
        cap.status = "failed"
        cap.error = "Could not read this file automatically: " + "; ".join(
            f"{a['provider']}: {a['error']}" for a in chain.attempts if not a.get("ok")
        ) if chain.attempts else "No reader is configured. Enter the details by hand."
        cap.extracted = {"fields": {}, "lines": [], "warnings": []}
        await db.commit()
        return

    extracted = _extracted_from(chain.extraction, schema)
    cap.provider, cap.model = chain.extraction.provider, chain.extraction.model
    if schema.party:
        await invoices.after_extraction(db, cap, extracted, schema)
    cap.extracted = extracted
    cap.status = "ready"
    await db.commit()
    logger.info("capture_read", capture_id=str(cap.id), kind=cap.kind, provider=cap.provider,
                fields=len(extracted["fields"]), lines=len(extracted["lines"]))


# --------------------------------------------------------------------------- reads


async def get_capture(db: AsyncSession, capture_id: uuid.UUID, company_id: uuid.UUID, *, lock: bool = False) -> DocumentCapture:
    stmt = select(DocumentCapture).where(DocumentCapture.id == capture_id, DocumentCapture.company_id == company_id)
    if lock:
        stmt = stmt.with_for_update()
    cap = (await db.execute(stmt)).scalar_one_or_none()
    if cap is None:
        raise NotFoundError("Capture not found")
    return cap


def _summary(cap: DocumentCapture) -> str | None:
    f = (cap.extracted or {}).get("fields", {})

    def val(name: str) -> str | None:
        v = (f.get(name) or {}).get("value")
        return str(v) if v else None

    parts = [val("name"), val("company")] if cap.kind == "card" else [val("party_name"), val("document_no")]
    return " · ".join(p for p in parts if p) or None


async def list_captures(
    db: AsyncSession, company_id: uuid.UUID, *, status: str | None = None, kind: str | None = None,
    mine_user_id: uuid.UUID | None = None, page: int = 1, page_size: int = 50,
) -> tuple[list[CaptureListItem], int]:
    c = DocumentCapture
    stmt = select(c).where(c.company_id == company_id)
    if status:
        stmt = stmt.where(c.status == status)
    if kind:
        stmt = stmt.where(c.kind == kind)
    if mine_user_id:
        stmt = stmt.where(c.owner == mine_user_id)
    rows, total = await paginate(db, stmt.order_by(c.creation.desc()), page, page_size)
    return [
        CaptureListItem(
            id=r.id, kind=r.kind, status=r.status, file_name=r.file_name, creation=r.creation, uploaded_by=r.owner,
            summary=_summary(r), error=r.error, target_doctype=r.target_doctype, target_id=r.target_id,
        ) for r in rows
    ], total


async def to_response(db: AsyncSession, cap: DocumentCapture, *, settings: Settings | None = None) -> CaptureResponse:
    from app.services.capture import cards, invoices  # noqa: PLC0415

    cfg = settings or get_settings()
    threshold = cfg.capture_low_confidence
    data = cap.extracted or {}
    fields: dict[str, FieldOut] = {}
    for name, raw in (data.get("fields") or {}).items():
        conf = raw.get("confidence")
        edited = bool(raw.get("edited"))
        fields[name] = FieldOut(
            value=raw.get("value"), confidence=conf, edited=edited, extracted_value=raw.get("extracted_value"),
            # A value nobody has confirmed, with a low or missing score. Blank fields are not "uncertain".
            uncertain=(not edited) and raw.get("value") is not None and (conf is None or conf < threshold),
        )
    review = None
    if cap.status in ("ready", "failed"):
        review = await (cards.review(db, cap) if cap.kind == "card" else invoices.review(db, cap))
    validation = ValidationOut.model_validate(cap.validation) if cap.validation else None
    return CaptureResponse(
        id=cap.id, kind=cap.kind, status=cap.status, file_name=cap.file_name, content_type=cap.content_type,
        attachment_id=cap.attachment_id, page_count=1 + len(cap.extra_attachment_ids or []),
        reference_date=cap.reference_date, uploaded_by=cap.owner,
        creation=cap.creation, modified=cap.modified, provider=cap.provider, error=cap.error, fields=fields,
        lines=list(data.get("lines") or []), uncertain_fields=[n for n, f in fields.items() if f.uncertain],
        warnings=list(data.get("warnings") or []), attempts=list(cap.attempts or []), validation=validation,
        review=review, target_doctype=cap.target_doctype, target_id=cap.target_id, approved_at=cap.approved_at,
    )


# --------------------------------------------------------------------------- edits


def _require_editable(cap: DocumentCapture) -> None:
    if cap.status in EDITABLE:
        return
    if cap.status in ("approved", "rejected"):
        raise ConflictError(f"This capture is {cap.status} and can no longer be changed.", code="ERR_CAPTURE_LOCKED")
    raise ConflictError("This capture is still being read. Try again in a moment.", code="ERR_CAPTURE_BUSY")


def _normalise_value(schema: DocTypeSchema, name: str, value: Any) -> Any:
    from app.services.capture.extractors import _coerce  # noqa: PLC0415

    defn = schema.get(name)
    if defn is None or defn.type == "lines":
        raise ValidationError(f"'{name}' is not a field of a {schema.label.lower()}", field=name)
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    out = _coerce(defn, value)
    if out is None:
        raise ValidationError(f"'{value}' is not a valid {defn.type} for {name}", field=name)
    return out


async def patch_capture(db: AsyncSession, cap: DocumentCapture, payload: CapturePatch, user: CurrentUser) -> DocumentCapture:
    from app.services.capture import invoices  # noqa: PLC0415

    _require_editable(cap)
    schema = schema_of(cap)
    data = {"fields": dict((cap.extracted or {}).get("fields") or {}), "lines": list((cap.extracted or {}).get("lines") or []),
            "warnings": list((cap.extracted or {}).get("warnings") or [])}
    for name, value in (payload.fields or {}).items():
        new = _normalise_value(schema, name, value)
        old = data["fields"].get(name) or {}
        data["fields"][name] = {
            "value": new, "confidence": 1.0 if new is not None else None, "edited": True,
            # The reader's own answer survives the first overwrite, so the app can show "was ...".
            "extracted_value": old.get("extracted_value", old.get("value")), "p_null": None,
        }
    if payload.lines is not None:
        if schema.get("lines") is None:
            raise ValidationError("This kind of capture has no line items", field="lines")
        data["lines"] = invoices.clean_lines(payload.lines)
        await invoices.match_lines(db, cap.company_id, data["lines"])
    if payload.party_id is not None:
        if not schema.party:
            raise ValidationError("This kind of capture has no customer or supplier", field="party_id")
        await invoices.get_party(db, schema.party, payload.party_id, cap.company_id)
        cap.party_id = payload.party_id
    cap.extracted = data
    cap.validation = None  # stale now
    if cap.status == "failed":
        cap.status = "ready"  # typed in by hand: the inbox item is reviewable like any other
    cap.modified_by = user.id
    await log_audit(db, doctype=DOCTYPE, document_id=cap.id, action="UPDATE", user_id=user.id, company_id=user.company_id,
                    data_after={"fields": sorted(payload.fields or {}), "lines": payload.lines is not None})
    await db.commit()
    return cap


def has_edits(cap: DocumentCapture) -> bool:
    data = cap.extracted or {}
    return any(f.get("edited") for f in (data.get("fields") or {}).values()) or any(
        row.get("edited") for row in (data.get("lines") or []))


async def retry_capture(db: AsyncSession, cap: DocumentCapture, user: CurrentUser) -> DocumentCapture:
    if cap.status == "ready" and has_edits(cap):
        raise ConflictError("This capture has your edits; reading it again would discard them. "
                            "Reject it and upload again instead.", code="ERR_CAPTURE_HAS_EDITS")
    if cap.status not in ("failed", "ready"):
        raise ConflictError(f"A {cap.status} capture cannot be read again.", code="ERR_CAPTURE_LOCKED")
    cap.status, cap.error, cap.validation, cap.finished_at, cap.heartbeat_at = "uploaded", None, None, None, None
    cap.reference_date = date.today()
    cap.modified_by = user.id
    await db.commit()
    background.start(cap.id, cap.company_id, user.id)
    return cap


async def reject_capture(db: AsyncSession, cap: DocumentCapture, user: CurrentUser) -> DocumentCapture:
    _require_editable(cap)
    cap.status, cap.modified_by = "rejected", user.id
    await log_audit(db, doctype=DOCTYPE, document_id=cap.id, action="UPDATE", user_id=user.id,
                    company_id=user.company_id, data_after={"status": "rejected"})
    await db.commit()
    return cap


async def known_item_ids(db: AsyncSession, company_id: uuid.UUID, codes: set[str]) -> dict[str, uuid.UUID]:
    if not codes:
        return {}
    rows = await db.execute(select(Item.item_code, Item.id).where(Item.company_id == company_id, Item.item_code.in_(codes)))
    return {code: iid for code, iid in rows.all()}
