"""The business appoints its advisor (docs/CA_CS_ADVISOR_CONSENT_PLAN.md §6.2-6.6, Phase 2).

The order the GST and Income-tax portals use, and the one the plan settled on (D6):

1. Someone in the business (an owner or the accountant, D3) picks the **services**, then the
   **practice**: from the CA list, by exact lookup, or by inviting an email. The request is a
   client-side ``EngagementInvitation``. Flow is ``business_request`` (a practice on OptiERP)
   or ``email_invite`` (one that is not); stage is ``awaiting_consent``.
2. Every owner of the business gets the formal letter and link. The first to decide wins. On
   the consent page an owner may remove services, never add them, and must tick both
   declarations. Consent writes the ``AdvisorConsent`` record and moves the request to
   ``awaiting_firm``. Nothing is shared yet.
3. The practice, or an invited one after it signs up or signs in and claims the invitation,
   accepts or declines in its **Requests** inbox. Accepting redeems the invitation exactly as
   ``invitations.redeem_invitation`` does for a client-issued code. The practice's step only
   switches on terms the owner consented to (invariant 1 of the plan).

Sessions: business-side and practice-side functions take that tenant's session. Consent and
invitation-link functions take an unscoped session (``get_isolated_db``) and set tenant
context themselves, as ``access_requests`` does.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from fastapi import Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import set_company_context
from app.core.exceptions import NotFoundError, PermissionDeniedError, ValidationError
from app.core.security import CurrentUser
from app.legal import advisor_terms
from app.models.core import Company, User, UserRole
from app.models.email_action import EmailActionToken
from app.models.practice import AdvisorConsent, PracticeClient
from app.models.secretarial import Engagement, EngagementInvitation, SecretarialEntity
from app.models.secretarial.engagement import BUSINESS_FLOWS
from app.schemas.advisor import (
    AppointmentIn,
    AppointmentOut,
    BusinessOptionOut,
    ConsentAnswer,
    ConsentResultOut,
    IncomingRequestOut,
    PracticeInvitePreviewOut,
    PracticeInviteResultOut,
)
from app.services import email_tokens
from app.services import module_flags as module_flags_service
from app.services.audit import log_audit, serialize_document
from app.services.practice import access_requests as shared
from app.services.practice import advisor_emails as emails
from app.services.practice import advisor_text as words
from app.services.practice import profiles
from app.services.secretarial import engagement as engagement_service

CONSENT = shared.PURPOSE
INVITE = "practice_invite"
_DOCTYPE = "Engagement Invitation"
REQUEST_TTL_DAYS = 14
LIVE = ("pending", "active", "suspended")


def _now() -> datetime:
    return datetime.now(UTC)


# --- who is who -------------------------------------------------------------------------


async def _roles(db: AsyncSession, user_id: uuid.UUID, company_id: uuid.UUID) -> set[str]:
    return set((await db.scalars(select(UserRole.role).where(
        UserRole.user_id == user_id, UserRole.company_id == company_id))).all())


async def owners(db: AsyncSession, company_id: uuid.UUID) -> list[User]:
    """Active System Managers of a company: a business's owners, a practice's partners."""
    return list((await db.scalars(
        select(User).join(UserRole, UserRole.user_id == User.id)
        .where(UserRole.company_id == company_id, UserRole.role == "System Manager", User.is_active.is_(True))
        .order_by(User.email)
    )).unique().all())


def _name(user: User) -> str:
    return " ".join(p for p in (user.first_name, user.last_name) if p) or user.email


async def require_requester(db: AsyncSession, user: CurrentUser) -> uuid.UUID:
    """An owner or the accountant of a business (plan D3). Consent itself is owners only."""
    from app.services.organisation import org_type  # noqa: PLC0415 — avoids a cycle

    if user.company_id is None or await org_type(db, user.company_id) != "business":
        raise PermissionDeniedError("Only a business can appoint an advisor")
    roles = await _roles(db, user.id, user.company_id)
    if not roles & {"System Manager", "Accounts Manager"}:
        raise PermissionDeniedError("Only an owner or the accountant can appoint an advisor")
    return user.company_id


async def is_owner(db: AsyncSession, user_id: uuid.UUID, company_id: uuid.UUID) -> bool:
    return "System Manager" in await _roles(db, user_id, company_id)


def _firm_name(inv: EngagementInvitation) -> str:
    return inv.addressed_to_name or inv.invited_name or "The practice"


def _firm_kind(inv: EngagementInvitation) -> str | None:
    return inv.addressed_to_kind or inv.issued_by_kind


def _out(inv: EngagementInvitation) -> AppointmentOut:
    status = inv.status
    if status == "pending" and inv.expires_at <= _now():
        status = "expired"
    return AppointmentOut(
        id=inv.id, reference=words.request_reference(inv.id), flow=inv.flow, amends=inv.amends_engagement_id is not None,
        firm_name=_firm_name(inv),
        firm_kind=words.firm_kind_label(_firm_kind(inv)), firm_invited=inv.addressed_to_company_id is None,
        services=words.ordered(inv.services or []), include_banking=inv.include_banking, status=status,
        stage=inv.stage if status == "pending" else None, requested_by=inv.requested_by_name,
        sent_at=inv.creation, expires_at=inv.expires_at, decided_reason=inv.decided_reason,
    )


# --- 1. the business sets the request up --------------------------------------------------


async def create(db: AsyncSession, isolated: AsyncSession, payload: AppointmentIn, user: CurrentUser) -> AppointmentOut:
    from app.services.practice.connections import own_entity  # noqa: PLC0415

    company_id = await require_requester(db, user)
    services = words.ordered(payload.services)
    self_row = await db.scalar(select(PracticeClient).where(
        PracticeClient.company_id == company_id, PracticeClient.relationship == "self"))
    constitution = self_row.constitution if self_row else "company"
    if "itr" in services and constitution != "company":
        raise ValidationError("Income tax in this version covers companies (ITR-6) only", field="services")
    if "secretarial" in services and constitution not in ("company", "llp"):
        raise ValidationError("Secretarial compliance applies to companies and LLPs only", field="services")
    amending: Engagement | None = None
    if payload.amends_engagement_id is not None:
        # Adding services to a live grant (plan §6.7): same consent and acceptance as a new one.
        from app.services.practice.engagement_changes import current_services  # noqa: PLC0415

        amending = await db.get(Engagement, payload.amends_engagement_id)
        if amending is None or amending.client_company_id != company_id or amending.status != "active":
            raise NotFoundError("Advisor not found")
        current = current_services(amending)
        if not set(current) <= set(services):
            raise ValidationError("Keep the services they already have; to remove one, use Change access",
                                  field="services")
        adds_banking = payload.include_banking and not amending.include_banking and "books" in services
        if set(services) == set(current) and not adds_banking:
            raise ValidationError("Choose at least one service they do not have yet", field="services")
        payload = payload.model_copy(update={"practice_company_id": amending.firm_company_id, "invite": None})
    if (payload.practice_company_id is None) == (payload.invite is None):
        raise ValidationError("Choose a practice, or invite one by email", field="practice_company_id")

    entity_id = await own_entity(db, company_id, user)
    if "secretarial" in services:
        # As when a practice's request is accepted: the module the advisor will work in.
        await module_flags_service.update_module_flags(db, company_id, {"secretarial": True})
    business = await db.get(Company, company_id)
    me = await db.get(User, user.id)
    assert business is not None and me is not None
    entity = await db.get(SecretarialEntity, entity_id)
    fields: dict = {}
    if payload.practice_company_id is not None:
        profile = await profiles.get_for_business(isolated, payload.practice_company_id)
        await isolated.commit()
        if profile.company_id == company_id:
            raise ValidationError("A business cannot appoint itself", field="practice_company_id")
        if not profile.accepting_clients:
            raise ValidationError(f"{profile.display_name} is not taking new clients right now")
        missing = [words.SERVICE_LABELS[s] for s in services if s not in (profile.services_offered or [])]
        if missing:
            raise ValidationError(f"{profile.display_name} does not offer: {', '.join(missing)}", field="services")
        # On the business's own session: engagements are visible only to their two parties.
        live = await db.scalar(select(Engagement.id).where(
            Engagement.entity_id == entity_id, Engagement.firm_company_id == profile.company_id,
            Engagement.status.in_(LIVE)))
        if live and amending is None:
            raise ValidationError(f"{profile.display_name} already has access. To change what they can do, end "
                                  "their access under Advisors and appoint them again.")
        open_request = await db.scalar(select(EngagementInvitation.id).where(
            EngagementInvitation.issued_by_company_id == company_id,
            EngagementInvitation.addressed_to_company_id == profile.company_id,
            EngagementInvitation.status == "pending", EngagementInvitation.expires_at > _now()))
        if open_request:
            raise ValidationError(f"There is already an open request to {profile.display_name}")
        fields = {"flow": "business_request", "addressed_to_company_id": profile.company_id,
                  "addressed_to_name": profile.display_name, "addressed_to_kind": profile.kind,
                  "amends_engagement_id": amending.id if amending else None}
    else:
        assert payload.invite is not None
        email = str(payload.invite.email).strip().lower()
        if email == me.email.lower():
            raise ValidationError("Invite your advisor's address, not your own", field="invite.email")
        open_invite = await db.scalar(select(EngagementInvitation.id).where(
            EngagementInvitation.issued_by_company_id == company_id,
            func.lower(EngagementInvitation.invited_email) == email,
            EngagementInvitation.status == "pending", EngagementInvitation.expires_at > _now()))
        if open_invite:
            raise ValidationError("There is already an open invitation to that address", field="invite.email")
        fields = {"flow": "email_invite", "invited_email": email, "invited_name": payload.invite.name.strip(),
                  "issued_by_kind": payload.invite.kind}

    inv = EngagementInvitation(
        issued_by_company_id=company_id, issued_by_name=business.company_name, side="client",
        entity_id=entity_id, entity_name=entity.entity_name if entity else business.company_name,
        services=services, message=(payload.message or "").strip() or None,
        expires_at=_now() + timedelta(days=REQUEST_TTL_DAYS), status="pending", stage="awaiting_consent",
        requested_by_name=_name(me), owner=user.id, modified_by=user.id,
        **words.terms_for(services, payload.include_banking), **fields,
    )
    db.add(inv)
    await db.flush()
    await log_audit(db, doctype=_DOCTYPE, document_id=inv.id, action="INSERT", user_id=user.id,
                    company_id=company_id, data_after=serialize_document(inv))
    await send_owner_letters(db, inv, created_by=user.id)
    await db.commit()
    return _out(inv)


async def send_owner_letters(
    db: AsyncSession, inv: EngagementInvitation, *, created_by: uuid.UUID | None, reminder: bool = False
) -> int:
    """One link per owner, each bound to that owner's address. Returns how many were sent."""
    sent = 0
    for owner in await owners(db, inv.issued_by_company_id):
        token, raw = await email_tokens.issue(
            db, purpose=CONSENT, subject_id=inv.id, recipient_email=owner.email,
            company_id=inv.issued_by_company_id,
            expires_at=email_tokens.expiry(shared.LINK_TTL_DAYS, cap=inv.expires_at), created_by=created_by,
        )
        subject, html, text = emails.appointment_letter(
            business_name=inv.issued_by_name or "your business", firm_name=_firm_name(inv), firm_kind=_firm_kind(inv),
            firm_invited=inv.addressed_to_company_id is None, requested_by=inv.requested_by_name or "Your team",
            services=inv.services or [], include_banking=inv.include_banking, message=inv.message,
            link=emails.consent_link(raw), link_expires=token.expires_at, reference=words.request_reference(inv.id),
            reminder=reminder, amending=inv.amends_engagement_id is not None,
        )
        log = await shared._send_as(db, inv.issued_by_company_id, to=[owner.email], subject=subject, body=html,
                                    html=True, text_body=text, reference_doctype=_DOCTYPE, reference_id=inv.id,
                                    user_id=created_by)
        ok = log.status == "Sent"
        sent += int(ok)
        await email_tokens.record(db, token, "reminder_sent" if reminder else ("sent" if ok else "send_failed"))
    return sent


