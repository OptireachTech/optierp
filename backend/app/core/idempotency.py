"""``Idempotency-Key`` for writes a phone may retry (a dropped connection must not post twice).

Opt-in per router (``route_class=IdempotentRoute``) and per request (the header). A request with no
header behaves exactly as before.

How it stays exactly-once
-------------------------
The guard inserts the key row on the request's *own* tenant session, before the handler runs. The
services commit that session, so the key row is committed in the same transaction as the document it
guards — they appear together or not at all. A handler that fails rolls both back, so the client may
retry the same key. After the response is built, a second short transaction records it so a retry
gets the original answer back (``Idempotent-Replayed: true``) instead of a second document.

Cases for a key seen before (same company, same user):
  * same request, answer recorded  -> the recorded answer is replayed
  * different request body/path    -> 422 ``ERR_IDEMPOTENCY_KEY_REUSED``
  * work committed, answer missing -> 409 ``ERR_IDEMPOTENT_RESULT_UNAVAILABLE`` (a crash between the
    two transactions, or an answer that is not stored, e.g. a non-JSON body); nothing is re-run, the
    client should look the document up
A request still running when its twin arrives makes the twin wait on the unique index, then fall into
one of the cases above.
"""

import asyncio
import hashlib
import re
from collections.abc import Callable, Coroutine
from typing import Any

from fastapi import Depends, Request, Response
from fastapi.routing import APIRoute
from sqlalchemy import delete, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import async_session_factory, set_company_context
from app.core.exceptions import AppError, ValidationError
from app.core.logging import get_logger
from app.core.security import CurrentUser, get_current_user, get_tenant_db
from app.models.idempotency import IdempotencyKey

logger = get_logger(__name__)

HEADER = "Idempotency-Key"
REPLAY_HEADER = "Idempotent-Replayed"
KEY_TTL_HOURS = 24
_KEY_RE = re.compile(r"^[A-Za-z0-9._:\-]{8,128}$")
_MAX_STORED_BODY = 1_000_000  # bytes; a bigger answer is not stored (and the retry is told so)
_WAIT_FOR_ANSWER = 10  # polls of 0.2 s while a twin request records its answer


class IdempotencyReplay(Exception):
    """Carries a recorded answer out of the dependency; ``app.main`` turns it into a response."""

    def __init__(self, status_code: int, body: str, content_type: str | None) -> None:
        self.status_code, self.body, self.content_type = status_code, body, content_type


class IdempotencyKeyReused(AppError):
    status_code = 422
    code = "ERR_IDEMPOTENCY_KEY_REUSED"


class IdempotentResultUnavailable(AppError):
    status_code = 409
    code = "ERR_IDEMPOTENT_RESULT_UNAVAILABLE"


def replay_response(exc: IdempotencyReplay) -> Response:
    return Response(
        content=exc.body,
        status_code=exc.status_code,
        media_type=exc.content_type or "application/json",
        headers={REPLAY_HEADER: "true"},
    )


async def idempotency_guard(
    request: Request,
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> None:
    key = request.headers.get(HEADER)
    if key is None:
        return
    if not _KEY_RE.match(key):
        raise ValidationError(f"{HEADER} must be 8-128 characters: letters, digits, . _ : -", code="ERR_IDEMPOTENCY_KEY")
    if current_user.company_id is None:
        raise ValidationError("An active company is required")

    path = request.url.path
    digest = hashlib.sha256(
        request.method.encode() + b"\0" + path.encode() + b"\0" + request.url.query.encode() + b"\0" + await request.body()
    ).hexdigest()
    company_id, user_id = current_user.company_id, current_user.id

    # A key older than the TTL is a new key.
    await db.execute(delete(IdempotencyKey).where(
        IdempotencyKey.company_id == company_id, IdempotencyKey.user_id == user_id, IdempotencyKey.key == key,
        IdempotencyKey.creation < text(f"now() - interval '{KEY_TTL_HOURS} hours'"),
    ))
    inserted = (await db.execute(
        pg_insert(IdempotencyKey)
        .values(company_id=company_id, user_id=user_id, key=key, method=request.method,
                path=path[:300], request_hash=digest)
        .on_conflict_do_nothing(constraint="uq_idempotency_keys_scope")
        .returning(IdempotencyKey.id)
    )).scalar_one_or_none()
    if inserted is not None:
        request.state.idempotency_claim = (inserted, company_id)
        return

    # Seen before. Read what the earlier request left, waiting briefly for a twin that is mid-flight.
    for attempt in range(_WAIT_FOR_ANSWER):
        row = (await db.execute(select(
            IdempotencyKey.request_hash, IdempotencyKey.status_code,
            IdempotencyKey.response_body, IdempotencyKey.content_type,
        ).where(IdempotencyKey.company_id == company_id, IdempotencyKey.user_id == user_id,
                IdempotencyKey.key == key))).one_or_none()
        if row is None:  # the earlier attempt rolled back between our insert and select; try once more
            return await idempotency_guard(request, current_user, db)
        if row.request_hash != digest:
            raise IdempotencyKeyReused(f"This {HEADER} was already used for a different request.")
        if row.status_code is not None:
            raise IdempotencyReplay(row.status_code, row.response_body or "", row.content_type)
        if attempt < _WAIT_FOR_ANSWER - 1:
            await asyncio.sleep(0.2)  # READ COMMITTED: the next select sees the twin's answer
    raise IdempotentResultUnavailable(
        "That request was already carried out, but its answer was not recorded. "
        "Look the document up before trying again."
    )


async def _record(claim: tuple[Any, Any], response: Response) -> None:
    claim_id, company_id = claim
    body = getattr(response, "body", None)
    if not isinstance(body, (bytes, bytearray)) or len(body) > _MAX_STORED_BODY:
        return  # streamed or huge: leave "done, answer unavailable"
    try:
        async with async_session_factory() as db:
            await set_company_context(db, company_id)
            await db.execute(update(IdempotencyKey).where(IdempotencyKey.id == claim_id).values(
                status_code=response.status_code,
                response_body=bytes(body).decode("utf-8"),
                content_type=response.headers.get("content-type"),
            ))
            await db.commit()
    except Exception:  # noqa: BLE001 — the work is done; a failed note must not turn it into an error
        logger.warning("idempotency_record_failed", claim_id=str(claim_id))


class IdempotentRoute(APIRoute):
    """Every POST on a router using this class honours ``Idempotency-Key`` (``/preview`` excepted:
    it writes nothing)."""

    def __init__(self, path: str, endpoint: Callable[..., Any], **kwargs: Any) -> None:
        methods = {m.upper() for m in (kwargs.get("methods") or [])}
        if "POST" in methods and not path.endswith("/preview"):
            kwargs["dependencies"] = [Depends(idempotency_guard), *(kwargs.get("dependencies") or [])]
        super().__init__(path, endpoint, **kwargs)

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        original = super().get_route_handler()

        async def handler(request: Request) -> Response:
            response = await original(request)
            claim = getattr(request.state, "idempotency_claim", None)
            if claim is not None and 200 <= response.status_code < 300:
                await _record(claim, response)
            return response

        return handler
