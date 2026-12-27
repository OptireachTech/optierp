"""A practice asks a business for access by email; the owner consents through a link.

docs/CA_CS_ADVISOR_CONSENT_PLAN.md §6.3, §6.5, §8 (Phase 1). This replaces the connection
code in the practice and business screens. Underneath it is the same engagement handshake
(``services.secretarial.invitations``): a firm-side invitation whose redemption *is* the
client's consent. What changes is how the consent travels and what is kept:

* the request is emailed to the owner as a formal letter. Its link opens a consent page
  that needs the recipient's own signed-in session, so the link alone grants nothing;
* the owner may remove services, never add them (invariant 2 of the plan);
* the decision writes an immutable ``AdvisorConsent`` holding the exact text shown and the
  terms version. The same record backs the certificate both parties receive;
* nothing tells a practice whether an email belongs to an OptiERP user (invariant 7).

Sessions: practice-side functions take the practice's tenant session. Consent-side
functions take an **unscoped** session (``get_isolated_db``) because the request has to be
found before anyone knows which business it is for. ``decide`` then switches that session
to the client's tenant part-way, exactly as ``invitations.redeem_invitation`` documents.
"""

from __future__ import annotations

import secrets
import uuid
from datetime import UTC, datetime, timedelta

from fastapi import Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import async_session_factory, set_company_context
from app.core.exceptions import NotFoundError, PermissionDeniedError, ValidationError
from app.core.logging import get_logger
from app.core.pdf import PDFEngineUnavailable, html_to_pdf, render_print_format
from app.core.security import CurrentUser
from app.legal import advisor_terms
from app.models.core import Company, User, UserRole
from app.models.email_action import EmailActionToken
from app.models.practice import AdvisorConsent
from app.models.secretarial import Engagement, EngagementInvitation
from app.models.secretarial.engagement import BUSINESS_FLOWS
from app.schemas.advisor import (
    AccessRequestIn,
    AccessRequestOut,
    BusinessOptionOut,
    CodeSentOut,
    ConsentAnswer,
    ConsentDecisionIn,
    ConsentDetailsOut,
    ConsentPreviewOut,
    ConsentResultOut,
    InAppDecisionIn,
    PendingRequestOut,
    ServiceAccessOut,
)
from app.services import email_tokens
from app.services import module_flags as module_flags_service
from app.services.audit import log_audit, serialize_document
from app.services.email import send_document_email
from app.services.practice import advisor_emails as emails
from app.services.practice import advisor_text as words

logger = get_logger(__name__)

PURPOSE = "advisor_consent"
CODE_PURPOSE = "advisor_consent_otp"
_DOCTYPE = "Engagement Invitation"
REQUEST_TTL_DAYS = 14
LINK_TTL_DAYS = 7
REMIND_AFTER_DAYS = 3
DAILY_CAP = 25
RESEND_COOLDOWN = timedelta(minutes=2)

_CLOSED_MESSAGES = {
    "authorised": "This request has already been authorised.",
    "awaiting_firm": "An owner has already given consent. The request is now with the practice to accept.",
    "declined": "The practice declined this request.",
    "refused": "This request has already been declined.",
    "withdrawn": "The firm withdrew this request.",
    "expired": "This request has expired. Ask the firm to send a new one.",
    "link_expired": "This link has expired. Sign in and open Advisors to get a fresh one, or ask the firm to resend it.",
    "replaced": "A newer link was sent for this request. Use the most recent email, or sign in and open Advisors.",
}


# --- shared -------------------------------------------------------------------------


def _now() -> datetime:
    return datetime.now(UTC)


async def _user_name(db: AsyncSession, user_id: uuid.UUID | None) -> str:
    if user_id is None:
        return "the firm"
    user = await db.get(User, user_id)
    if user is None:
        return "the firm"
    return " ".join(p for p in (user.first_name, user.last_name) if p) or user.email


async def _user_email(db: AsyncSession, user_id: uuid.UUID | None) -> str | None:
    if user_id is None:
        return None
    user = await db.get(User, user_id)
    return user.email if user and user.is_active else None


async def _send_as(db: AsyncSession, company_id: uuid.UUID, **kwargs):
    """Send and log an email under ``company_id``'s tenant context. ``email_logs`` is
    company-isolated, and these emails are sent from sessions scoped to someone else (the
    client, during consent) or to nobody (the link pages, the daily job). The session's own
    context is restored afterwards."""
    previous = db.info.get("company_id") or None
    await set_company_context(db, company_id)
    try:
        return await send_document_email(db, company_id=company_id, **kwargs)
    finally:
        await set_company_context(db, uuid.UUID(previous) if previous else None)