async def list_for_business(db: AsyncSession, user: CurrentUser) -> list[AppointmentOut]:
    company_id = await require_requester(db, user)
    rows = (await db.scalars(select(EngagementInvitation).where(
        EngagementInvitation.issued_by_company_id == company_id,
        EngagementInvitation.flow.in_(BUSINESS_FLOWS)).order_by(EngagementInvitation.creation.desc()).limit(100))).all()
    return [_out(r) for r in rows]


async def _own_request(db: AsyncSession, company_id: uuid.UUID, request_id: uuid.UUID) -> EngagementInvitation:
    inv = await db.get(EngagementInvitation, request_id)
    if inv is None or inv.issued_by_company_id != company_id or inv.flow not in BUSINESS_FLOWS:
        raise NotFoundError("Request not found")
    return inv


async def withdraw(db: AsyncSession, request_id: uuid.UUID, user: CurrentUser) -> AppointmentOut:
    from app.services.secretarial import invitations as invitation_service  # noqa: PLC0415

    company_id = await require_requester(db, user)
    inv = await _own_request(db, company_id, request_id)
    await invitation_service.withdraw(db, inv.id, user)
    inv.stage = None
    for purpose in (CONSENT, INVITE):
        await email_tokens.close_subject(db, inv.id, purpose, used=False)
    if inv.consent_id:
        consent = await db.get(AdvisorConsent, inv.consent_id)
        if consent is not None and consent.withdrawn_at is None:
            consent.withdrawn_at = _now()
            consent.withdrawn_reason = "Request withdrawn by the business before the practice accepted"
    await db.commit()
    return _out(inv)


