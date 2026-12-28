"""Request bodies for reminders and notifications (docs/REMINDERS_AND_NOTIFICATIONS_PLAN.md §9.4, §9.5)."""

import uuid
from datetime import date

from pydantic import BaseModel, ConfigDict, Field

from app.core.sensitivity import pii_field


class ReminderTypeUpdateIn(BaseModel):
    """``PUT /me/reminders/types/{key}``. Partial: only the fields sent change."""

    model_config = ConfigDict(populate_by_name=True)

    applies_to: str = Field(default="this_company", alias="for", pattern=r"^(this_company|all_companies)$",
                            description="this_company (the active one, or company_id) or all_companies")
    company_id: uuid.UUID | None = None
    enabled: bool | None = None
    channels: dict[str, str] | None = Field(default=None, description='{"email": "instant" | "digest" | "off"}')
    scope: str | None = Field(default=None, pattern=r"^(mine|all)$")
    before_days: list[int] | None = None
    after_days: list[int] | None = None
    repeat_every_days: int | None = None

    def as_body(self) -> dict:
        body = self.model_dump(exclude_unset=True)
        body["for"] = self.applies_to
        body.pop("applies_to", None)
        return body


class DigestIn(BaseModel):
    enabled: bool | None = None
    time: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")


class QuietHoursIn(BaseModel):
    from_: str | None = Field(default=None, alias="from", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    to: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")

    model_config = ConfigDict(populate_by_name=True)


class ReminderGeneralIn(BaseModel):
    """``PUT /me/reminders/general``. Send ``paused_until: null`` to resume."""

    paused_until: date | None = None
    digest: DigestIn | None = None
    time_zone: str | None = Field(default=None, max_length=60)
    quiet_hours: QuietHoursIn | None = None

    def as_body(self) -> dict:
        body: dict = {}
        if "paused_until" in self.model_fields_set:
            body["paused_until"] = self.paused_until
        if self.digest is not None:
            body["digest"] = self.digest.model_dump(exclude_none=True)
        if self.time_zone:
            body["time_zone"] = self.time_zone
        if self.quiet_hours is not None:
            q = self.quiet_hours
            body["quiet_hours"] = {"from": q.from_, "to": q.to}
        return body


class MobileIn(BaseModel):
    mobile: str = pii_field(min_length=10, max_length=20)


class MobileCodeIn(BaseModel):
    code: str = Field(min_length=4, max_length=8)


class MobileOut(BaseModel):
    number: str | None = pii_field(default=None)
    verified: bool
    code_sent: bool
    note: str | None = None
    # Development simulation only (OTP_DELIVERY=simulated): the code itself, for the app to show,
    # because no message is sent. Always null when codes really go out.
    simulated_code: str | None = None


class CompanyReminderSettingsIn(BaseModel):
    """``PUT /settings/reminders``: compulsory types per role, and the client-request schedule."""

    compulsory: dict[str, list[str]] | None = Field(
        default=None, description='{"gst.return_due": ["Accounts Manager"]}: these roles cannot switch it off')
    request_schedule: dict | None = Field(
        default=None, description="{enabled, before_days, every_days, max_reminders, tell_firm_after}")


class FilingMarkIn(BaseModel):
    obligation_key: str = Field(min_length=6, max_length=40, description="GSTR1:2026-11, GSTR3B:2026-11, TDSRET:2026-Q3")
    filed_on: date
    reference: str | None = Field(default=None, max_length=80, description="ARN or acknowledgement number")