def _out(inv: EngagementInvitation, *, letter_sent: bool | None = None) -> AccessRequestOut:
    status = inv.status
    if status == "pending" and inv.expires_at <= _now():
        status = "expired"
    return AccessRequestOut(
        id=inv.id,
        reference=words.request_reference(inv.id),
        business_name=inv.client_label,
        recipient=words.mask_email(inv.recipient_email or ""),
        services=words.ordered(inv.services or []),
        include_banking=inv.include_banking,
        status=status,
        sent_at=inv.creation,
        expires_at=inv.expires_at,
        decided_at=inv.decided_at,
        decided_reason=inv.decided_reason,
        reminded_at=inv.reminded_at,
        letter_sent=letter_sent,
    )


async def send_letter(
    db: AsyncSession, inv: EngagementInvitation, *, created_by: uuid.UUID | None, reminder: bool = False
) -> bool:
    """Issue a fresh link for ``inv`` and email the consent letter. Returns whether the
    send succeeded. A failed send is logged in ``email_logs`` and does not raise."""
    assert inv.recipient_email
    token, raw = await email_tokens.issue(
        db,
        purpose=PURPOSE,
        subject_id=inv.id,
        recipient_email=inv.recipient_email,
        company_id=inv.issued_by_company_id,
        expires_at=email_tokens.expiry(LINK_TTL_DAYS, cap=inv.expires_at),
        created_by=created_by,
    )
    subject, html, text = emails.consent_letter(
        firm_name=inv.issued_by_name or "The practice",
        firm_kind=inv.issued_by_kind,
        sender_name=await _user_name(db, inv.owner),
        services=inv.services or [],
        include_banking=inv.include_banking,
        message=inv.message,
        link=emails.consent_link(raw),
        link_expires=token.expires_at,
        reference=words.request_reference(inv.id),
        reminder=reminder,
    )
    log = await _send_as(
        db,
        inv.issued_by_company_id,
        to=[inv.recipient_email],
        subject=subject,
        body=html,
        html=True,
        text_body=text,
        reference_doctype=_DOCTYPE,
        reference_id=inv.id,
        user_id=created_by,
    )
    sent = log.status == "Sent"
    await email_tokens.record(db, token, "reminder_sent" if reminder else ("sent" if sent else "send_failed"))
    return sent


# --- practice side ------------------------------------------------------------------


async def _require_partner(db: AsyncSession, user: CurrentUser) -> uuid.UUID:
    from app.services.organisation import PRACTICE_TYPES, org_type  # noqa: PLC0415 — avoids a cycle
    from app.services.practice.assignments import is_partner  # noqa: PLC0415

    if user.company_id is None or not await is_partner(db, user, user.company_id):
        raise PermissionDeniedError("Only a partner can request access to a business")
    if await org_type(db, user.company_id) not in PRACTICE_TYPES:
        raise PermissionDeniedError("Only a CA or CS practice can request access to a business")
    return user.company_id


async def request_access(db: AsyncSession, payload: AccessRequestIn, user: CurrentUser) -> AccessRequestOut:
    from app.services.organisation import org_type  # noqa: PLC0415

    from app.services import account_links  # noqa: PLC0415
    from app.services.practice import abuse  # noqa: PLC0415

    firm_id = await _require_partner(db, user)
    await account_links.require_verified(db, user.id, "send requests to businesses")
    await abuse.require_can_send(db, firm_id)
    sent_today = await db.scalar(
        select(func.count(EngagementInvitation.id)).where(
            EngagementInvitation.issued_by_company_id == firm_id,
            EngagementInvitation.flow == "practice_request",
            EngagementInvitation.creation >= _now() - timedelta(days=1),
        )
    )
    if (sent_today or 0) >= DAILY_CAP:
        raise ValidationError(f"You can send up to {DAILY_CAP} requests a day. Try again tomorrow.")

    firm = await db.get(Company, firm_id)
    services = words.ordered(payload.services)
    inv = EngagementInvitation(
        issued_by_company_id=firm_id,
        issued_by_name=firm.company_name if firm else None,
        issued_by_kind=await org_type(db, firm_id),
        side="firm",
        flow="practice_request",
        services=services,
        recipient_email=str(payload.email).strip().lower(),
        client_label=(payload.business_name or "").strip() or None,
        message=(payload.message or "").strip() or None,
        expires_at=_now() + timedelta(days=REQUEST_TTL_DAYS),
        status="pending",
        owner=user.id,
        modified_by=user.id,
        **words.terms_for(services, payload.include_banking),
    )
    db.add(inv)
    await db.flush()
    await log_audit(db, doctype=_DOCTYPE, document_id=inv.id, action="INSERT", user_id=user.id,
                    company_id=firm_id, data_after=serialize_document(inv))
    sent = await send_letter(db, inv, created_by=user.id)
    await db.commit()
    from app.services.reminders import alerts  # noqa: PLC0415

    await alerts.consent_requested(inv.id)
    return _out(inv, letter_sent=sent)