async def resend(db: AsyncSession, request_id: uuid.UUID, user: CurrentUser) -> AppointmentOut:
    company_id = await require_requester(db, user)
    inv = await _own_request(db, company_id, request_id)
    if inv.status != "pending" or inv.expires_at <= _now() or inv.stage != "awaiting_consent":
        raise ValidationError("Only a request still waiting for an owner's consent can be sent again")
    await shared._cooldown(db, inv.id)
    await email_tokens.close_subject(db, inv.id, CONSENT, used=False)
    await send_owner_letters(db, inv, created_by=user.id)
    await db.commit()
    return _out(inv)


# --- 2. an owner consents (unscoped session, called from access_requests) ------------------


async def consent_context(db: AsyncSession, inv: EngagementInvitation, user: CurrentUser) -> list[BusinessOptionOut]:
    """The consent page for a business-started request: the business is fixed, and only an
    owner of it may answer."""
    if not await is_owner(db, user.id, inv.issued_by_company_id):
        raise PermissionDeniedError(f"Only an owner of {inv.issued_by_name} can give this consent",
                                    code="ERR_CONSENT_NOT_OWNER")
    company = await db.get(Company, inv.issued_by_company_id)
    return [BusinessOptionOut(company_id=inv.issued_by_company_id, name=inv.issued_by_name or "",
                              gstin=words.mask_gstin(company.tax_id if company else None))]


