"""Sign in with a one-time code to a confirmed mobile number (``POST /auth/otp/request`` and
``/auth/otp/verify``; docs/MOBILE_BACKEND_REQUIREMENTS_STATUS.md §2.8).

The number must be confirmed on the account first (``PUT /me/mobile`` then ``/me/mobile/verify``).
Codes are 6 digits, last ``OTP_CODE_MINUTES`` (5), allow ``OTP_CODE_ATTEMPTS`` (3) tries, and a new
request replaces the previous code. Only a keyed hash is stored.

Outside simulation the answer to a request is the same whether or not the number has an account,
so the endpoint cannot be used to find out who is a customer. In simulation (development only) it
says so plainly, because the code is handed back anyway.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.exceptions import AuthenticationError, ConflictError, ValidationError
from app.core.rate_limit import (
    check_account_lockout,
    clear_login_failures,
    rate_limit_otp_number,
    record_login_failure,
)
from app.models.core import AuthOtpCode, User
from app.services import otp

OFF_MESSAGE = "Sign-in by mobile number is not available yet. Sign in with your email and password."
_WRONG = "That code is wrong or has expired. Ask for a new one."


def normalise(raw: str) -> str:
    from app.services.reminders.my_settings import normalise_mobile  # noqa: PLC0415

    return normalise_mobile(raw)


def _lock_key(number: str) -> str:
    # Shares the per-account lockout with email sign-in; a number can never look like an email.
    return f"mobile:{number}"


async def _account_for(db: AsyncSession, number: str) -> User | None:
    user = await db.scalar(
        select(User).where(User.mobile == number, User.mobile_verified_at.is_not(None), User.is_active.is_(True))
    )
    return user if otp.trusted_number(user) == number else None


async def request_code(db: AsyncSession, raw: str, *, ip: str | None = None, device_id: str | None = None) -> dict:
    how = otp.channel()
    if how is None:
        raise ConflictError(OFF_MESSAGE, code="ERR_OTP_OFF")
    number = normalise(raw)
    await rate_limit_otp_number(number)
    settings = get_settings()
    now = datetime.now(UTC)
    await db.execute(
        update(AuthOtpCode)
        .where(AuthOtpCode.phone == number, AuthOtpCode.closed_at.is_(None))
        .values(closed_at=now, closed_reason="replaced")
    )
    user = await _account_for(db, number)
    simulated_code = None
    if user is not None:
        code = otp.new_code()
        db.add(AuthOtpCode(
            phone=number, user_id=user.id, purpose="sign_in", code_hash=otp.code_hash(number, code), channel=how,
            expires_at=now + timedelta(minutes=settings.otp_code_minutes),
            request_ip=(ip or "")[:64] or None, device_id=(device_id or "").strip()[:64] or None,
        ))
        await db.commit()
        delivery = await otp.deliver(number, code, purpose="sign_in")
        simulated_code = delivery.simulated_code
    else:
        await db.commit()

    if how == otp.SIMULATED:
        message = (
            "Simulation: no message was sent. Enter the code shown here to sign in."
            if simulated_code else
            "Simulation: no active account has this mobile number confirmed, so no code was made. "
            "Confirm the number in My reminders (or PUT /me/mobile) first."
        )
    else:
        message = "If this number is confirmed on an account, a code is on its way."
    return {
        "mobile": number,
        "channel": how,
        "expires_in": settings.otp_code_minutes * 60,
        "resend_after": settings.otp_resend_seconds,
        "simulated": how == otp.SIMULATED,
        "simulated_code": simulated_code,
        "message": message,
    }


async def verify_code(db: AsyncSession, raw: str, code: str) -> User:
    """The person the code was sent to, or AuthenticationError (the same message for every failure)."""
    if otp.channel() is None:
        raise ConflictError(OFF_MESSAGE, code="ERR_OTP_OFF")
    number = normalise(raw)
    code = (code or "").strip()
    if not code.isdigit():
        raise ValidationError("Enter the 6-digit code", field="code")
    await check_account_lockout(_lock_key(number))
    settings = get_settings()
    now = datetime.now(UTC)
    row = await db.scalar(
        select(AuthOtpCode)
        .where(AuthOtpCode.phone == number, AuthOtpCode.purpose == "sign_in", AuthOtpCode.closed_at.is_(None))
        .order_by(AuthOtpCode.creation.desc())
        .limit(1)
        .with_for_update()
    )
    if row is None or row.expires_at <= now:
        await db.rollback()
        await record_login_failure(_lock_key(number))
        raise AuthenticationError(_WRONG)
    row.attempts += 1
    if not otp.same_code(row.code_hash, number, code):
        if row.attempts >= settings.otp_code_attempts:
            row.closed_at, row.closed_reason = now, "attempts"
        await db.commit()
        await record_login_failure(_lock_key(number))
        raise AuthenticationError(_WRONG)
    row.closed_at, row.closed_reason = now, "used"
    user = await db.get(User, row.user_id)
    if user is None or otp.trusted_number(user) != number:
        # The number was removed or moved to someone else after the code went out.
        await db.commit()
        raise AuthenticationError(_WRONG)
    if not user.is_active:
        await db.commit()
        raise AuthenticationError("User account is disabled")
    user.last_login = now
    await db.commit()
    await clear_login_failures(_lock_key(number))
    return user