async def list_requests(db: AsyncSession, user: CurrentUser) -> list[AccessRequestOut]:
    firm_id = await _require_partner(db, user)
    rows = (
        await db.scalars(
            select(EngagementInvitation)
            .where(EngagementInvitation.issued_by_company_id == firm_id,
                   EngagementInvitation.flow == "practice_request")
            .order_by(EngagementInvitation.creation.desc())
            .limit(200)
        )
    ).all()
    return [_out(r) for r in rows]


async def _own_request(db: AsyncSession, firm_id: uuid.UUID, invitation_id: uuid.UUID) -> EngagementInvitation:
    inv = await db.get(EngagementInvitation, invitation_id)
    if inv is None or inv.issued_by_company_id != firm_id or inv.flow != "practice_request":
        raise NotFoundError("Request not found")
    return inv


def _require_open(inv: EngagementInvitation) -> None:
    if inv.status != "pending" or inv.expires_at <= _now():
        raise ValidationError("This request is no longer open. Send a new one if you still need access.")


async def resend(db: AsyncSession, invitation_id: uuid.UUID, user: CurrentUser) -> AccessRequestOut:
    from app.services.practice import abuse  # noqa: PLC0415

    firm_id = await _require_partner(db, user)
    inv = await _own_request(db, firm_id, invitation_id)
    _require_open(inv)
    await abuse.require_can_send(db, firm_id)
    await _cooldown(db, inv.id)
    await email_tokens.close_subject(db, inv.id, PURPOSE, used=False)
    sent = await send_letter(db, inv, created_by=user.id)
    await db.commit()
    from app.services.reminders import alerts  # noqa: PLC0415

    await alerts.consent_requested(inv.id)
    return _out(inv, letter_sent=sent)


async def withdraw(db: AsyncSession, invitation_id: uuid.UUID, user: CurrentUser) -> AccessRequestOut:
    from app.services.secretarial import invitations as invitation_service  # noqa: PLC0415

    firm_id = await _require_partner(db, user)
    inv = await _own_request(db, firm_id, invitation_id)
    await invitation_service.withdraw(db, inv.id, user)
    await email_tokens.close_subject(db, inv.id, PURPOSE, used=False)
    await db.commit()
    return _out(inv)


async def _cooldown(db: AsyncSession, invitation_id: uuid.UUID) -> None:
    last = await db.scalar(
        select(func.max(EmailActionToken.creation)).where(
            EmailActionToken.subject_id == invitation_id, EmailActionToken.purpose == PURPOSE
        )
    )
    if last is not None and last > _now() - RESEND_COOLDOWN:
        raise ValidationError("An email was sent for this request a moment ago. Please wait a couple of minutes.")


# --- consent side (unscoped session) ------------------------------------------------


async def _load(db: AsyncSession, raw: str, *, lock: bool = False) -> tuple[EmailActionToken, EngagementInvitation]:
    token = await email_tokens.find(db, raw, PURPOSE)
    stmt = select(EngagementInvitation).where(EngagementInvitation.id == token.subject_id)
    if lock:
        stmt = stmt.with_for_update()
    inv = await db.scalar(stmt)
    if inv is None or inv.flow not in ("practice_request", *BUSINESS_FLOWS):
        raise email_tokens.EmailLinkInvalid("This link is not valid.")
    return token, inv


def _business(inv: EngagementInvitation) -> bool:
    return inv.flow in BUSINESS_FLOWS


def _firm_name(inv: EngagementInvitation) -> str:
    if _business(inv):
        return inv.addressed_to_name or inv.invited_name or "The practice"
    return inv.issued_by_name or "A practice"


def _firm_kind(inv: EngagementInvitation) -> str | None:
    return (inv.addressed_to_kind or inv.issued_by_kind) if _business(inv) else inv.issued_by_kind


def _state(token: EmailActionToken, inv: EngagementInvitation) -> str:
    if inv.status == "redeemed":
        return "authorised"
    if inv.status in ("refused", "withdrawn", "declined"):
        return inv.status
    if inv.status == "expired" or inv.expires_at <= _now():
        return "expired"
    if inv.stage == "awaiting_firm":
        return "awaiting_firm"
    if token.revoked_at is not None:
        return "replaced"
    if token.used_at is not None or token.expires_at <= _now():
        return "link_expired"
    return "open"


