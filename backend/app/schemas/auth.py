"""Auth request/response schemas."""

import uuid

from pydantic import BaseModel, EmailStr, Field

from app.core.sensitivity import pii_field


class LoginRequest(BaseModel):
    email: EmailStr = pii_field()
    password: str = Field(min_length=1)
    company_id: uuid.UUID | None = None  # defaults to the user's default company


class OtpRequestIn(BaseModel):
    """``POST /auth/otp/request``. An Indian 10-digit number gets +91; others need their country code."""

    mobile: str = pii_field(min_length=10, max_length=20)


class OtpRequestOut(BaseModel):
    mobile: str = pii_field()  # as understood, e.g. +919812345678
    channel: str  # simulated | whatsapp
    expires_in: int  # seconds the code is good for
    resend_after: int  # seconds before another code may be asked for this number
    simulated: bool
    # Development simulation only: the code, for the app to show, because no message is sent. Null
    # when codes really go out, and null in simulation when no account has this number confirmed.
    simulated_code: str | None = None
    message: str


class OtpVerifyIn(BaseModel):
    mobile: str = pii_field(min_length=10, max_length=20)
    code: str = Field(min_length=4, max_length=8)
    company_id: uuid.UUID | None = None  # defaults to the user's default company, as for /login


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int  # seconds
    user_id: uuid.UUID
    email: EmailStr = pii_field()
    full_name: str
    company_id: uuid.UUID | None
    roles: list[str]
    # Someone else chose this person's password (team member added or reset): the app
    # sends them to choose their own before anything else.
    must_change_password: bool = False
    # Mobile only (request header `X-Client: mobile`): the browser gets this in an httpOnly cookie.
    refresh_token: str | None = None


class RefreshRequest(BaseModel):
    refresh_token: str | None = None


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


class SwitchCompanyRequest(BaseModel):
    company_id: uuid.UUID
    refresh_token: str | None = None  # mobile: the token to retire (browser: from the cookie)


# --- emailed account links (Phase 4) ----------------------------------------------------


class LinkTokenIn(BaseModel):
    token: str = Field(min_length=10, max_length=200)


class LinkEmailOut(BaseModel):
    email: str = pii_field()  # masked unless the person has just proved it


class ForgotPasswordIn(BaseModel):
    email: EmailStr = pii_field()


class ResetPasswordIn(BaseModel):
    token: str = Field(min_length=10, max_length=200)
    new_password: str = Field(min_length=8, max_length=128)


class TeamInvitePreviewOut(BaseModel):
    state: str  # open | accepted | expired
    email: str | None = pii_field(default=None)
    first_name: str | None = None
    org_name: str | None = None
    inviter: str | None = None


class AcceptInviteIn(BaseModel):
    token: str = Field(min_length=10, max_length=200)
    password: str = Field(min_length=8, max_length=128)


class SentOut(BaseModel):
    sent: bool
