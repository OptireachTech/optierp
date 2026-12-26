"""The secretarial audit workbench (workbench plan 3.1): the MR-3 secretarial audit and the MGT-8
certificate on the annual return, checked against the records and drafted from the published template."""

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import PermissionDeniedError
from app.core.permissions import has_permission, require_permission
from app.core.security import CurrentUser, get_tenant_db
from app.schemas.secretarial_audit import (
    AuditCheckReviewIn,
    AuditIn,
    AuditObservationIn,
    AuditObservationUpdateIn,
    AuditUpdateIn,
)
from app.services.secretarial import audit_workbench as service

router = APIRouter(prefix="/secretarial/audits", tags=["secretarial: audit"])

ITEM_DOCTYPE = "Secretarial Compliance Item"
DOCUMENT_DOCTYPE = "Secretarial Document"


@router.get("", summary="Secretarial audits and MGT-8 certificates in hand")
async def list_audits(
    current_user: Annotated[CurrentUser, Depends(require_permission(ITEM_DOCTYPE, "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
    entity_id: uuid.UUID | None = None,
) -> list[dict[str, Any]]:
    assert current_user.company_id is not None
    return await service.list_audits(db, current_user.company_id, entity_id=entity_id)


@router.post(
    "",
    status_code=201,
    summary="Start a secretarial audit (MR-3) or an MGT-8 certificate for one company and year",
    description=(
        "Builds the checklist from the records at once: meetings, notices, quorum and minutes; the number of board "
        "meetings against s.173; every calendar row due in the year, with its SRN; the registers; the Board; "
        "allotments; charges; s.186 entries; deposits; auditors. What the records cannot answer is put to the "
        "auditor as an open check. One audit of each kind per company and year."
    ),
)
async def create_audit(
    payload: AuditIn,
    current_user: Annotated[CurrentUser, Depends(require_permission(ITEM_DOCTYPE, "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> dict[str, Any]:
    assert current_user.company_id is not None
    audit = await service.create(db, current_user, **payload.model_dump(exclude_none=True))
    await db.commit()
    return await service.detail(db, current_user.company_id, audit.id)


@router.get("/{audit_id}", summary="One audit: its checks, observations, applicability and template")
async def get_audit(
    audit_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(require_permission(ITEM_DOCTYPE, "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> dict[str, Any]:
    assert current_user.company_id is not None
    return await service.detail(db, current_user.company_id, audit_id)


@router.patch("/{audit_id}", summary="The signatory, the report's particulars, or the audit's status")
async def update_audit(
    audit_id: uuid.UUID,
    payload: AuditUpdateIn,
    current_user: Annotated[CurrentUser, Depends(require_permission(ITEM_DOCTYPE, "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> dict[str, Any]:
    assert current_user.company_id is not None
    await service.update(db, current_user, audit_id, payload.model_dump(exclude_unset=True))
    await db.commit()
    return await service.detail(db, current_user.company_id, audit_id)


@router.post(
    "/{audit_id}/rebuild",
    summary="Read the records again",
    description=(
        "Refreshes what the records show for every check and adds the new ones. The auditor's verdicts and notes "
        "are kept; a check the records no longer produce is kept, marked as no longer in the records, if the "
        "auditor spoke to it or an observation cites it, and dropped otherwise."
    ),
)
async def rebuild_audit(
    audit_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(require_permission(ITEM_DOCTYPE, "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> dict[str, Any]:
    assert current_user.company_id is not None
    counts = await service.rebuild(db, current_user, audit_id)
    await db.commit()
    return {"rebuilt": counts, **(await service.detail(db, current_user.company_id, audit_id))}


@router.post("/{audit_id}/checks/{check_id}", summary="The auditor's verdict and note on one check")
async def review_check(
    audit_id: uuid.UUID,
    check_id: uuid.UUID,
    payload: AuditCheckReviewIn,
    current_user: Annotated[CurrentUser, Depends(require_permission(ITEM_DOCTYPE, "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> dict[str, Any]:
    row = await service.review_check(db, current_user, audit_id, check_id, result=payload.result, note=payload.note)
    await db.commit()
    return service._check_out(row)


@router.post("/{audit_id}/observations", status_code=201, summary="Add an observation, from a check or on its own")
async def add_observation(
    audit_id: uuid.UUID,
    payload: AuditObservationIn,
    current_user: Annotated[CurrentUser, Depends(require_permission(ITEM_DOCTYPE, "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> dict[str, Any]:
    row = await service.add_observation(db, current_user, audit_id, payload.model_dump())
    await db.commit()
    return service._observation_out(row)


@router.patch("/{audit_id}/observations/{observation_id}", summary="Edit an observation or the management's response")
async def update_observation(
    audit_id: uuid.UUID,
    observation_id: uuid.UUID,
    payload: AuditObservationUpdateIn,
    current_user: Annotated[CurrentUser, Depends(require_permission(ITEM_DOCTYPE, "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> dict[str, Any]:
    row = await service.update_observation(db, current_user, audit_id, observation_id, payload.model_dump(exclude_unset=True))
    await db.commit()
    return service._observation_out(row)


@router.delete("/{audit_id}/observations/{observation_id}", status_code=204, summary="Remove an observation")
async def delete_observation(
    audit_id: uuid.UUID,
    observation_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(require_permission(ITEM_DOCTYPE, "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> Response:
    await service.delete_observation(db, current_user, audit_id, observation_id)
    await db.commit()
    return Response(status_code=204)


@router.post(
    "/{audit_id}/generate",
    status_code=201,
    summary="Draft the report from the published MR-3 or MGT-8 template",
    description=(
        "Refused until a CS has published the template. MR-3 takes the observations marked for the report after "
        "'subject to the following observations' (or 'Nil.'), with a para-wise annexure; MGT-8 places each "
        "remark at the item it is about, as the form's note asks. A particular not yet filled in prints as [name], "
        "is listed in `missing`, and stops the document being issued. The management's responses stay on the "
        "workbench: they are for the Board's report under s.134(3)(f), not for the auditor's report."
    ),
)
async def generate(
    audit_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(require_permission(ITEM_DOCTYPE, "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> dict[str, Any]:
    if not await has_permission(db, current_user, DOCUMENT_DOCTYPE, "create"):
        raise PermissionDeniedError("You cannot create secretarial documents")
    doc, missing = await service.generate(db, current_user, audit_id)
    await db.commit()
    return {"document_id": doc.id, "title": doc.title, "status": doc.status, "missing": missing}