def _check_recipient(token: EmailActionToken, user: CurrentUser) -> None:
    if (user.email or "").strip().lower() != token.recipient_email:
        raise PermissionDeniedError(
            f"This request was sent to {words.mask_email(token.recipient_email)}. "
            "Sign in with that account to respond.",
            code="ERR_CONSENT_WRONG_ACCOUNT",
        )


async def _owned_businesses(db: AsyncSession, user_id: uuid.UUID, exclude: uuid.UUID) -> list[BusinessOptionOut]:
    """Businesses this user owns (System Manager of a ``business`` organisation). Reads each
    one's type under its own tenant context, then leaves the session unscoped again."""
    from app.services.organisation import org_type  # noqa: PLC0415

    company_ids = set(
        (
            await db.scalars(
                select(UserRole.company_id).where(
                    UserRole.user_id == user_id, UserRole.role == "System Manager", UserRole.company_id.is_not(None)
                )
            )
        ).all()
    )
    out: list[BusinessOptionOut] = []
    try:
        for cid in sorted(company_ids, key=str):
            if cid == exclude:
                continue
            await set_company_context(db, cid)
            if await org_type(db, cid) != "business":
                continue
            company = await db.get(Company, cid)
            if company is not None:
                out.append(BusinessOptionOut(company_id=cid, name=company.company_name,
                                             gstin=words.mask_gstin(company.tax_id)))
    finally:
        await set_company_context(db, None)
    return sorted(out, key=lambda b: b.name.lower())


async def preview(db: AsyncSession, raw: str, request: Request | None = None) -> ConsentPreviewOut:
    token, inv = await _load(db, raw)
    await email_tokens.record(db, token, "opened", request=request)
    await db.commit()
    return ConsentPreviewOut(
        state=_state(token, inv),  # type: ignore[arg-type]
        firm_name=_firm_name(inv),
        firm_kind=words.firm_kind_label(_firm_kind(inv)),
        recipient=words.mask_email(token.recipient_email),
        flow=inv.flow,
        business_name=inv.issued_by_name if _business(inv) else None,
    )


async def details(db: AsyncSession, raw: str, user: CurrentUser, request: Request | None = None) -> ConsentDetailsOut:
    token, inv = await _load(db, raw)
    state = _state(token, inv)
    if state != "open":
        raise ValidationError(_CLOSED_MESSAGES[state], code="ERR_CONSENT_CLOSED")
    _check_recipient(token, user)
    return await _details(db, token, inv, user, request, expires_at=min(token.expires_at, inv.expires_at))


async def _businesses_for(db: AsyncSession, inv: EngagementInvitation, user: CurrentUser) -> list[BusinessOptionOut]:
    if _business(inv):
        from app.services.practice import appointments  # noqa: PLC0415 — avoids a cycle

        return await appointments.consent_context(db, inv, user)
    return await _owned_businesses(db, user.id, exclude=inv.issued_by_company_id)


async def _details(
    db: AsyncSession, token: EmailActionToken | None, inv: EngagementInvitation, user: CurrentUser,
    request: Request | None, *, expires_at: datetime,
) -> ConsentDetailsOut:
    businesses = await _businesses_for(db, inv, user)
    await email_tokens.record(db, token, "viewed", request=request, user_id=user.id)
    await db.commit()
    legal = advisor_terms()
    services = words.ordered(inv.services or [])
    return ConsentDetailsOut(
        request_reference=words.request_reference(inv.id),
        flow=inv.flow,
        firm_name=_firm_name(inv),
        firm_kind=words.firm_kind_label(_firm_kind(inv)),
        requested_by=inv.requested_by_name if _business(inv) else None,
        firm_invited=_business(inv) and inv.addressed_to_company_id is None,
        recipient=words.mask_email(token.recipient_email if token else user.email or ""),
        message=inv.message,
        services=[ServiceAccessOut(key=s, label=words.SERVICE_LABELS[s], access=words.SERVICE_ACCESS[s])
                  for s in services],
        include_banking=inv.include_banking,
        banking_included=words.BANKING_INCLUDED,
        banking_excluded=words.BANKING_EXCLUDED,
        always_excluded=list(words.ALWAYS_EXCLUDED),
        period=words.PERIOD_ON_ACCEPT if _business(inv) else words.PERIOD,
        terms_version=legal.version,
        terms_text=legal.text,
        businesses=businesses,
        expires_at=expires_at,
    )


