"""Links we email about a person's own account (docs/CA_CS_ADVISOR_CONSENT_PLAN.md, Phase 4).

Three purposes, on the token table built for consent links (``email_tokens``):

* ``verify_email``: sent after sign-up. Opening it proves the address. A practice must have
  proved it before it can email requests to businesses (plan §10, spam).
* ``reset_password``: "Forgot password?" on the sign-in page, or sent by an owner or partner
  for a team member. Valid one hour, once.
* ``team_invite``: an owner or partner adds someone without choosing a password for them.
  The person sets their own from the link and is signed in. This closes
  CA_CS_CLIENT_ONBOARDING_PLAN.md §13.4 (passwords handed over by hand).

The same rules as the consent link: 32 random bytes, only the SHA-256 stored, the raw value in
the URL fragment and sent in a request body, one purpose and one recipient, and every use
recorded in ``email_action_events``. Public routes never say whether an address has an
account.

Sessions: every function here takes an **unscoped** session (``get_isolated_db``), except
``send_team_invite``, which runs in the inviting organisation's tenant session. Tokens for
verification and reset belong to no company (``company_id`` is null), so only an unscoped
session can see them.
"""

from __future__ import annotations

import secrets
import uuid
from datetime import UTC, datetime, timedelta

from fastapi import Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import PermissionDeniedError, ValidationError
from app.core.logging import get_logger
from app.core.notifications import send_email
from app.core.security import CurrentUser, hash_password
from app.models.core import Company, User
from app.models.email_action import EmailActionToken
from app.services import account_emails as emails
from app.services import auth_sessions, email_tokens
from app.services.audit import log_audit
from app.services.practice import advisor_text as words

logger = get_logger(__name__)

VERIFY = "verify_email"
RESET = "reset_password"
INVITE = "team_invite"
VERIFY_TTL_DAYS = 3
RESET_TTL = timedelta(hours=1)
INVITE_TTL_DAYS = 7
COOLDOWN = timedelta(minutes=2)


class EmailNotVerified(PermissionDeniedError):
    code = "ERR_EMAIL_NOT_VERIFIED"


def _now() -> datetime:
    return datetime.now(UTC)


async def _recently_sent(db: AsyncSession, subject_id: uuid.UUID, purpose: str) -> bool:
    last = await db.scalar(
        select(func.max(EmailActionToken.creation)).where(
            EmailActionToken.subject_id == subject_id, EmailActionToken.purpose == purpose
        )
    )
    return last is not None and last > _now() - COOLDOWN


async def _deliver(
    db: AsyncSession, user: User, subject: str, html: str, text: str, *, company_id: uuid.UUID | None
) -> bool:
    """Send, and log the email under the person's organisation where there is one.
    ``email_logs`` is company-isolated, so an email about an account that belongs to no
    company (the platform admin) is sent without a log row; its event trail still has it."""
    if company_id is not None:
        from app.services.practice.access_requests import _send_as  # noqa: PLC0415 — avoids a cycle

        log = await _send_as(db, company_id, to=[user.email], subject=subject, body=html, html=True,
                             text_body=text, reference_doctype="User", reference_id=user.id)
        return log.status == "Sent"
    error = await send_email([user.email], subject, html, html=True, text_body=text)
    if error:
        logger.warning("account_email_failed", user_id=str(user.id), error=error)
    return error is None


async def _user_for(db: AsyncSession, token: EmailActionToken) -> User:
    user = await db.get(User, token.subject_id)
    if user is None or not user.is_active or user.email.lower() != token.recipient_email:
        raise email_tokens.EmailLinkInvalid("This link is not valid.")
    return user


# --- verify the address ---------------------------------------------------------------


async def send_verification(db: AsyncSession, user_id: uuid.UUID, *, force: bool = False) -> bool:
    """Email a confirmation link, unless the address is proved already. Earlier links stop
    working. ``force`` skips the two-minute cool-down (sign-up sends the first one)."""
    user = await db.get(User, user_id)
    if user is None or user.email_verified_at is not None:
        return False
    if not force and await _recently_sent(db, user.id, VERIFY):
        raise ValidationError("We sent a link a moment ago. Check your inbox, or try again in a couple of minutes.")
    await email_tokens.close_subject(db, user.id, VERIFY, used=False)
    token, raw = await email_tokens.issue(
        db, purpose=VERIFY, subject_id=user.id, recipient_email=user.email, company_id=None,
        expires_at=email_tokens.expiry(VERIFY_TTL_DAYS), created_by=user.id,
    )
    subject, html, text = emails.verify_email(first_name=user.first_name, url=emails.link("verify-email", raw),
                                              expires=token.expires_at)
    sent = await _deliver(db, user, subject, html, text, company_id=user.default_company_id)
    await email_tokens.record(db, token, "sent" if sent else "send_failed")
    await db.commit()
    return sent