async def decide(
    db: AsyncSession, token: EmailActionToken | None, inv: EngagementInvitation, payload: ConsentAnswer,
    user: CurrentUser, request: Request | None, *, method: str = "email_link",
) -> ConsentResultOut:
    """An owner answers a business-started request, through the link or in the app with a
    code (``method``). ``db`` is unscoped and holds the invitation row locked."""
    await consent_context(db, inv, user)
    now = _now()
    firm_name = _firm_name(inv)

    if payload.decision == "decline":
        before = serialize_document(inv)
        inv.status = "refused"
        inv.stage = None
        inv.decided_at = now
        inv.decided_reason = (payload.reason or "").strip() or None
        inv.modified_by = user.id
        await shared.close_consent_tokens(db, inv.id)
        await email_tokens.record(db, token, "refused", request=request, user_id=user.id,
                                  payload={"reason": inv.decided_reason})
        await log_audit(db, doctype=_DOCTYPE, document_id=inv.id, action="CANCEL", user_id=user.id,
                        company_id=inv.issued_by_company_id, data_before=before, data_after=serialize_document(inv))
        await db.commit()
        requester = await db.get(User, inv.owner) if inv.owner else None
        if requester is not None and requester.id != user.id:
            me = await db.get(User, user.id)
            subject, html, text = emails.owner_refused(
                firm_name=firm_name, business_name=inv.issued_by_name or "", owner=_name(me) if me else "An owner",
                reason=inv.decided_reason, reference=words.request_reference(inv.id))
            await shared._send_as(db, inv.issued_by_company_id, to=[requester.email], subject=subject, body=html,
                                  html=True, text_body=text, reference_doctype=_DOCTYPE, reference_id=inv.id)
            await db.commit()
        return ConsentResultOut(state="refused", firm_name=firm_name, client_name=inv.issued_by_name)

    if not (payload.declared_authority and payload.agreed_terms):
        raise ValidationError("Tick both declarations to give your consent", field="declarations")
    if payload.company_id is not None and payload.company_id != inv.issued_by_company_id:
        raise ValidationError("This request is for another business", field="company_id")
    chosen = words.ordered(payload.services)
    if not chosen:
        raise ValidationError("Keep at least one service, or decline the request", field="services")
    if not set(chosen) <= set(inv.services or []):
        raise ValidationError("You can remove services, but not add ones that were not asked for", field="services")
    terms = words.terms_for(chosen, bool(payload.include_banking and inv.include_banking))
    legal = advisor_terms()
    rendered = words.render_authorisation(
        client_name=inv.issued_by_name or "", firm_name=firm_name, firm_kind=_firm_kind(inv), services=chosen,
        include_banking=terms["include_banking"], terms_version=legal.version, terms_sha256=legal.sha256,
        period=words.PERIOD_ON_ACCEPT,
    )

    # The consent belongs to the business: write it in the business's tenant.
    await set_company_context(db, inv.issued_by_company_id)
    me = await db.get(User, user.id)
    assert me is not None
    consent = AdvisorConsent(
        reference=shared._reference(), client_company_id=inv.issued_by_company_id,
        firm_company_id=inv.addressed_to_company_id, invited_email=inv.invited_email, entity_id=inv.entity_id,
        client_name=inv.issued_by_name or "", firm_name=firm_name, consented_by=user.id,
        consented_by_name=_name(me), consented_by_email=me.email, declared_authority=True, agreed_terms=True,
        services=chosen, starts_on=None, ends_on=None, terms_version=legal.version, terms_sha256=legal.sha256,
        rendered_text=rendered, rendered_sha256=words.sha256(rendered), method=method, consented_at=now,
        ip_address=(request.client.host if request and request.client else None),
        user_agent=(request.headers.get("user-agent", "")[:300] if request else None),
        invitation_id=inv.id, owner=user.id, modified_by=user.id, **terms,
    )
    db.add(consent)
    await db.flush()
    before = serialize_document(inv)
    inv.services = chosen
    for key, value in terms.items():
        setattr(inv, key, value)
    inv.stage = "awaiting_firm"
    inv.consent_id = consent.id
    inv.reminded_at = None
    # The practice gets the full 14 days from the owner's consent.
    inv.expires_at = now + timedelta(days=REQUEST_TTL_DAYS)
    inv.modified_by = user.id
    if me.email_verified_at is None:
        me.email_verified_at = now
    await shared.close_consent_tokens(db, inv.id)
    await email_tokens.record(db, token, "authorised", request=request, user_id=user.id,
                              payload={"services": chosen, "include_banking": terms["include_banking"]})
    await log_audit(db, doctype=_DOCTYPE, document_id=inv.id, action="UPDATE", user_id=user.id,
                    company_id=inv.issued_by_company_id, data_before=before, data_after=serialize_document(inv))
    await log_audit(db, doctype="Advisor Consent", document_id=consent.id, action="INSERT", user_id=user.id,
                    company_id=inv.issued_by_company_id,
                    data_after={"reference": consent.reference, "firm": firm_name, "services": chosen,
                                "include_banking": terms["include_banking"], "terms_version": legal.version})
    await db.commit()
    await notify_practice(db, inv, consent.consented_by_name, reminder=False)
    return ConsentResultOut(state="awaiting_firm", reference=consent.reference, firm_name=firm_name,
                            client_name=inv.issued_by_name)