async def _prepare_client(company_id: uuid.UUID, scope: str, user: CurrentUser) -> uuid.UUID:
    """The client's own secretarial entity (every grant names one) and, for secretarial
    work, the module switched on. Done in a session of the client's own, committed before
    the redeem: the redeem must claim the invitation while its session is still unscoped."""
    from app.services.practice.connections import own_entity  # noqa: PLC0415

    async with async_session_factory() as session:
        await set_company_context(session, company_id)
        entity_id = await own_entity(session, company_id, user)
        if scope in ("secretarial", "both"):
            await module_flags_service.update_module_flags(session, company_id, {"secretarial": True})
        await session.commit()
        return entity_id


def _reference() -> str:
    return f"ADV-{_now():%Y}-{secrets.token_hex(3).upper()}"


async def decide(
    db: AsyncSession, payload: ConsentDecisionIn, user: CurrentUser, request: Request | None = None
) -> ConsentResultOut:
    token, inv = await _load(db, payload.token, lock=True)
    state = _state(token, inv)
    if state != "open":
        raise ValidationError(_CLOSED_MESSAGES[state], code="ERR_CONSENT_CLOSED")
    _check_recipient(token, user)
    return await _decide(db, token, inv, payload, user, request, method="email_link")


async def _decide(
    db: AsyncSession, token: EmailActionToken | None, inv: EngagementInvitation, payload: ConsentAnswer,
    user: CurrentUser, request: Request | None, *, method: str,
) -> ConsentResultOut:
    """The answer, however it arrived. ``token`` is the link or code it came with, for the
    event trail; ``method`` goes on the consent record. ``db`` is unscoped and holds the
    invitation row locked."""
    from app.services.secretarial import invitations as invitation_service  # noqa: PLC0415

    if _business(inv):
        from app.services.practice import appointments  # noqa: PLC0415 — avoids a cycle

        return await appointments.decide(db, token, inv, payload, user, request, method=method)
    now = _now()
    firm_name = inv.issued_by_name or "The practice"

    if payload.decision == "decline":
        before = serialize_document(inv)
        inv.status = "refused"
        inv.decided_at = now
        inv.decided_reason = (payload.reason or "").strip() or None
        inv.modified_by = user.id
        await close_consent_tokens(db, inv.id)
        await email_tokens.record(db, token, "refused", request=request, user_id=user.id,
                                  payload={"reason": inv.decided_reason})
        await log_audit(db, doctype=_DOCTYPE, document_id=inv.id, action="CANCEL", user_id=user.id,
                        company_id=inv.issued_by_company_id, data_before=before, data_after=serialize_document(inv))
        await db.commit()
        await _notify_refused(db, inv)
        await _close_reminder(inv, "Declined")
        return ConsentResultOut(state="refused", firm_name=firm_name)

    if not (payload.declared_authority and payload.agreed_terms):
        raise ValidationError("Tick both declarations to give your consent", field="declarations")
    if payload.company_id is None:
        raise ValidationError("Choose the business this consent is for", field="company_id")
    owned = {b.company_id for b in await _owned_businesses(db, user.id, exclude=inv.issued_by_company_id)}
    if payload.company_id not in owned:
        raise PermissionDeniedError("Only an owner of that business can give this consent")
    chosen = words.ordered(payload.services)
    if not chosen:
        raise ValidationError("Keep at least one service, or decline the request", field="services")
    if not set(chosen) <= set(inv.services or []):
        raise ValidationError("You can remove services, but not add ones the firm did not ask for", field="services")
    terms = words.terms_for(chosen, bool(payload.include_banking and inv.include_banking))

    company = await db.get(Company, payload.company_id)
    assert company is not None
    legal = advisor_terms()
    rendered = words.render_authorisation(
        client_name=company.company_name, firm_name=firm_name, firm_kind=inv.issued_by_kind, services=chosen,
        include_banking=terms["include_banking"], terms_version=legal.version, terms_sha256=legal.sha256,
    )
    acting = CurrentUser({"sub": str(user.id), "email": user.email, "company_id": str(payload.company_id),
                          "roles": ["System Manager"]})
    entity_id = await _prepare_client(payload.company_id, terms["scope"], acting)

    # Spend the links while the session is still unscoped; the redeem switches it to the client.
    await close_consent_tokens(db, inv.id)
    await email_tokens.record(db, token, "authorised", request=request, user_id=user.id,
                              payload={"company_id": str(payload.company_id), "services": chosen,
                                       "include_banking": terms["include_banking"]})
    engagement = await invitation_service.redeem_invitation(
        db, inv, entity_id=entity_id, grant_to_user_ids=[], user=acting, terms=terms, services=chosen, commit=False
    )

    # From here the session is scoped to the client, who owns the consent record.
    me = await db.get(User, user.id)
    assert me is not None
    consent = AdvisorConsent(
        reference=_reference(),
        client_company_id=payload.company_id,
        firm_company_id=inv.issued_by_company_id,
        entity_id=engagement.entity_id,
        client_name=company.company_name,
        firm_name=firm_name,
        consented_by=user.id,
        consented_by_name=" ".join(p for p in (me.first_name, me.last_name) if p) or me.email,
        consented_by_email=me.email,
        declared_authority=True,
        agreed_terms=True,
        services=chosen,
        starts_on=now.date(),
        ends_on=None,
        terms_version=legal.version,
        terms_sha256=legal.sha256,
        rendered_text=rendered,
        rendered_sha256=words.sha256(rendered),
        method=method,
        consented_at=now,
        ip_address=(request.client.host if request and request.client else None),
        user_agent=(request.headers.get("user-agent", "")[:300] if request else None),
        invitation_id=inv.id,
        engagement_id=engagement.id,
        owner=user.id,
        modified_by=user.id,
        **terms,
    )
    db.add(consent)
    await db.flush()
    engagement.consent_id = consent.id
    inv.consent_id = consent.id
    inv.decided_at = now
    if me.email_verified_at is None:
        me.email_verified_at = now
    await log_audit(db, doctype="Advisor Consent", document_id=consent.id, action="INSERT", user_id=user.id,
                    company_id=payload.company_id,
                    data_after={"reference": consent.reference, "firm": firm_name, "services": chosen,
                                "include_banking": terms["include_banking"], "terms_version": legal.version})
    await db.commit()
    await _notify_live(db, inv, consent)
    await _close_reminder(inv, "Approved")
    return ConsentResultOut(state="authorised", reference=consent.reference, firm_name=firm_name,
                            client_name=company.company_name, engagement_id=engagement.id)


