"""Single-purpose links we email (``app/models/email_action.py``).

Every function here takes an **unscoped** session (``get_isolated_db``). A token has to be
found before anyone knows whose tenant is involved, and the consent path switches tenant
context part-way through, after which a scoped session could no longer see the token row.
So the caller claims or stamps the token first, then sets tenant context.

Security, in one place (docs/CA_CS_ADVISOR_CONSENT_PLAN.md §3.4, §10):

* 32 random bytes, URL-safe; only the SHA-256 is stored;
* one purpose, one subject, one recipient email; expiry; single use on decision;
  revoked on resend or withdrawal;
* every failure reads the same, so a guesser learns nothing about why a token failed.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from datetime import UTC, datetime, timedelta

from fastapi import Request
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.exceptions import AppError, ValidationError
from app.models.email_action import EmailActionEvent, EmailActionToken

TOKEN_BYTES = 32
CODE_TTL = timedelta(minutes=10)
CODE_ATTEMPTS = 5
CODES_PER_HOUR = 5


class EmailLinkInvalid(AppError):
    """Deliberately vague: whether a link never existed, expired, was replaced or was
    used is not something a guesser should learn. The page explains the possibilities."""

    status_code = 404
    code = "ERR_EMAIL_LINK_INVALID"


def hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


async def issue(
    db: AsyncSession,
    *,
    purpose: str,
    subject_id: uuid.UUID,
    recipient_email: str,
    company_id: uuid.UUID | None,
    expires_at: datetime,
    created_by: uuid.UUID | None,
) -> tuple[EmailActionToken, str]:
    """Create a token and return it with its raw value. The raw value exists only in the
    email; a caller that loses it issues another."""
    raw = secrets.token_urlsafe(TOKEN_BYTES)
    token = EmailActionToken(
        purpose=purpose,
        subject_id=subject_id,
        recipient_email=recipient_email.strip().lower(),
        company_id=company_id,
        token_hash=hash_token(raw),
        expires_at=expires_at,
        created_by=created_by,
    )
    db.add(token)
    await db.flush()
    return token, raw


async def find(db: AsyncSession, raw: str, purpose: str) -> EmailActionToken:
    """The token, if it exists and has this purpose. Says nothing yet about whether it is
    still usable, so a used or expired link can still show what became of the request."""
    if not raw or len(raw) > 200:
        raise EmailLinkInvalid("This link is not valid.")
    token = await db.scalar(select(EmailActionToken).where(EmailActionToken.token_hash == hash_token(raw)))
    if token is None or token.purpose != purpose:
        raise EmailLinkInvalid("This link is not valid.")
    return token


def usable(token: EmailActionToken) -> bool:
    return token.used_at is None and token.revoked_at is None and token.expires_at > datetime.now(UTC)


async def record(
    db: AsyncSession,
    token: EmailActionToken | None,
    event: str,
    *,
    request: Request | None = None,
    user_id: uuid.UUID | None = None,
    payload: dict | None = None,
) -> None:
    if token is None:  # an in-app answer to a request whose emailed link this user never had
        return
    db.add(
        EmailActionEvent(
            company_id=token.company_id,
            token_id=token.id,
            event=event,
            user_id=user_id,
            ip_address=(request.client.host if request and request.client else None),
            user_agent=(request.headers.get("user-agent", "")[:300] if request else None),
            payload=payload,
        )
    )
    await db.flush()


async def close_subject(db: AsyncSession, subject_id: uuid.UUID, purpose: str, *, used: bool) -> None:
    """Spend (``used``) or revoke every open token for a subject, once it is decided,
    withdrawn or replaced. A reminder can leave several open links; none must outlive
    the decision."""
    now = datetime.now(UTC)
    values = {"used_at": now} if used else {"revoked_at": now}
    await db.execute(
        update(EmailActionToken)
        .where(
            EmailActionToken.subject_id == subject_id,
            EmailActionToken.purpose == purpose,
            EmailActionToken.used_at.is_(None),
            EmailActionToken.revoked_at.is_(None),
        )
        .values(**values)
    )


def expiry(days: int, *, cap: datetime | None = None) -> datetime:
    """``days`` from now, never later than ``cap`` (a link must not outlive its request)."""
    at = datetime.now(UTC) + timedelta(days=days)
    return min(at, cap) if cap else at


# --- one-time codes (Phase 4, plan D2) --------------------------------------------------


class CodeInvalid(AppError):
    status_code = 422
    code = "ERR_CODE_INVALID"


def _code_hash(token_id: uuid.UUID, code: str) -> str:
    """Keyed with the app secret and the row's own id. Six digits are a million guesses, so a
    plain SHA-256 copied out of the database would be undone in a moment. Keyed, it is not.
    The row id makes every hash unique, as the token_hash index requires."""
    key = get_settings().secret_key.encode("utf-8")
    return hmac.new(key, f"{token_id}:{code}".encode(), hashlib.sha256).hexdigest()


async def issue_code(
    db: AsyncSession,
    *,
    purpose: str,
    subject_id: uuid.UUID,
    recipient_email: str,
    company_id: uuid.UUID | None,
    created_by: uuid.UUID | None,
) -> tuple[EmailActionToken, str]:
    """A 6-digit code for ``subject_id``, valid 10 minutes. Any earlier open code for the
    same person and subject stops working. At most five codes an hour."""
    recipient = recipient_email.strip().lower()
    recent = await db.scalar(
        select(func.count(EmailActionToken.id)).where(
            EmailActionToken.subject_id == subject_id,
            EmailActionToken.purpose == purpose,
            EmailActionToken.recipient_email == recipient,
            EmailActionToken.creation > datetime.now(UTC) - timedelta(hours=1),
        )
    )
    if (recent or 0) >= CODES_PER_HOUR:
        raise ValidationError("Too many codes were asked for. Wait an hour, or use the link in the email.")
    await db.execute(
        update(EmailActionToken)
        .where(
            EmailActionToken.subject_id == subject_id,
            EmailActionToken.purpose == purpose,
            EmailActionToken.recipient_email == recipient,
            EmailActionToken.used_at.is_(None),
            EmailActionToken.revoked_at.is_(None),
        )
        .values(revoked_at=datetime.now(UTC))
    )
    code = f"{secrets.randbelow(10**6):06d}"
    token_id = uuid.uuid4()
    token = EmailActionToken(
        id=token_id,
        purpose=purpose,
        subject_id=subject_id,
        recipient_email=recipient,
        company_id=company_id,
        token_hash=_code_hash(token_id, code),
        expires_at=datetime.now(UTC) + CODE_TTL,
        created_by=created_by,
    )
    db.add(token)
    await db.flush()
    return token, code


async def check_code(
    db: AsyncSession, *, purpose: str, subject_id: uuid.UUID, recipient_email: str, code: str
) -> EmailActionToken:
    """Spend the open code if ``code`` matches; otherwise count the try. Five wrong tries end
    the code. A wrong try is committed before the error is raised, so it cannot be undone by
    the caller's rollback."""
    token = await db.scalar(
        select(EmailActionToken)
        .where(
            EmailActionToken.subject_id == subject_id,
            EmailActionToken.purpose == purpose,
            EmailActionToken.recipient_email == recipient_email.strip().lower(),
            EmailActionToken.used_at.is_(None),
            EmailActionToken.revoked_at.is_(None),
        )
        .order_by(EmailActionToken.creation.desc())
        .limit(1)
        .with_for_update()
    )
    if token is None or token.expires_at <= datetime.now(UTC):
        raise CodeInvalid("This code has expired. Ask for a new one.")
    given = "".join(ch for ch in (code or "") if ch.isdigit())
    if len(given) == 6 and hmac.compare_digest(_code_hash(token.id, given), token.token_hash):
        token.used_at = datetime.now(UTC)
        await db.flush()
        return token
    token.attempts += 1
    left = CODE_ATTEMPTS - token.attempts
    if left <= 0:
        token.revoked_at = datetime.now(UTC)
    await record(db, token, "code_wrong", payload={"attempts": token.attempts})
    await db.commit()
    if left <= 0:
        raise CodeInvalid("That code was wrong too many times. Ask for a new one.")
    raise CodeInvalid(f"That code is not right. {left} {'try' if left == 1 else 'tries'} left.")
