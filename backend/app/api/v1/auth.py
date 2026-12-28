"""Auth endpoints: JWT login / refresh / logout / me / switch-company."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.exceptions import AppError, AuthenticationError, PermissionDeniedError, ValidationError
from app.core.permissions import get_user_roles
from app.core.rate_limit import (
    check_account_lockout,
    clear_login_failures,
    rate_limit_email_link,
    rate_limit_login,
    rate_limit_otp_request,
    rate_limit_refresh,
    record_login_failure,
)
from app.core.security import (
    CurrentUser,
    create_access_token,
    get_current_user,
    get_tenant_db,
    hash_password,
    verify_password,
)
from app.core.database import async_session_factory, get_db, get_isolated_db, set_company_context
from app.models.core import User
from app.schemas.auth import (
    AcceptInviteIn,
    ChangePasswordRequest,
    ForgotPasswordIn,
    LinkEmailOut,
    LinkTokenIn,
    LoginRequest,
    OtpRequestIn,
    OtpRequestOut,
    OtpVerifyIn,
    RefreshRequest,
    ResetPasswordIn,
    SentOut,
    SwitchCompanyRequest,
    TeamInvitePreviewOut,
    TokenResponse,
)
from app.schemas.common import MessageResponse
from app.schemas.organisation import MyAccessOut, SignupIn, SignupOptions
from app.schemas.core import UserResponse
from app.services import account_links, auth_sessions, otp_login, user as user_service
from app.services import organisation as organisation_service
from app.services.secretarial import engagement as engagement_service

router = APIRouter(prefix="/auth", tags=["auth"])


def _is_mobile(request: Request) -> bool:
    """The native app says so with ``X-Client: mobile``; it has no cookie jar to lean on."""
    return request.headers.get("x-client", "").lower() == "mobile"


def _set_refresh_cookie(request: Request, response: Response, token: str) -> str | None:
    """Browser: the refresh token goes in an httpOnly cookie and nothing is returned.
    Mobile (``X-Client: mobile``): no cookie; the token is returned to be put in the body
    and kept in the Keychain / Keystore."""
    if _is_mobile(request):
        return token
    settings = get_settings()
    response.set_cookie(
        key=settings.refresh_cookie_name,
        value=token,
        httponly=True,
        secure=settings.refresh_cookie_secure,
        samesite="lax",
        max_age=settings.refresh_token_expire_days * 24 * 3600,
        path="/api/v1/auth",
    )
    return None


def _presented_refresh_token(request: Request, body_token: str | None) -> str | None:
    """The refresh token a caller presents: the cookie (browser) or the body (mobile)."""
    return request.cookies.get(get_settings().refresh_cookie_name) or body_token


async def _company_for_session(db: AsyncSession, user: User, requested) -> object:
    """The company a new session is scoped to.

    The token's ``company_id`` is what ``get_tenant_db`` hands to RLS, so it must be a
    company the user actually holds a role in. A company asked for explicitly without
    one is refused (as ``/switch-company`` already did); a stale *default* company falls
    back to no company rather than a token that is inside it with no roles
    (docs/SECURITY_AUDIT_2026-11-13.md C1).
    """
    company_id = requested or user.default_company_id
    if company_id is None or await get_user_roles(db, user.id, company_id):
        return company_id
    if requested:
        raise PermissionDeniedError("You do not have access to this company")
    return None


async def _token_response(
    db: AsyncSession, user: User, company_id, acting_company_id=None, refresh_token: str | None = None
) -> TokenResponse:
    roles = await get_user_roles(db, user.id, company_id)
    settings = get_settings()
    return TokenResponse(
        access_token=create_access_token(user.id, user.email, company_id, roles, acting_company_id),
        expires_in=settings.access_token_expire_minutes * 60,
        user_id=user.id,
        email=user.email,
        full_name=user.full_name,
        company_id=company_id,
        roles=roles,
        must_change_password=bool(getattr(user, "must_change_password", False)),
        refresh_token=refresh_token,
    )


@router.get(
    "/signup-options",
    response_model=SignupOptions,
    summary="Whether self sign-up is open",
    description="Public. `code_required` means the sign-up form must ask for a sign-up code.",
)
async def signup_options() -> SignupOptions:
    open_, code_required = organisation_service.signup_options()
    return SignupOptions(open=open_, code_required=code_required)


@router.post(
    "/signup",
    response_model=TokenResponse,
    status_code=201,
    summary="Create an organisation and sign in",
    description="Public. Creates a business or a practice (CA / CS / both) with its first "
    "administrator, then signs them in exactly like `/login`. Gated by SIGNUP_ENABLED and, "
    "when set, SIGNUP_CODE. `mobile` (optional, 10 digits or E.164) is saved unconfirmed: it signs "
    "the person in by code only after `PUT /me/mobile` + `/me/mobile/verify`. 422 on `mobile` if it "
    "is not a mobile number.",
    dependencies=[Depends(rate_limit_login)],
)
async def signup(
    payload: SignupIn, request: Request, response: Response, db: Annotated[AsyncSession, Depends(get_db)]
) -> TokenResponse:
    user, company = await organisation_service.signup(db, payload)
    if payload.practice_invite_token:
        # Signed up from a business's invitation: take its request into this practice's inbox.
        # A request that closed meanwhile does not undo the sign-up; the invite page says why.
        try:
            await organisation_service.claim_practice_invite(payload.practice_invite_token, user, company.id)
        except AppError:
            pass
    if user.email_verified_at is None:
        # Its own unscoped session: the token belongs to no company. A failed send never
        # undoes the sign-up; the banner in the app offers the link again.
        try:
            async with async_session_factory() as session:
                await account_links.send_verification(session, user.id, force=True)
        except Exception:  # noqa: BLE001
            pass
    token = await auth_sessions.issue_refresh_token(db, user.id)
    rt = _set_refresh_cookie(request, response, token)
    return await _token_response(db, user, company.id, refresh_token=rt)


@router.post(
    "/login",
    response_model=TokenResponse,
    summary="Log in with email and password",
    description="Returns a short-lived access token in the body and sets the "
    "long-lived refresh token as an httpOnly cookie.",
    dependencies=[Depends(rate_limit_login)],
)
async def login(
    payload: LoginRequest, request: Request, response: Response, db: Annotated[AsyncSession, Depends(get_db)]
) -> TokenResponse:
    await check_account_lockout(payload.email)
    try:
        user = await user_service.authenticate(db, payload.email, payload.password)
    except AuthenticationError:
        await record_login_failure(payload.email)
        raise
    await clear_login_failures(payload.email)
    company_id = await _company_for_session(db, user, payload.company_id)
    token = await auth_sessions.issue_refresh_token(db, user.id)
    rt = _set_refresh_cookie(request, response, token)
    return await _token_response(db, user, company_id, refresh_token=rt)


_OTP_NOTE = (
    "While `OTP_DELIVERY` is `simulated` (development only) no message is sent and the code is "
    "returned in `simulated_code`, so the app can show it and the person copies it in. When real "
    "sending is switched on, `simulated_code` is always null and nothing else changes. 409 "
    "`ERR_OTP_OFF` when codes cannot be sent at all."
)


@router.post(
    "/otp/request",
    response_model=OtpRequestOut,
    summary="Sign in by mobile number: ask for a code",
    description="Public. Sends a 6-digit code to a mobile number that is confirmed on an account "
    "(`PUT /me/mobile`). The code lasts `expires_in` seconds and allows 3 tries; asking again "
    "replaces it, at most one a minute and 5 an hour per number. Outside simulation the answer is "
    "the same whether or not the number has an account. " + _OTP_NOTE,
    dependencies=[Depends(rate_limit_otp_request)],
)
async def otp_request(
    payload: OtpRequestIn, request: Request, db: Annotated[AsyncSession, Depends(get_db)]
) -> OtpRequestOut:
    return OtpRequestOut(**await otp_login.request_code(
        db, payload.mobile, ip=request.client.host if request.client else None,
        device_id=request.headers.get("x-device-id"),
    ))


@router.post(
    "/otp/verify",
    response_model=TokenResponse,
    summary="Sign in by mobile number: enter the code",
    description="Public. Same answer as `/login`, including `X-Client: mobile` (refresh token in "
    "the body, no cookie). A wrong or expired code is 401 with the same message every time; five "
    "failures for one number lock it for the lockout window, as for an email. " + _OTP_NOTE,
    dependencies=[Depends(rate_limit_login)],
)
async def otp_verify(
    payload: OtpVerifyIn, request: Request, response: Response, db: Annotated[AsyncSession, Depends(get_db)]
) -> TokenResponse:
    user = await otp_login.verify_code(db, payload.mobile, payload.code)
    company_id = await _company_for_session(db, user, payload.company_id)
    token = await auth_sessions.issue_refresh_token(db, user.id)
    rt = _set_refresh_cookie(request, response, token)
    return await _token_response(db, user, company_id, refresh_token=rt)


@router.post(
    "/refresh",
    response_model=TokenResponse,
    summary="Refresh the access token",
    description="Reads the refresh token from the httpOnly cookie (browser) or from the body "
    "`{\"refresh_token\": ...}` (mobile, with header `X-Client: mobile`), rotates it, and returns a "
    "fresh access token; for mobile the new refresh token is in the response body. Reusing an "
    "already-rotated refresh token revokes every session for the account.",
    dependencies=[Depends(rate_limit_refresh)],
)
async def refresh(
    request: Request,
    response: Response,
    db: Annotated[AsyncSession, Depends(get_db)],
    payload: RefreshRequest | None = None,
) -> TokenResponse:
    refresh_token = _presented_refresh_token(request, payload.refresh_token if payload else None)
    if not refresh_token:
        raise AuthenticationError("Missing refresh token")
    new_token, user_id = await auth_sessions.rotate_refresh_token(db, refresh_token)
    user = await user_service.get_user(db, user_id)
    rt = _set_refresh_cookie(request, response, new_token)
    return await _token_response(db, user, await _company_for_session(db, user, None), refresh_token=rt)


@router.post(
    "/change-password",
    response_model=TokenResponse,
    summary="Change your own password",
    description="Needs the current password. Signs the account out everywhere else (every "
    "other refresh token is revoked) and returns a fresh session for this one. Clears "
    "`must_change_password`.",
    dependencies=[Depends(rate_limit_login)],
)
async def change_password(
    payload: ChangePasswordRequest,
    request: Request,
    response: Response,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> TokenResponse:
    user = await user_service.get_user(db, current_user.id)
    if not verify_password(payload.current_password, user.hashed_password):
        raise ValidationError("Your current password is not right", field="current_password")
    if payload.new_password == payload.current_password:
        raise ValidationError("Choose a password different from the current one", field="new_password")
    user.hashed_password = hash_password(payload.new_password)
    user.must_change_password = False
    await auth_sessions.revoke_all_for_user(db, user.id, reason="password_changed")
    await db.commit()
    token = await auth_sessions.issue_refresh_token(db, user.id)
    rt = _set_refresh_cookie(request, response, token)
    return await _token_response(db, user, current_user.company_id, current_user.acting_company_id, refresh_token=rt)


@router.post(
    "/logout",
    response_model=MessageResponse,
    summary="Log out",
    description="Revokes the refresh token and clears its cookie. Access tokens "
    "simply expire (15 min).",
)
async def logout(
    request: Request,
    response: Response,
    db: Annotated[AsyncSession, Depends(get_db)],
    payload: RefreshRequest | None = None,
) -> MessageResponse:
    settings = get_settings()
    token = _presented_refresh_token(request, payload.refresh_token if payload else None)
    if token:
        await auth_sessions.revoke_refresh_token(db, token)
    response.delete_cookie(settings.refresh_cookie_name, path="/api/v1/auth")
    return MessageResponse(message="Logged out")


@router.get(
    "/me",
    response_model=UserResponse,
    summary="Current user profile",
    description="Returns the authenticated user's profile and role assignments.",
)
async def me(
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> UserResponse:
    user = await user_service.get_user(db, current_user.id)
    resp = UserResponse.model_validate(user)
    resp.role_names = sorted({r.role for r in user.roles})
    return resp


@router.post(
    "/switch-company",
    response_model=TokenResponse,
    summary="Switch the active company",
    description="Issues a new access token scoped to another company the user can access.",
)
async def switch_company(
    payload: SwitchCompanyRequest,
    request: Request,
    response: Response,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> TokenResponse:
    user = await user_service.get_user(db, current_user.id)
    roles = await get_user_roles(db, user.id, payload.company_id)
    if not roles:
        raise PermissionDeniedError("You do not have access to this company")

    # Is this a delegated visit? Answered inside the target's own RLS context,
    # which is where the engagement is visible — and which this session is about to
    # be scoped to anyway. `refresh_tokens` carries no RLS, so rotating below is
    # unaffected by the context being set here.
    await set_company_context(db, payload.company_id)
    acting_company_id = await engagement_service.acting_firm_for(db, user.id, payload.company_id)

    # Rotate rather than mint alongside: the old refresh token's session is
    # over from the caller's perspective, and leaving it live would mean two
    # concurrently valid refresh tokens for what feels like one session.
    old_token = _presented_refresh_token(request, payload.refresh_token)
    if old_token:
        await auth_sessions.revoke_refresh_token(db, old_token)
    new_token = await auth_sessions.issue_refresh_token(db, user.id)
    rt = _set_refresh_cookie(request, response, new_token)
    return await _token_response(db, user, payload.company_id, acting_company_id, refresh_token=rt)


# --- emailed account links (docs/CA_CS_ADVISOR_CONSENT_PLAN.md, Phase 4) -------------------
#
# The token travels in the request body, never in a URL. The public routes never say
# whether an address has an account.

Isolated = Annotated[AsyncSession, Depends(get_isolated_db)]


@router.post("/verify-email", response_model=LinkEmailOut, summary="Confirm your email address",
             description="Public. The link from the confirmation email. Opening it again after it worked "
             "still says the address is confirmed.")
async def verify_email(payload: LinkTokenIn, request: Request, db: Isolated) -> LinkEmailOut:
    await rate_limit_email_link(request, payload.token)
    return LinkEmailOut(email=await account_links.verify(db, payload.token, request))


@router.post("/verify-email/resend", response_model=SentOut, summary="Email me the confirmation link again",
             description="Signed in. Earlier links stop working. Nothing is sent if the address is confirmed.")
async def resend_verification(
    current_user: Annotated[CurrentUser, Depends(get_current_user)], db: Isolated
) -> SentOut:
    return SentOut(sent=await account_links.send_verification(db, current_user.id))


@router.post("/forgot-password", response_model=MessageResponse, summary="Email me a password reset link",
             description="Public. Always answers the same, whether or not the address has an account. The link "
             "works once, for one hour.", dependencies=[Depends(rate_limit_login)])
async def forgot_password(payload: ForgotPasswordIn, db: Isolated) -> MessageResponse:
    await account_links.request_reset(db, str(payload.email))
    return MessageResponse(message="If an account uses this address, we have emailed it a link to reset the password.")


@router.post("/reset-password/resolve", response_model=LinkEmailOut, summary="Which account a reset link is for",
             description="Public. The address, masked, if the link is still usable.")
async def reset_password_resolve(payload: LinkTokenIn, request: Request, db: Isolated) -> LinkEmailOut:
    await rate_limit_email_link(request, payload.token)
    return LinkEmailOut(email=await account_links.reset_preview(db, payload.token))


@router.post("/reset-password", response_model=LinkEmailOut, summary="Choose a new password from the link",
             description="Public, with the emailed link. Signs the account out everywhere; sign in with the new "
             "password.")
async def reset_password(payload: ResetPasswordIn, request: Request, db: Isolated) -> LinkEmailOut:
    await rate_limit_email_link(request, payload.token)
    email = await account_links.reset(db, payload.token, payload.new_password, request)
    await clear_login_failures(email)
    return LinkEmailOut(email=email)


@router.post("/invite/resolve", response_model=TeamInvitePreviewOut, summary="What a team invitation is for",
             description="Public. The organisation, who invited you, and the address it was sent to.")
async def invite_resolve(payload: LinkTokenIn, request: Request, db: Isolated) -> TeamInvitePreviewOut:
    await rate_limit_email_link(request, payload.token)
    return TeamInvitePreviewOut(**await account_links.invite_preview(db, payload.token, request))


@router.post("/invite/accept", response_model=TokenResponse, summary="Accept a team invitation",
             description="Public, with the emailed link. Sets your password and signs you in, exactly like "
             "`/login`.")
async def invite_accept(
    payload: AcceptInviteIn, request: Request, response: Response, db: Isolated
) -> TokenResponse:
    await rate_limit_email_link(request, payload.token)
    user = await account_links.accept_invite(db, payload.token, payload.password, request)
    user = await user_service.get_user(db, user.id)
    company_id = await _company_for_session(db, user, None)
    token = await auth_sessions.issue_refresh_token(db, user.id)
    rt = _set_refresh_cookie(request, response, token)
    return await _token_response(db, user, company_id, refresh_token=rt)


class DoctypePermissionsOut(BaseModel):
    doctype: str
    actions: list[str]


@router.get(
    "/me/access",
    response_model=MyAccessOut,
    summary="What I can use here",
    description="For the open company: whether you are an owner, your level in each module (none, lookup, "
    "view, enter, manage, full), your actions on each document type, and who to ask for more. Drives the "
    "launcher, menus and buttons; the server still checks every request.",
)
async def my_access(
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> MyAccessOut:
    return await organisation_service.my_access(db, current_user)


@router.get(
    "/permissions/{doctype}",
    response_model=DoctypePermissionsOut,
    summary="What I may do with a document type",
    description="The actions (read, write, create, submit, cancel, …) the signed-in user holds on "
    "a document type, so a screen can show only the buttons that will work.",
)
async def my_permissions(
    doctype: str,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> DoctypePermissionsOut:
    from app.core.permissions import ACTIONS, has_permission  # noqa: PLC0415

    allowed = [a for a in sorted(ACTIONS) if await has_permission(db, current_user, doctype, a)]
    return DoctypePermissionsOut(doctype=doctype, actions=allowed)