async def _close_reminder(inv: EngagementInvitation, reason: str) -> None:
    """Resolve the owner's "practice asks to see my books" notification at once (reminders plan §8.3)."""
    from app.services.reminders import alerts  # noqa: PLC0415

    await alerts.consent_decided(None, inv.id, reason, recipient_email=inv.recipient_email)


async def close_consent_tokens(db: AsyncSession, invitation_id: uuid.UUID) -> None:
    """Spend every open link and code for a request once it is decided."""
    await email_tokens.close_subject(db, invitation_id, PURPOSE, used=True)
    await email_tokens.close_subject(db, invitation_id, CODE_PURPOSE, used=False)


# --- in the app, without the link (Phase 4, plan D2) ----------------------------------
#
# An owner who rightly does not click links in email opens the same consent page from
# Advisors. Authorising then needs a 6-digit code emailed to them a moment before, so this
# route proves control of the mailbox at the moment of consent, as the link does.


def _request_state(inv: EngagementInvitation) -> str:
    if inv.status == "redeemed":
        return "authorised"
    if inv.status in ("refused", "withdrawn", "declined"):
        return inv.status
    if inv.status == "expired" or inv.expires_at <= _now():
        return "expired"
    if inv.stage == "awaiting_firm":
        return "awaiting_firm"
    return "open"


async def _latest_link(db: AsyncSession, inv_id: uuid.UUID, email: str) -> EmailActionToken | None:
    return await db.scalar(
        select(EmailActionToken)
        .where(EmailActionToken.subject_id == inv_id, EmailActionToken.purpose == PURPOSE,
               EmailActionToken.recipient_email == email)
        .order_by(EmailActionToken.creation.desc())
        .limit(1)
    )


async def _load_in_app(
    db: AsyncSession, request_id: uuid.UUID, user: CurrentUser, *, lock: bool = False
) -> tuple[EmailActionToken | None, EngagementInvitation]:
    """A request this user may answer: a practice's request emailed to their own address,
    or a request their business started that waits for an owner (owners are checked by
    ``consent_context``). Anything else reads as not found. ``db`` is unscoped."""
    stmt = select(EngagementInvitation).where(EngagementInvitation.id == request_id)
    if lock:
        stmt = stmt.with_for_update()
    inv = await db.scalar(stmt)
    email = (user.email or "").strip().lower()
    if inv is None or inv.flow not in ("practice_request", *BUSINESS_FLOWS):
        raise NotFoundError("Request not found")
    if inv.flow == "practice_request" and (inv.recipient_email or "") != email:
        raise NotFoundError("Request not found")
    state = _request_state(inv)
    if state != "open":
        raise ValidationError(_CLOSED_MESSAGES[state], code="ERR_CONSENT_CLOSED")
    return await _latest_link(db, inv.id, email), inv


