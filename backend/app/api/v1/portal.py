"""The director portal — unauthenticated, token-scoped.

Every other router in this application requires a JWT. These endpoints deliberately do
not, because the people using them have no account and should never be made to get one
(plan §11). What stands in for a login is a single-purpose capability token in the URL,
resolved by ``app.core.portal`` before any tenant context is set.

Rules that hold across every endpoint here:

* Purpose is checked, not just validity — a link that views papers cannot cast a consent.
* Responses contain only what that one person is entitled to see: their own record and
  the papers sent to them. Never a list, never another director's response.
* Every hit is written to an append-only event log. "Opened at 14:12, consented at 14:15"
  is the evidence the whole feature exists to produce.
* Errors are deliberately vague. An attacker probing tokens learns nothing about whether
  one existed, expired or was revoked.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import select

from app.core.portal import PortalSession, portal_session
from app.models.secretarial import (
    SecretarialCirculation,
    SecretarialClientRequestItem,
    SecretarialCirculationRecipient,
    SecretarialCircular,
    SecretarialConsentResponse,
    SecretarialDocument,
    SecretarialEntity,
    SecretarialPerson,
)
from app.schemas.secretarial_requests import PortalRequestFigureIn, PortalRequestFileIn, PortalRequestNoteIn
from app.schemas.secretarial_governance import (
    PortalCirculationOut,
    PortalCommentIn,
    PortalCommentOut,
    PortalClientDocumentOut,
    PortalClientOverviewOut,
    PortalConsentOut,
    PortalDocumentOut,
    PortalRespondIn,
)
from app.services.secretarial import circulation as circulation_service
from app.services.secretarial import client_portal as client_portal_service
from app.services.secretarial import client_requests as client_request_service
from app.services.secretarial import circular as circular_service
from app.services.secretarial import documents as document_service

# No auth dependency anywhere in this router — that is the point.
router = APIRouter(prefix="/portal", tags=["portal (no login)"])


@router.get(
    "/c/{token}",
    response_model=PortalCirculationOut,
    summary="View board papers sent to you",
    description="Opening the link records that it was viewed, which is half the evidence "
    "the sender needs.",
)
async def view_circulation(
    session: Annotated[PortalSession, Depends(portal_session("circulation_view"))],
) -> PortalCirculationOut:
    db, token = session.db, session.token

    recipient = await db.get(SecretarialCirculationRecipient, token.target_id)
    if recipient is None:
        # Same vague error as an invalid token: never confirm what exists.
        from app.core.portal import PortalTokenInvalid

        raise PortalTokenInvalid("This link is not valid.")

    await circulation_service.mark_viewed(db, recipient.id)
    from app.core.portal import record_event

    await record_event(db, token, "circulation_viewed", session.request)

    circulation = await db.get(SecretarialCirculation, recipient.circulation_id)
    entity = await db.get(SecretarialEntity, token.entity_id)
    person = await db.get(SecretarialPerson, recipient.person_id)

    doc_ids = [uuid.UUID(d) for d in (circulation.document_ids or [])] if circulation else []
    documents = (
        list(
            (
                await db.execute(
                    select(SecretarialDocument).where(SecretarialDocument.id.in_(doc_ids))
                )
            )
            .scalars()
            .all()
        )
        if doc_ids
        else []
    )

    own_comments = [
        PortalCommentOut(comment=c.comment, created_at=c.creation)
        for c in await circulation_service.comments_for_recipient(db, recipient.id)
    ]
    await db.commit()
    return PortalCirculationOut(
        entity_name=entity.entity_name if entity else "",
        subject=circulation.subject if circulation else "",
        message=circulation.message if circulation else None,
        recipient_name=person.full_name if person else "",
        status=recipient.status,
        sent_at=recipient.sent_at,
        acknowledged_at=recipient.acknowledged_at,
        documents=[
            PortalDocumentOut(id=d.id, title=d.title, document_type=d.document_type)
            for d in documents
        ],
        invites_comments=bool(circulation and circulation.invites_comments),
        comments=own_comments,
    )


@router.get(
    "/c/{token}/documents/{document_id}",
    summary="Download one of the papers sent to you",
    description="Restricted to documents actually attached to this circulation — a valid "
    "token does not open the whole library.",
)
async def download_paper(
    document_id: uuid.UUID,
    session: Annotated[PortalSession, Depends(portal_session("circulation_view"))],
) -> Response:
    db, token = session.db, session.token
    from app.core.portal import PortalTokenInvalid, record_event

    recipient = await db.get(SecretarialCirculationRecipient, token.target_id)
    if recipient is None:
        raise PortalTokenInvalid("This link is not valid.")
    circulation = await db.get(SecretarialCirculation, recipient.circulation_id)
    allowed = {str(d) for d in (circulation.document_ids or [])} if circulation else set()
    if str(document_id) not in allowed:
        raise PortalTokenInvalid("That document is not part of this circulation.")

    content, filename, media_type = await document_service.render(
        db, document_id, token.company_id, "pdf"
    )
    await record_event(db, token, "document_downloaded", session.request, {"document_id": str(document_id)})
    await db.commit()

    body = content if isinstance(content, bytes) else content.encode("utf-8")
    return Response(
        content=body,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post(
    "/c/{token}/comments",
    response_model=list[PortalCommentOut],
    summary="Comment on a draft agenda",
    description="Only circulations sent as drafts take comments. Comments are append-only.",
)
async def add_comment(
    payload: PortalCommentIn,
    session: Annotated[PortalSession, Depends(portal_session("circulation_view"))],
) -> list[PortalCommentOut]:
    db, token = session.db, session.token
    from app.core.portal import record_event

    await circulation_service.add_comment(db, token.target_id, payload.comment)
    await record_event(db, token, "circulation_commented", session.request)
    out = [
        PortalCommentOut(comment=c.comment, created_at=c.creation)
        for c in await circulation_service.comments_for_recipient(db, token.target_id)
    ]
    await db.commit()
    return out


@router.post(
    "/c/{token}/acknowledge",
    response_model=PortalCirculationOut,
    summary="Acknowledge receipt of the papers",
)
async def acknowledge(
    session: Annotated[PortalSession, Depends(portal_session("circulation_view"))],
) -> PortalCirculationOut:
    db, token = session.db, session.token
    from app.core.portal import record_event

    recipient = await circulation_service.acknowledge(db, token.target_id)
    await record_event(db, token, "circulation_acknowledged", session.request)

    circulation = await db.get(SecretarialCirculation, recipient.circulation_id)
    entity = await db.get(SecretarialEntity, token.entity_id)
    person = await db.get(SecretarialPerson, recipient.person_id)
    await db.commit()

    return PortalCirculationOut(
        entity_name=entity.entity_name if entity else "",
        subject=circulation.subject if circulation else "",
        message=circulation.message if circulation else None,
        recipient_name=person.full_name if person else "",
        status=recipient.status,
        sent_at=recipient.sent_at,
        acknowledged_at=recipient.acknowledged_at,
        documents=[],
    )


@router.get(
    "/r/{token}",
    response_model=PortalConsentOut,
    summary="View a resolution circulated for your consent",
)
async def view_consent(
    session: Annotated[PortalSession, Depends(portal_session("consent_respond"))],
) -> PortalConsentOut:
    db, token = session.db, session.token
    from app.core.portal import PortalTokenInvalid, record_event

    response = await db.get(SecretarialConsentResponse, token.target_id)
    if response is None:
        raise PortalTokenInvalid("This link is not valid.")

    await circular_service.mark_viewed(db, response.id)
    await record_event(db, token, "consent_viewed", session.request)

    circular = await db.get(SecretarialCircular, response.circular_id)
    entity = await db.get(SecretarialEntity, token.entity_id)
    person = await db.get(SecretarialPerson, response.person_id)
    await db.commit()

    return PortalConsentOut(
        entity_name=entity.entity_name if entity else "",
        title=circular.title if circular else "",
        reference_no=circular.reference_no if circular else None,
        resolution_text=circular.resolution_text if circular else "",
        description=circular.description if circular else None,
        consent_rule=circular.consent_rule if circular else "majority",
        expires_at=circular.expires_at if circular else None,
        recipient_name=person.full_name if person else "",
        status=response.status,
        responded_at=response.responded_at,
        circular_status=circular.status if circular else "",
    )


@router.post(
    "/r/{token}/respond",
    response_model=PortalConsentOut,
    summary="Record your consent, dissent or abstention",
    description=(
        "Recorded once. Changing a cast vote would make the audit trail a fiction, so a "
        "second attempt is refused and the director is told to contact the company."
    ),
)
async def respond(
    payload: PortalRespondIn,
    request: Request,
    session: Annotated[PortalSession, Depends(portal_session("consent_respond"))],
) -> PortalConsentOut:
    db, token = session.db, session.token
    from app.core.portal import PortalTokenInvalid, record_event

    response = await db.get(SecretarialConsentResponse, token.target_id)
    if response is None:
        raise PortalTokenInvalid("This link is not valid.")

    saved, circular = await circular_service.record_response(
        db,
        circular_id=response.circular_id,
        person_id=response.person_id,
        status=payload.decision,
        comments=payload.comments,
        ip_address=request.client.host if request.client else None,
    )
    await record_event(
        db, token, f"consent_{payload.decision}", request, {"circular_id": str(circular.id)}
    )

    entity = await db.get(SecretarialEntity, token.entity_id)
    person = await db.get(SecretarialPerson, saved.person_id)
    await db.commit()

    return PortalConsentOut(
        entity_name=entity.entity_name if entity else "",
        title=circular.title,
        reference_no=circular.reference_no,
        resolution_text=circular.resolution_text,
        description=circular.description,
        consent_rule=circular.consent_rule,
        expires_at=circular.expires_at,
        recipient_name=person.full_name if person else "",
        status=saved.status,
        responded_at=saved.responded_at,
        circular_status=circular.status,
    )


# --- The client portal (Phase 6) ----------------------------------------------------
#
# Same machinery as the director routes above, one more purpose. The difference
# worth knowing: a director's link has one job and a deadline, while this one is a
# standing door into somebody's statutory records — so it expires sooner, and every
# route below is read-only. There is deliberately no mutating client-portal endpoint
# anywhere in this file.


@router.get(
    "/v/{token}",
    response_model=PortalClientOverviewOut,
    summary="Your company's compliance position",
    description=(
        "What a client sees: what is coming up, what has been filed, and who the "
        "officers are. The same numbers the firm sees on its own calendar — a portal "
        "that quietly omitted an overdue row would be worse than none, because the "
        "firm would be trusting a screen that lies to their client."
    ),
)
async def client_overview(
    session: Annotated[PortalSession, Depends(portal_session("client_view"))],
) -> PortalClientOverviewOut:
    db, token = session.db, session.token
    portal_user = await client_portal_service.resolve_user(db, token)
    data = await client_portal_service.overview(db, token, portal_user)
    await db.commit()
    return PortalClientOverviewOut.model_validate(data)


@router.get(
    "/v/{token}/documents",
    response_model=list[PortalClientDocumentOut],
    summary="Documents issued for your company",
    description="Issued only. A draft on a client's screen is a document they will "
    "quote back at you.",
)
async def client_documents(
    session: Annotated[PortalSession, Depends(portal_session("client_view"))],
) -> list[PortalClientDocumentOut]:
    db, token = session.db, session.token
    await client_portal_service.resolve_user(db, token)
    rows = await client_portal_service.documents(db, token)
    await db.commit()
    return [PortalClientDocumentOut.model_validate(r) for r in rows]


@router.get(
    "/v/{token}/documents/{document_id}",
    summary="Download one of them",
    description="Allow-listed against your own entity's issued documents, the same way "
    "a director's link is allow-listed against the papers actually sent to them.",
)
async def client_document_download(
    document_id: uuid.UUID,
    session: Annotated[PortalSession, Depends(portal_session("client_view"))],
    fmt: str = "pdf",
) -> Response:
    db, token = session.db, session.token
    await client_portal_service.resolve_user(db, token)
    await client_portal_service.document_for_download(db, token, document_id)
    content, filename, media_type = await document_service.render(
        db, document_id, token.company_id, "docx" if fmt == "docx" else "pdf"
    )
    await db.commit()
    body = content if isinstance(content, bytes) else content.encode("utf-8")
    return Response(
        content=body,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Content-Type-Options": "nosniff",
        },
    )


# --- Client request lists (workbench plan 2.5) ---------------------------------------------------
#
# The one place a client writes, and it is narrow on purpose: a ``client_upload`` link answers one
# request list, item by item, and what it sends waits on the item until the firm accepts it. The
# read-only ``client_view`` link above cannot reach these routes, and this link cannot reach those.


@router.get(
    "/u/{token}",
    summary="What the firm has asked you for",
    description="The list, item by item, with what you have sent and anything sent back with a reason.",
)
async def client_request_view(
    session: Annotated[PortalSession, Depends(portal_session("client_upload"))],
) -> dict:
    data = await client_request_service.portal_view(session.db, session.token, session.request)
    await session.db.commit()
    return data


async def _tell_firm(session: PortalSession, item_id: uuid.UUID) -> None:
    """The client answered: alert the firm (reminders plan §5.6). Never fails the upload."""
    from app.services.reminders import alerts  # noqa: PLC0415

    try:
        item = await session.db.get(SecretarialClientRequestItem, item_id)
        if item is not None:
            await alerts.client_responded(session.token.company_id, item.request_id)
    except Exception:  # noqa: BLE001
        pass


@router.post("/u/{token}/items/{item_id}/file", summary="Send a file for one item")
async def client_request_file(
    item_id: uuid.UUID,
    payload: PortalRequestFileIn,
    session: Annotated[PortalSession, Depends(portal_session("client_upload"))],
) -> dict:
    out = await client_request_service.portal_file(
        session.db,
        session.token,
        item_id,
        file_name=payload.file_name,
        content_type=payload.content_type,
        content_base64=payload.content_base64,
        note=payload.note,
        http_request=session.request,
    )
    await session.db.commit()
    await _tell_firm(session, item_id)
    return out


@router.post("/u/{token}/items/{item_id}/figure", summary="Send a figure for one item")
async def client_request_figure(
    item_id: uuid.UUID,
    payload: PortalRequestFigureIn,
    session: Annotated[PortalSession, Depends(portal_session("client_upload"))],
) -> dict:
    out = await client_request_service.portal_figure(
        session.db, session.token, item_id, value=payload.value, note=payload.note, http_request=session.request
    )
    await session.db.commit()
    await _tell_firm(session, item_id)
    return out


@router.post("/u/{token}/items/{item_id}/note", summary="Leave a note on one item without answering it")
async def client_request_note(
    item_id: uuid.UUID,
    payload: PortalRequestNoteIn,
    session: Annotated[PortalSession, Depends(portal_session("client_upload"))],
) -> dict:
    out = await client_request_service.portal_note(
        session.db, session.token, item_id, note=payload.note, http_request=session.request
    )
    await session.db.commit()
    return out
