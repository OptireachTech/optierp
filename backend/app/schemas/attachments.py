"""Attachment schemas — Privacy Phase 2 (generalized off Module 13's FileUploadIn/FileResponse)."""

import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel


class AttachmentUploadIn(BaseModel):
    file_name: str = Field(min_length=1, max_length=255)
    content_base64: str
    content_type: str = Field(default="application/octet-stream", max_length=120)
    reference_doctype: str | None = Field(default=None, max_length=100)
    reference_id: uuid.UUID | None = None
    category: str | None = Field(default=None, max_length=60)
    description: str | None = None


class AttachmentResponse(ORMModel):
    id: uuid.UUID
    file_name: str
    content_type: str
    file_size: int
    sha256: str | None
    reference_doctype: str | None
    reference_id: uuid.UUID | None
    category: str | None
    description: str | None
    creation: datetime


class AttachmentDownloadResponse(BaseModel):
    """The `download` route's shape for an object-storage-backed attachment — a
    short-lived presigned URL, never a durable bucket URL. A legacy `db`-backend
    row instead returns the raw bytes directly (no JSON envelope) — see the
    route's own docstring."""

    url: str
    expires_in: int


class AttachmentExportItem(BaseModel):
    id: uuid.UUID
    file_name: str
    url: str


class AttachmentExportResponse(BaseModel):
    items: list[AttachmentExportItem]
    expires_in: int
