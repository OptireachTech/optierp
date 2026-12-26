"""The secretarial audit workbench (workbench plan 3.1)."""

import uuid
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

AuditKind = Literal["mr3", "mgt8"]
CheckResult = Literal["complied", "not_complied", "cannot_tell", "not_applicable", "open"]
ObservationKind = Literal["observation", "qualification", "reservation", "adverse_remark"]


class _Signatory(BaseModel):
    auditor_name: str | None = Field(default=None, max_length=200)
    is_firm: bool | None = None
    membership_no: str | None = Field(default=None, max_length=20)
    cp_no: str | None = Field(default=None, max_length=20)
    udin: str | None = Field(default=None, max_length=30)
    place: str | None = Field(default=None, max_length=100)
    report_date: date | None = None
    other_laws: str | None = Field(default=None, max_length=4000)
    stock_exchanges: str | None = Field(default=None, max_length=200)
    specific_events: str | None = Field(default=None, max_length=4000)
    notes: str | None = Field(default=None, max_length=4000)


class AuditIn(_Signatory):
    entity_id: uuid.UUID
    fy: str = Field(pattern=r"^\d{4}-\d{2}$")
    kind: AuditKind


class AuditUpdateIn(_Signatory):
    status: Literal["in_progress", "reported", "cancelled"] | None = None


class AuditCheckReviewIn(BaseModel):
    result: CheckResult | None = None
    note: str | None = Field(default=None, max_length=4000)


class AuditObservationIn(BaseModel):
    check_id: uuid.UUID | None = None
    area: str | None = Field(default=None, max_length=40)
    kind: ObservationKind = "observation"
    body: str | None = Field(default=None, max_length=8000)
    law_ref: str | None = Field(default=None, max_length=300)
    management_response: str | None = Field(default=None, max_length=8000)
    include_in_report: bool = True


class AuditObservationUpdateIn(BaseModel):
    area: str | None = Field(default=None, max_length=40)
    kind: ObservationKind | None = None
    body: str | None = Field(default=None, min_length=1, max_length=8000)
    law_ref: str | None = Field(default=None, max_length=300)
    management_response: str | None = Field(default=None, max_length=8000)
    include_in_report: bool | None = None