async def verify(db: AsyncSession, raw: str, request: Request | None = None) -> str:
    """Prove the address. Returns it masked. A link opened again after it worked still says
    the address is confirmed, which is what the person wants to know."""
    token = await email_tokens.find(db, raw, VERIFY)
    user = await _user_for(db, token)
    if user.email_verified_at is not None:
        return words.mask_email(user.email)
    if not email_tokens.usable(token):
        raise email_tokens.EmailLinkInvalid(
            "This link has expired or was replaced. Sign in and ask for a new one.")
    user.email_verified_at = _now()
    await email_tokens.close_subject(db, user.id, VERIFY, used=True)
    await email_tokens.record(db, token, "verified", request=request, user_id=user.id)
    await db.commit()
    return words.mask_email(user.email)


async def require_verified(db: AsyncSession, user_id: uuid.UUID, action: str) -> None:
    user = await db.get(User, user_id)
    if user is None or user.email_verified_at is None:
        raise EmailNotVerified(
            f"Confirm your email address before you {action}: open the link we emailed you, or use "
            "Email me a link in the bar at the top of the page.")


# --- reset the password ---------------------------------------------------------------


async def request_reset(db: AsyncSession, email: str, *, requested_by: uuid.UUID | None = None) -> bool:
    """Email a reset link to ``email`` if it belongs to an active account. The public route
    answers the same either way. A second request within two minutes is quietly ignored."""
    user = await db.scalar(select(User).where(func.lower(User.email) == email.strip().lower()))
    if user is None or not user.is_active:
        return False
    if await _recently_sent(db, user.id, RESET):
        return False
    await email_tokens.close_subject(db, user.id, RESET, used=False)
    token, raw = await email_tokens.issue(
        db, purpose=RESET, subject_id=user.id, recipient_email=user.email, company_id=None,
        expires_at=_now() + RESET_TTL, created_by=requested_by or user.id,
    )
    subject, html, text = emails.reset_password(first_name=user.first_name, url=emails.link("reset-password", raw),
                                                expires=token.expires_at)
    sent = await _deliver(db, user, subject, html, text, company_id=user.default_company_id)
    await email_tokens.record(db, token, "sent" if sent else "send_failed",
                              payload={"by_admin": True} if requested_by else None)
    await db.commit()
    return sent


async def reset_preview(db: AsyncSession, raw: str) -> str:
    token = await email_tokens.find(db, raw, RESET)
    if not email_tokens.usable(token):
        raise email_tokens.EmailLinkInvalid("This link has expired or was already used. Ask for a new one.")
    user = await _user_for(db, token)
    return words.mask_email(user.email)


async def reset(db: AsyncSession, raw: str, new_password: str, request: Request | None = None) -> str:
    """Set the new password, sign the account out everywhere, and spend the link. Holding the
    link also proves the address. Returns the email (for the sign-in page)."""
    token = await email_tokens.find(db, raw, RESET)
    if not email_tokens.usable(token):
        raise email_tokens.EmailLinkInvalid("This link has expired or was already used. Ask for a new one.")
    user = await _user_for(db, token)
    user.hashed_password = hash_password(new_password)
    user.must_change_password = False
    if user.email_verified_at is None:
        user.email_verified_at = _now()
    await auth_sessions.revoke_all_for_user(db, user.id, reason="password_reset_by_link")
    await email_tokens.close_subject(db, user.id, RESET, used=True)
    await email_tokens.record(db, token, "password_reset", request=request, user_id=user.id)
    await log_audit(db, doctype="User", document_id=user.id, action="UPDATE", user_id=user.id,
                    company_id=user.default_company_id, data_after={"password_reset_by_link": True})
    await db.commit()
    return user.email


# --- team invitations -----------------------------------------------------------------


def unusable_password() -> str:
    """A password nobody knows, for an invited member until they choose their own."""
    return secrets.token_urlsafe(32)