async def notify_practice(db: AsyncSession, inv: EngagementInvitation, consented_by: str, *, reminder: bool) -> None:
    """Tell the chosen practice there is a request to answer, or invite one not yet on OptiERP."""
    reference = words.request_reference(inv.id)
    if inv.addressed_to_company_id is not None:
        subject, html, text = emails.new_client_request(
            business_name=inv.issued_by_name or "", services=inv.services or [], consented_by=consented_by,
            reference=reference, reminder=reminder)
        for partner in await owners(db, inv.addressed_to_company_id):
            await shared._send_as(db, inv.addressed_to_company_id, to=[partner.email], subject=subject, body=html,
                                  html=True, text_body=text, reference_doctype=_DOCTYPE, reference_id=inv.id)
    elif inv.invited_email:
        previous = db.info.get("company_id") or None
        await set_company_context(db, inv.issued_by_company_id)
        try:
            await email_tokens.close_subject(db, inv.id, INVITE, used=False)
            token, raw = await email_tokens.issue(
                db, purpose=INVITE, subject_id=inv.id, recipient_email=inv.invited_email,
                company_id=inv.issued_by_company_id, expires_at=inv.expires_at, created_by=None)
            subject, html, text = emails.practice_invitation(
                invited_name=inv.invited_name or "your firm", business_name=inv.issued_by_name or "",
                services=inv.services or [], consented_by=consented_by, link=emails.practice_invite_link(raw),
                link_expires=token.expires_at, reference=reference, reminder=reminder)
            await shared._send_as(db, inv.issued_by_company_id, to=[inv.invited_email], subject=subject, body=html,
                                  html=True, text_body=text, reference_doctype=_DOCTYPE, reference_id=inv.id)
            await email_tokens.record(db, token, "reminder_sent" if reminder else "sent")
        finally:
            await set_company_context(db, uuid.UUID(previous) if previous else None)
    await db.commit()


