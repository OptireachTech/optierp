"""MCA data in, without depending on the MCA.

Read ``services.secretarial.mca``'s module docstring first. The short version:
plan §11 cuts scraping, so this is a seam over spreadsheets and typing, and
nothing here ever blocks on an external service being up.

The two-step shape — capture, then apply — is deliberate and is the only thing in
this router worth arguing about. It would be fewer clicks to import and overwrite
in one go. It would also mean a firm's carefully maintained registered office
quietly replaced by whatever the portal last said, with no record that it happened.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ValidationError
from app.core.permissions import require_permission
from app.core.security import CurrentUser, get_tenant_db
from app.schemas.common import ListResponse
from app.schemas.secretarial_practice import (
    McaApplyCompanyIn,
    McaApplyDirectorsIn,
    McaImportIn,
    McaManualCompanyIn,
    McaSnapshotOut,
)
from app.services.secretarial import mca as service

router = APIRouter(prefix="/secretarial/mca", tags=["secretarial: MCA import"])

DOCTYPE = "Secretarial Entity"
PERSON_DOCTYPE = "Secretarial Person"

# A Director Data export for a busy DIN is a few hundred rows; anything far past
# that is not one of these files, and decoding it would cost more than refusing.
MAX_UPLOAD_BYTES = 8 * 1024 * 1024


@router.post(
    "/import",
    response_model=McaSnapshotOut,
    status_code=201,
    summary="Read an MCA export and keep what it said",
    description=(
        "Takes a base64 `.xlsx` or `.csv` — the MCA **Director Data** export, or any "
        "company-master sheet. Column headings are matched forgivingly, because the "
        "MCA's wording has changed several times and a firm that has to rename "
        "columns first will go back to re-typing.\n\n"
        "This only **captures** the file. Applying it to your records is a separate "
        "call, so nothing you maintain by hand is overwritten by a file whose vintage "
        "nobody is sure of."
    ),
)
async def import_file(
    payload: McaImportIn,
    current_user: Annotated[CurrentUser, Depends(require_permission(DOCTYPE, "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> McaSnapshotOut:
    import base64
    import binascii

    try:
        raw = base64.b64decode(payload.content_base64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValidationError("That file could not be decoded", field="content_base64") from exc
    if not raw:
        raise ValidationError("That file is empty", field="content_base64")
    if len(raw) > MAX_UPLOAD_BYTES:
        raise ValidationError(
            f"That file is {len(raw) // 1024 // 1024} MB. MCA exports are far smaller — "
            "this is probably not one.",
            field="content_base64",
        )

    if payload.kind == "director_data":
        rows = service.parse_director_data(raw, file_name=payload.file_name)
    else:
        rows = service.parse_company_master(raw, file_name=payload.file_name)
    if not rows:
        raise ValidationError(
            "Nothing in that file looked like "
            + ("director data — is there a DIN column?" if payload.kind == "director_data"
               else "a company master — is there a CIN or company-name column?"),
            field="content_base64",
        )

    snapshot = await service.save_snapshot(
        db,
        current_user,
        kind=payload.kind,
        source="excel",
        payload=rows,
        entity_id=payload.entity_id,
        din=payload.din,
        file_name=payload.file_name,
        note=payload.note,
    )
    return McaSnapshotOut.model_validate(snapshot)


@router.post(
    "/manual",
    response_model=McaSnapshotOut,
    status_code=201,
    summary="Record company details read off the MCA portal",
    description=(
        "The path that always works. Somebody has the portal open; this records what "
        "it said, with the date, so the figures carry provenance instead of appearing "
        "in a register with no explanation of where they came from."
    ),
)
async def manual_capture(
    payload: McaManualCompanyIn,
    current_user: Annotated[CurrentUser, Depends(require_permission(DOCTYPE, "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> McaSnapshotOut:
    # mode="json" so the date lands in JSONB as an ISO string, the same shape the
    # file parsers normalise to — a snapshot should not record where it came from
    # in its own field types.
    row = payload.model_dump(mode="json", exclude={"entity_id", "note"})
    snapshot = await service.save_snapshot(
        db,
        current_user,
        kind="company_master",
        source="manual",
        payload=[row],
        entity_id=payload.entity_id,
        cin=payload.cin,
        note=payload.note,
    )
    return McaSnapshotOut.model_validate(snapshot)


@router.get(
    "/snapshots",
    response_model=ListResponse[McaSnapshotOut],
    summary="Everything captured, newest first",
)
async def list_snapshots(
    current_user: Annotated[CurrentUser, Depends(require_permission(DOCTYPE, "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
    entity_id: uuid.UUID | None = None,
    kind: str | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 50,
) -> ListResponse[McaSnapshotOut]:
    assert current_user.company_id is not None
    items, total = await service.list_snapshots(
        db, current_user.company_id, entity_id=entity_id, kind=kind, page=page, page_size=page_size
    )
    return ListResponse(
        items=[McaSnapshotOut.model_validate(s) for s in items],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/snapshots/{snapshot_id}",
    response_model=McaSnapshotOut,
    summary="One capture, with its rows",
)
async def get_snapshot(
    snapshot_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(require_permission(DOCTYPE, "read"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> McaSnapshotOut:
    assert current_user.company_id is not None
    snapshot = await service.get_snapshot(db, snapshot_id, current_user.company_id)
    out = McaSnapshotOut.model_validate(snapshot)
    out.rows = (snapshot.payload or {}).get("rows") or []
    return out


@router.post(
    "/snapshots/{snapshot_id}/apply-company",
    summary="Fill an entity's blanks from a capture",
    description=(
        "Only empty fields are filled unless `overwrite` is set, and what was skipped "
        "is listed — a firm that has already typed the registered office correctly "
        "should not have it replaced, and should be able to see that it was not."
    ),
)
async def apply_company(
    snapshot_id: uuid.UUID,
    payload: McaApplyCompanyIn,
    current_user: Annotated[CurrentUser, Depends(require_permission(DOCTYPE, "write"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> dict:
    return await service.apply_company_master(
        db,
        current_user,
        snapshot_id,
        entity_id=payload.entity_id,
        overwrite=payload.overwrite,
    )


@router.post(
    "/snapshots/{snapshot_id}/apply-directors",
    summary="Turn a Director Data capture into people and appointments",
    description=(
        "Matched by DIN, which is why persons are keyed that way: the same person "
        "across twenty companies is one record, and that is what makes a batch MBP-1 "
        "possible later.\n\n"
        "Two things it deliberately will not do. A row naming a company you do not "
        "hold is **reported, not created** — a practice's client list is not something "
        "a spreadsheet gets to extend. And nothing is ever ceased: an appointment "
        "absent from the file is left alone, because the file may be a partial export "
        "and inferring a cessation from an absence is how a register starts lying."
    ),
)
async def apply_directors(
    snapshot_id: uuid.UUID,
    payload: McaApplyDirectorsIn,
    current_user: Annotated[CurrentUser, Depends(require_permission(PERSON_DOCTYPE, "create"))],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> dict:
    return await service.apply_director_data(
        db,
        current_user,
        snapshot_id,
        entity_id=payload.entity_id,
        create_missing_people=payload.create_missing_people,
    )