async def details_in_app(
    db: AsyncSession, request_id: uuid.UUID, user: CurrentUser, request: Request | None = None
) -> ConsentDetailsOut:
    token, inv = await _load_in_app(db, request_id, user)
    return await _details(db, token, inv, user, request, expires_at=inv.expires_at)


async def send_code(db: AsyncSession, request_id: uuid.UUID, user: CurrentUser) -> CodeSentOut:
    """Email the 6-digit code that confirms consent given in the app."""
    from app.services.account_emails import consent_code  # noqa: PLC0415

    _token, inv = await _load_in_app(db, request_id, user)
    businesses = await _businesses_for(db, inv, user)  # an owner only
    if not businesses:
        raise PermissionDeniedError("Only the owner of a business can give this consent")
    me = await db.get(User, user.id)
    assert me is not None
    code_token, code = await email_tokens.issue_code(
        db, purpose=CODE_PURPOSE, subject_id=inv.id, recipient_email=me.email,
        company_id=inv.issued_by_company_id, created_by=user.id,
    )
    business_name = businesses[0].name if len(businesses) == 1 else "your business"
    subject, html, text = consent_code(first_name=me.first_name, code=code, firm_name=_firm_name(inv),
                                       business_name=business_name)
    log = await _send_as(db, businesses[0].company_id, to=[me.email], subject=subject, body=html, html=True,
                         text_body=text, reference_doctype=_DOCTYPE, reference_id=inv.id, user_id=user.id)
    await email_tokens.record(db, code_token, "sent" if log.status == "Sent" else "send_failed", user_id=user.id)
    await db.commit()
    if log.status != "Sent":
        raise ValidationError("We could not email the code just now. Try again in a minute, or use the link in "
                              "the email you received.")
    return CodeSentOut(sent_to=words.mask_email(me.email), expires_at=code_token.expires_at)


async def decide_in_app(
    db: AsyncSession, request_id: uuid.UUID, payload: InAppDecisionIn, user: CurrentUser,
    request: Request | None = None,
) -> ConsentResultOut:
    """Answer in the app. Declining needs nothing more; removing access never needs proof
    (plan principle 5). Authorising spends the emailed code first."""
    token, inv = await _load_in_app(db, request_id, user, lock=True)
    if payload.decision == "decline":
        return await _decide(db, token, inv, payload, user, request, method="email_otp")
    if not (payload.declared_authority and payload.agreed_terms):
        raise ValidationError("Tick both declarations to give your consent", field="declarations")
    if not payload.services:
        raise ValidationError("Keep at least one service, or decline the request", field="services")
    await _businesses_for(db, inv, user)  # an owner only, before a code is spent
    code_token = await email_tokens.check_code(db, purpose=CODE_PURPOSE, subject_id=inv.id,
                                               recipient_email=user.email or "", code=payload.code or "")
    return await _decide(db, code_token, inv, payload, user, request, method="email_otp")


# --- business side ------------------------------------------------------------------


async def pending_for(db: AsyncSession, user: CurrentUser) -> list[PendingRequestOut]:
    """Requests waiting for this user's answer. ``db`` is unscoped:

    * a practice's requests emailed to the user's own address;
    * requests the user's own business started that wait for an owner's consent, when the
      user is an owner of that business.
    """
    email = (user.email or "").strip().lower()
    owned = set(
        (
            await db.scalars(
                select(UserRole.company_id).where(UserRole.user_id == user.id, UserRole.role == "System Manager",
                                                  UserRole.company_id.is_not(None))
            )
        ).all()
    )
    open_ = (EngagementInvitation.status == "pending", EngagementInvitation.expires_at > _now())
    practice_rows = (
        await db.scalars(
            select(EngagementInvitation).where(
                func.lower(EngagementInvitation.recipient_email) == email,
                EngagementInvitation.flow == "practice_request", *open_,
            )
        )
    ).all()
    business_rows = (
        await db.scalars(
            select(EngagementInvitation).where(
                EngagementInvitation.issued_by_company_id.in_(owned),
                EngagementInvitation.flow.in_(BUSINESS_FLOWS),
                EngagementInvitation.stage == "awaiting_consent", *open_,
            )
        )
    ).all() if owned else []
    rows = sorted([*practice_rows, *business_rows], key=lambda r: r.creation, reverse=True)
    return [
        PendingRequestOut(
            id=r.id, reference=words.request_reference(r.id), firm_name=_firm_name(r),
            firm_kind=words.firm_kind_label(_firm_kind(r)),
            services=[words.SERVICE_LABELS[s] for s in words.ordered(r.services or [])],
            sent_at=r.creation, expires_at=r.expires_at, flow=r.flow,
            business_name=r.issued_by_name if _business(r) else None,
            requested_by=r.requested_by_name if _business(r) else None,
        )
        for r in rows
    ]


