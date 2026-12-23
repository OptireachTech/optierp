"""Delete a draft: one DELETE route per transaction type (the app's "I made a mistake" button).

Only while the document is still a draft; a submitted one is cancelled instead. Edit is the
type's own ``PUT`` (full document, same body as create).
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import require_permission
from app.core.security import CurrentUser, get_tenant_db
from app.services import draft_documents as svc

router = APIRouter(tags=["drafts"])


def _register(doctype: str, path: str) -> None:
    async def delete_draft(
        doc_id: uuid.UUID,
        current_user: Annotated[CurrentUser, Depends(require_permission(doctype, "delete"))],
        db: Annotated[AsyncSession, Depends(get_tenant_db)],
    ) -> Response:
        await svc.delete_draft(db, doctype, doc_id, current_user)
        return Response(status_code=204)

    router.add_api_route(
        path + "/{doc_id}", delete_draft, methods=["DELETE"], status_code=204,
        summary=f"Delete a draft {doctype}",
        description=f"Removes a {doctype} that is still a draft (with its lines and attachments). "
        "A submitted or cancelled document is refused (409): cancel a submitted one instead. "
        "Needs the Delete permission; members limited to their own documents can delete only their own.",
        name=f"delete_draft_{doctype.lower().replace(' ', '_')}",
    )


for _doctype, (_path, _model) in svc.draftable().items():
    _register(_doctype, _path)