# --- 3. the practice answers (practice's tenant session) -----------------------------------


async def _consent(db: AsyncSession, consent_id: uuid.UUID | None) -> AdvisorConsent | None:
    return await db.get(AdvisorConsent, consent_id) if consent_id else None


def _access_lines(services: list[str], include_banking: bool) -> list[str]:
    chosen = words.ordered(services)
    lines = [f"{words.SERVICE_LABELS[s]}: {words.SERVICE_ACCESS[s]}" for s in chosen]
    if "books" in chosen:
        lines.append(words.BANKING_INCLUDED if include_banking else words.BANKING_EXCLUDED)
    return lines


async def incoming(db: AsyncSession, user: CurrentUser) -> list[IncomingRequestOut]:
    firm_id = await shared._require_partner(db, user)
    rows = (await db.scalars(select(EngagementInvitation).where(
        EngagementInvitation.addressed_to_company_id == firm_id,
        EngagementInvitation.flow.in_(BUSINESS_FLOWS), EngagementInvitation.status == "pending",
        EngagementInvitation.stage == "awaiting_firm", EngagementInvitation.expires_at > _now(),
    ).order_by(EngagementInvitation.modified.desc()))).all()
    out = []
    for inv in rows:
        consent = await _consent(db, inv.consent_id)
        out.append(IncomingRequestOut(
            id=inv.id, reference=words.request_reference(inv.id), business_name=inv.issued_by_name or "",
            amends=inv.amends_engagement_id is not None,
            services=words.ordered(inv.services or []), include_banking=inv.include_banking,
            access=_access_lines(inv.services or [], inv.include_banking), message=inv.message,
            consented_by=consent.consented_by_name if consent else None,
            consented_at=consent.consented_at if consent else None,
            consent_reference=consent.reference if consent else None,
            received_at=inv.modified, expires_at=inv.expires_at,
        ))
    return out


async def _incoming_request(db: AsyncSession, firm_id: uuid.UUID, request_id: uuid.UUID) -> EngagementInvitation:
    inv = await db.get(EngagementInvitation, request_id)
    if inv is None or inv.addressed_to_company_id != firm_id or inv.flow not in BUSINESS_FLOWS:
        raise NotFoundError("Request not found")
    if inv.status != "pending" or inv.stage != "awaiting_firm" or inv.expires_at <= _now():
        raise ValidationError("This request is no longer open")
    return inv


async def accept(db: AsyncSession, isolated: AsyncSession, request_id: uuid.UUID, user: CurrentUser) -> uuid.UUID:
    """Switch on what the owner consented to. Returns the new engagement's id."""
    from app.services.secretarial import invitations as invitation_service  # noqa: PLC0415

    firm_id = await shared._require_partner(db, user)
    await _incoming_request(db, firm_id, request_id)
    inv = await isolated.scalar(select(EngagementInvitation).where(
        EngagementInvitation.id == request_id).with_for_update())
    assert inv is not None
    if inv.addressed_to_company_id != firm_id or inv.status != "pending" or inv.stage != "awaiting_firm":
        raise ValidationError("This request is no longer open")
    if inv.amends_engagement_id is not None:
        return await _apply_amendment(isolated, inv, user)
    engagement = await invitation_service.redeem_invitation(
        isolated, inv, entity_id=None, grant_to_user_ids=[user.id], user=user, services=inv.services, commit=False)
    # The session is now scoped to the business, which owns both the grant and the consent.
    now = _now()
    engagement.consent_id = inv.consent_id
    consent = await _consent(isolated, inv.consent_id)
    if consent is not None:
        consent.engagement_id = engagement.id
    inv.stage = None
    inv.decided_at = now
    await email_tokens.close_subject(isolated, inv.id, INVITE, used=True)
    await isolated.commit()
    if consent is not None:
        await _notify_live(isolated, inv, consent, accepted_by=user)
    return engagement.id