async def send_team_invite(
    db: AsyncSession, member: User, company_id: uuid.UUID, inviter: CurrentUser, *, profile: str, note: str
) -> bool:
    """``db`` is the inviting organisation's tenant session. Earlier invitations stop working."""
    await email_tokens.close_subject(db, member.id, INVITE, used=False)
    token, raw = await email_tokens.issue(
        db, purpose=INVITE, subject_id=member.id, recipient_email=member.email, company_id=company_id,
        expires_at=email_tokens.expiry(INVITE_TTL_DAYS), created_by=inviter.id,
    )
    me = await db.get(User, inviter.id)
    org = await db.get(Company, company_id)
    subject, html, text = emails.team_invite(
        first_name=member.first_name, inviter=me.full_name if me else "Your colleague",
        org_name=org.company_name if org else "your organisation", profile=profile, profile_note=note,
        url=emails.link("join", raw), expires=token.expires_at,
    )
    from app.services.email import send_document_email  # noqa: PLC0415

    log = await send_document_email(db, company_id=company_id, to=[member.email], subject=subject, body=html,
                                    html=True, text_body=text, reference_doctype="User", reference_id=member.id,
                                    user_id=inviter.id)
    sent = log.status == "Sent"
    await email_tokens.record(db, token, "sent" if sent else "send_failed")
    return sent


async def invite_states(db: AsyncSession, company_id: uuid.UUID) -> dict[uuid.UUID, str]:
    """For each member invited by link who has not accepted: ``pending`` or ``expired``.
    ``db`` is the organisation's tenant session, which sees its own invitations only."""
    rows = (
        await db.execute(
            select(EmailActionToken.subject_id, EmailActionToken.used_at, EmailActionToken.revoked_at,
                   EmailActionToken.expires_at)
            .where(EmailActionToken.company_id == company_id, EmailActionToken.purpose == INVITE)
        )
    ).all()
    now = _now()
    by_member: dict[uuid.UUID, list] = {}
    for r in rows:
        by_member.setdefault(r.subject_id, []).append(r)
    out: dict[uuid.UUID, str] = {}
    for member_id, tokens in by_member.items():
        if any(t.used_at is not None for t in tokens):
            continue  # accepted
        live = any(t.revoked_at is None and t.expires_at > now for t in tokens)
        out[member_id] = "pending" if live else "expired"
    return out


async def invite_preview(db: AsyncSession, raw: str, request: Request | None = None) -> dict:
    token = await email_tokens.find(db, raw, INVITE)
    if token.used_at is not None:
        return {"state": "accepted"}
    if not email_tokens.usable(token):
        return {"state": "expired"}
    user = await _user_for(db, token)
    org = await db.get(Company, token.company_id) if token.company_id else None
    inviter = await db.get(User, token.created_by) if token.created_by else None
    await email_tokens.record(db, token, "opened", request=request)
    await db.commit()
    return {
        "state": "open",
        "email": user.email,
        "first_name": user.first_name,
        "org_name": org.company_name if org else "",
        "inviter": inviter.full_name if inviter else None,
    }


async def accept_invite(db: AsyncSession, raw: str, password: str, request: Request | None = None) -> User:
    """Set the member's own password from the invitation. Holding the link proves the address,
    so they are signed in at once (the route issues the session)."""
    token = await email_tokens.find(db, raw, INVITE)
    if not email_tokens.usable(token):
        raise email_tokens.EmailLinkInvalid(
            "This invitation has expired or was already used. Ask whoever invited you to send it again.")
    user = await _user_for(db, token)
    user.hashed_password = hash_password(password)
    user.must_change_password = False
    user.email_verified_at = user.email_verified_at or _now()
    user.last_login = _now()
    await auth_sessions.revoke_all_for_user(db, user.id, reason="invitation_accepted")
    await email_tokens.close_subject(db, user.id, INVITE, used=True)
    await email_tokens.record(db, token, "accepted", request=request, user_id=user.id)
    await log_audit(db, doctype="Team Member", document_id=user.id, action="UPDATE", user_id=user.id,
                    company_id=token.company_id, data_after={"invitation_accepted": True})
    await db.commit()
    from app.services.reminders import alerts  # noqa: PLC0415

    await alerts.invite_accepted(token.company_id, user.full_name, user.id)
    return user
