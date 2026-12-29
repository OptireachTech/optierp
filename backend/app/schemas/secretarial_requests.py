"""Client request lists (workbench plan 2.5)."""

import uuid
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

from app.core.sensitivity import pii_field, standard_field


class ClientRequestItemIn(BaseModel):
    kind: Literal["document", "figure"] = "document"
    label: str = Field(min_length=1, max_length=300)
    help_text: str | None = Field(default=None, max_length=2000)
    required: bool = True
    category: str | None = Field(default=None, max_length=60)
    fact_field: str | None = Field(default=None, max_length=40)
    fy: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}$")


class ClientRequestIn(BaseModel):
    entity_id: uuid.UUID
    title: str | None = Field(default=None, max_length=200)
    fy: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}$")
    template: str | None = Field(default=None, max_length=60)
    message: str | None = Field(default=None, max_length=4000)
    due_on: date | None = None
    items: list[ClientRequestItemIn] = Field(default_factory=list, max_length=100)
    notes: str | None = Field(default=None, max_length=4000)


class ClientRequestUpdateIn(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    message: str | None = Field(default=None, max_length=4000)
    due_on: date | None = None
    notes: str | None = Field(default=None, max_length=4000)


class ClientRequestSendIn(BaseModel):
    recipient_email: str = pii_field(min_length=3, max_length=140)
    recipient_name: str | None = pii_field(default=None, max_length=200)
    # A toggle, not an address.
    send_email: bool = standard_field(default=True)


class ClientRequestKeys(BaseModel):
    """The personal keys of a request list as the firm's routes answer it (plain dicts, built in
    ``app/services/secretarial/client_requests.py``). Only these tags are read: ``masked_as`` in
    ``app/core/field_masking.py``."""

    recipient_email: str | None = pii_field(default=None)
    recipient_name: str | None = pii_field(default=None)


class ClientReminderKeys(BaseModel):
    """A reminder sent to the client (``history`` in ``app/services/reminders/requests.py``)."""

    to: str | None = pii_field(default=None)


class ClientRemindNowKeys(BaseModel):
    history: list[ClientReminderKeys] = Field(default_factory=list)


class ClientRequestReviewIn(BaseModel):
    note: str | None = Field(default=None, max_length=2000)


class ClientRequestReasonIn(BaseModel):
    reason: str = Field(min_length=1, max_length=2000)


# --- The client's side --------------------------------------------------------------------------


class PortalRequestFileIn(BaseModel):
    file_name: str = Field(min_length=1, max_length=255)
    content_type: str = Field(min_length=1, max_length=120)
    content_base64: str = Field(min_length=1)
    note: str | None = Field(default=None, max_length=2000)


class PortalRequestFigureIn(BaseModel):
    # A string, so "4,10,00,000" and "(25,000)" arrive as the client typed them.
    value: str = Field(min_length=1, max_length=40)
    note: str | None = Field(default=None, max_length=2000)


class PortalRequestNoteIn(BaseModel):
    note: str = Field(min_length=1, max_length=2000)