async def _apply_amendment(db: AsyncSession, inv: EngagementInvitation, user: CurrentUser) -> uuid.UUID:
    """The practice accepts new services on a grant it already holds: the grant takes exactly
    the terms the owner consented to, the new consent record replaces the old one, and roles
    are re-projected at once."""
    await set_company_context(db, inv.issued_by_company_id)
    grant = await db.get(Engagement, inv.amends_engagement_id)
    if grant is None or grant.status != "active" or grant.firm_company_id != user.company_id:
        raise ValidationError("The access this request adds to has ended. Ask the business to appoint you again.")
    now = _now()
    before = serialize_document(grant)
    previous_consent = grant.consent_id
    grant.services = list(inv.services or [])
    grant.scope = inv.scope
    grant.secretarial_access = inv.secretarial_access
    grant.financial_access = inv.financial_access
    grant.include_banking = inv.include_banking
    grant.consent_id = inv.consent_id
    grant.modified_by = user.id
    grant.projected_roles = await engagement_service._project_roles(db, grant)
    consent = await _consent(db, inv.consent_id)
    if consent is not None:
        consent.engagement_id = grant.id
    old = await _consent(db, previous_consent)
    if old is not None and old.superseded_by is None and consent is not None:
        old.superseded_by = consent.id
    inv.status = "redeemed"
    inv.redeemed_at = now
    inv.redeemed_by_company_id = user.company_id
    inv.engagement_id = grant.id
    inv.stage = None
    inv.decided_at = now
    inv.modified_by = user.id
    await db.flush()
    await log_audit(db, doctype="Engagement", document_id=grant.id, action="UPDATE", user_id=user.id,
                    company_id=inv.issued_by_company_id, data_before=before, data_after=serialize_document(grant))
    await email_tokens.close_subject(db, inv.id, INVITE, used=True)
    await db.commit()
    if consent is not None:
        await _notify_live(db, inv, consent, accepted_by=user)
    return grant.id


async def decline(db: AsyncSession, request_id: uuid.UUID, reason: str | None, user: CurrentUser) -> None:
    firm_id = await shared._require_partner(db, user)
    inv = await _incoming_request(db, firm_id, request_id)
    before = serialize_document(inv)
    inv.status = "declined"
    inv.stage = None
    inv.decided_at = _now()
    inv.decided_reason = (reason or "").strip() or None
    inv.modified_by = user.id
    consent = await _consent(db, inv.consent_id)
    if consent is not None and consent.withdrawn_at is None:
        consent.withdrawn_at = _now()
        consent.withdrawn_reason = "The practice declined the request"
    await log_audit(db, doctype=_DOCTYPE, document_id=inv.id, action="CANCEL", user_id=user.id, company_id=firm_id,
                    data_before=before, data_after=serialize_document(inv))
    await db.commit()
    subject, html, text = emails.appointment_declined(
        firm_name=_firm_name(inv), business_name=inv.issued_by_name or "", reason=inv.decided_reason,
        reference=words.request_reference(inv.id))
    for to in await _business_recipients(db, inv):
        await shared._send_as(db, inv.issued_by_company_id, to=[to], subject=subject, body=html, html=True,
                              text_body=text, reference_doctype=_DOCTYPE, reference_id=inv.id)
    await db.commit()


async def _business_recipients(db: AsyncSession, inv: EngagementInvitation) -> list[str]:
    """The business's owners and whoever set the request up."""
    emails_to = {u.email for u in await owners(db, inv.issued_by_company_id)}
    requester = await db.get(User, inv.owner) if inv.owner else None
    if requester is not None and requester.is_active:
        emails_to.add(requester.email)
    return sorted(emails_to)