async def resend_to_me(db: AsyncSession, invitation_id: uuid.UUID, user: CurrentUser) -> bool:
    """Email this user a fresh link for a practice's request addressed to them. The request can
    also be answered in the app, with a code (``decide_in_app``)."""
    inv = await db.get(EngagementInvitation, invitation_id)
    if (
        inv is None
        or inv.flow != "practice_request"
        or (inv.recipient_email or "") != (user.email or "").strip().lower()
    ):
        raise NotFoundError("Request not found")
    _require_open(inv)
    await _cooldown(db, inv.id)
    await email_tokens.close_subject(db, inv.id, PURPOSE, used=False)
    sent = await send_letter(db, inv, created_by=user.id)
    await db.commit()
    return sent


async def withdraw_consent(db: AsyncSession, engagement: Engagement, reason: str) -> None:
    """Stamp the consent record when the business ends the access (the only change it allows)."""
    if engagement.consent_id is None:
        return
    consent = await db.get(AdvisorConsent, engagement.consent_id)
    if consent is not None and consent.withdrawn_at is None:
        consent.withdrawn_at = _now()
        consent.withdrawn_reason = reason
        await db.commit()


# --- certificate and notices --------------------------------------------------------


_METHODS = {"email_link": "Emailed link, opened in the owner's signed-in session",
            "email_otp": "In the app, confirmed with a code emailed to the owner"}


def certificate_html(consent: AdvisorConsent, firm_kind: str | None = None) -> str:
    def when(at: datetime | None) -> str:
        return at.astimezone(UTC).strftime("%d %B %Y, %H:%M UTC").lstrip("0") if at else ""

    return render_print_format(
        "advisor_consent_certificate.html",
        {
            "c": consent,
            "firm_kind": words.firm_kind_label(firm_kind) if firm_kind else "",
            "services": ", ".join(words.SERVICE_LABELS[s] for s in words.ordered(consent.services)),
            "consented_at": when(consent.consented_at),
            "withdrawn_at": when(consent.withdrawn_at),
            "method": _METHODS.get(consent.method, consent.method),
            "product": get_settings().product_name,
        },
    )


def certificate_pdf(consent: AdvisorConsent, firm_kind: str | None = None) -> bytes:
    return html_to_pdf(certificate_html(consent, firm_kind))


def _attachment(consent: AdvisorConsent, firm_kind: str | None) -> list[tuple[str, bytes, str]]:
    try:
        return [(f"consent-{consent.reference}.pdf", certificate_pdf(consent, firm_kind), "application/pdf")]
    except PDFEngineUnavailable:
        return []
    except Exception:  # noqa: BLE001 — a certificate failure must never undo or hide the consent
        logger.exception("advisor_certificate_failed", reference=consent.reference)
        return []


async def _notify_live(db: AsyncSession, inv: EngagementInvitation, consent: AdvisorConsent) -> None:
    attachment = _attachment(consent, inv.issued_by_kind)
    for for_firm, to, company_id in (
        (False, consent.consented_by_email, consent.client_company_id),
        (True, await _user_email(db, inv.owner), consent.firm_company_id),
    ):
        if not to:
            continue
        subject, html, text = emails.access_live(
            firm_name=consent.firm_name, firm_kind=inv.issued_by_kind, client_name=consent.client_name,
            services=consent.services, reference=consent.reference, consented_by=consent.consented_by_name,
            for_firm=for_firm,
        )
        await _send_as(db, company_id, to=[to], subject=subject, body=html, html=True, text_body=text,
                       attachments=attachment, reference_doctype="Advisor Consent", reference_id=consent.id)
    await db.commit()


async def _notify_refused(db: AsyncSession, inv: EngagementInvitation) -> None:
    to = await _user_email(db, inv.owner)
    if not to:
        return
    subject, html, text = emails.refused(recipient=inv.recipient_email or "", reference=words.request_reference(inv.id),
                                         reason=inv.decided_reason)
    await _send_as(db, inv.issued_by_company_id, to=[to], subject=subject, body=html, html=True,
                   text_body=text, reference_doctype=_DOCTYPE, reference_id=inv.id)
    await db.commit()


async def notify_expired(db: AsyncSession, inv: EngagementInvitation) -> None:
    to = await _user_email(db, inv.owner)
    if not to:
        return
    subject, html, text = emails.expired(recipient=inv.recipient_email or "", reference=words.request_reference(inv.id))
    await _send_as(db, inv.issued_by_company_id, to=[to], subject=subject, body=html, html=True,
                   text_body=text, reference_doctype=_DOCTYPE, reference_id=inv.id)
