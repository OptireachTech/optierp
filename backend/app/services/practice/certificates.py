"""Downloading the certificate of a business owner's consent (plan §8.4).

Both parties can download it: the consent record and the invitation behind it are visible
to the client and to the practice under their RLS policies, so a scoped session finds the
record only for a party to it.
"""

from __future__ import annotations

import uuid

from fastapi import Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.models.practice import AdvisorConsent
from app.models.secretarial import Engagement, EngagementInvitation
from app.services.practice.access_requests import certificate_pdf


async def consent_for_engagement(db: AsyncSession, engagement_id: uuid.UUID | None) -> tuple[AdvisorConsent, str | None]:
    engagement = await db.get(Engagement, engagement_id) if engagement_id else None
    if engagement is None or engagement.consent_id is None:
        raise NotFoundError("There is no consent record for this access. It was given before consent records "
                            "existed, or with a connection code.")
    consent = await db.get(AdvisorConsent, engagement.consent_id)
    if consent is None:
        raise NotFoundError("Consent record not found")
    invitation = await db.get(EngagementInvitation, consent.invitation_id) if consent.invitation_id else None
    return consent, (invitation.issued_by_kind if invitation else None)


def pdf_response(found: tuple[AdvisorConsent, str | None]) -> Response:
    consent, firm_kind = found
    return Response(
        content=certificate_pdf(consent, firm_kind),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="consent-{consent.reference}.pdf"'},
    )