async def _notify_live(db: AsyncSession, inv: EngagementInvitation, consent: AdvisorConsent, *,
                       accepted_by: CurrentUser) -> None:
    attachment = shared._attachment(consent, _firm_kind(inv))
    for for_firm, recipients, company_id in (
        (False, await _business_recipients(db, inv), inv.issued_by_company_id),
        (True, [accepted_by.email], inv.addressed_to_company_id),
    ):
        if company_id is None:
            continue
        subject, html, text = emails.access_live(
            firm_name=consent.firm_name, firm_kind=_firm_kind(inv), client_name=consent.client_name,
            services=consent.services, reference=consent.reference, consented_by=consent.consented_by_name,
            for_firm=for_firm)
        for to in recipients:
            await shared._send_as(db, company_id, to=[to], subject=subject, body=html, html=True, text_body=text,
                                  attachments=attachment, reference_doctype="Advisor Consent", reference_id=consent.id)
    await db.commit()


# --- an invited practice (unscoped session) ---------------------------------------------------


async def _invite(db: AsyncSession, raw: str) -> tuple[EmailActionToken, EngagementInvitation]:
    token = await email_tokens.find(db, raw, INVITE)
    inv = await db.get(EngagementInvitation, token.subject_id)
    if inv is None or inv.flow != "email_invite":
        raise email_tokens.EmailLinkInvalid("This link is not valid.")
    return token, inv


def _invite_state(token: EmailActionToken, inv: EngagementInvitation) -> str:
    if inv.addressed_to_company_id is not None:
        return "claimed"
    if inv.status != "pending" or inv.stage != "awaiting_firm" or inv.expires_at <= _now():
        return "closed"
    if not email_tokens.usable(token):
        return "link_expired"
    return "open"


async def invite_preview(db: AsyncSession, raw: str, request: Request | None = None) -> PracticeInvitePreviewOut:
    token, inv = await _invite(db, raw)
    await email_tokens.record(db, token, "opened", request=request)
    await db.commit()
    return PracticeInvitePreviewOut(
        state=_invite_state(token, inv),  # type: ignore[arg-type]
        business_name=inv.issued_by_name or "", services=[words.SERVICE_LABELS[s] for s in words.ordered(inv.services or [])],
        invited_email=words.mask_email(token.recipient_email), invited_kind=inv.issued_by_kind or "ca",  # type: ignore[arg-type]
    )


async def claim(db: AsyncSession, raw: str, user: CurrentUser, request: Request | None = None) -> PracticeInviteResultOut:
    """The invited practice takes the request into its Requests inbox. ``user`` must be a
    partner of a practice and sign in with the address the invitation was sent to."""
    token, inv = await _invite(db, raw)
    state = _invite_state(token, inv)
    if state == "claimed" and inv.addressed_to_company_id == user.company_id:
        return PracticeInviteResultOut(business_name=inv.issued_by_name or "", reference=words.request_reference(inv.id))
    if state != "open":
        raise ValidationError("This invitation is no longer open", code="ERR_INVITE_CLOSED")
    if (user.email or "").strip().lower() != token.recipient_email:
        raise PermissionDeniedError(
            f"This invitation was sent to {words.mask_email(token.recipient_email)}. Sign in with that address, "
            "or create your practice with it.", code="ERR_INVITE_WRONG_ACCOUNT")
    firm_id = await shared._require_partner(db, user)
    if firm_id == inv.issued_by_company_id:
        raise ValidationError("A business cannot appoint itself")
    profile = await profiles.ensure_profile(db, firm_id, user.id)
    inv = await db.scalar(select(EngagementInvitation).where(EngagementInvitation.id == inv.id).with_for_update())
    assert inv is not None
    inv.addressed_to_company_id = firm_id
    inv.addressed_to_name = profile.display_name
    inv.addressed_to_kind = profile.kind
    await db.flush()
    await set_company_context(db, inv.issued_by_company_id)
    consent = await _consent(db, inv.consent_id)
    if consent is not None and consent.firm_company_id is None:
        consent.firm_company_id = firm_id
    await email_tokens.close_subject(db, inv.id, INVITE, used=True)
    await email_tokens.record(db, token, "claimed", request=request, user_id=user.id,
                              payload={"firm_company_id": str(firm_id)})
    await db.commit()
    return PracticeInviteResultOut(business_name=inv.issued_by_name or "", reference=words.request_reference(inv.id))
