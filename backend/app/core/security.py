"""JWT auth + password hashing.

Token model (Section 4.1):
  * access token  — 15 min, returned in the JSON body, sent as ``Authorization: Bearer``
  * refresh token — 7 days, stored in an httpOnly cookie

JWT payload: {"sub": user_uuid, "email": ..., "company_id": active company,
"roles": [...], "type": "access"|"refresh", "exp": ...}. Refresh tokens
additionally carry a "jti", checked against the ``refresh_tokens`` table
(``app/services/auth_sessions.py``) on every use — see Privacy Phase 0.
"""

import contextvars
import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

import bcrypt
import jwt
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db, set_company_context
from app.core.exceptions import AuthenticationError

_bearer = HTTPBearer(auto_error=False)

# The identity of whoever is driving the current request, published by
# ``get_tenant_db``. Read by ``services.secretarial.common`` to narrow queries to
# the entities a delegated user was actually granted (plan §8.1) — a contextvar
# rather than a parameter because that enforcement has to hold at ~40 call sites,
# and the one a future caller forgets to pass is exactly the one that matters.
#
# Default ``None`` means "no request context": background jobs, seed scripts and
# direct service calls in tests, none of which are narrowed.
current_user_var: contextvars.ContextVar["CurrentUser | None"] = contextvars.ContextVar(
    "current_user", default=None
)


# --- Passwords ---------------------------------------------------------------


def hash_password(plain: str) -> str:
    return bcrypt.hashpw(plain.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
    except ValueError:
        return False


# --- Tokens -------------------------------------------------------------------


def _create_token(claims: dict[str, Any], expires_delta: timedelta, token_type: str) -> str:
    settings = get_settings()
    payload = {
        **claims,
        "type": token_type,
        "iat": datetime.now(UTC),
        "exp": datetime.now(UTC) + expires_delta,
    }
    return jwt.encode(payload, settings.secret_key, algorithm=settings.jwt_algorithm)


def create_access_token(
    user_id: uuid.UUID,
    email: str,
    company_id: uuid.UUID | None,
    roles: list[str],
    acting_company_id: uuid.UUID | None = None,
) -> str:
    """``acting_company_id`` is the firm a delegated user is working *from*, set only
    when ``company_id`` is a tenant they reached through an engagement rather than
    their own. It is an identity fact, not a permission: nothing widens because it
    is present — it exists so the audit trail can record all three of who acted,
    from which firm, and on whose data (plan §2.2)."""
    settings = get_settings()
    return _create_token(
        {
            "sub": str(user_id),
            "email": email,
            "company_id": str(company_id) if company_id else None,
            "roles": roles,
            "acting_company_id": str(acting_company_id) if acting_company_id else None,
        },
        timedelta(minutes=settings.access_token_expire_minutes),
        "access",
    )


def create_refresh_token(user_id: uuid.UUID, jti: uuid.UUID | None = None) -> tuple[str, uuid.UUID]:
    """Returns (token, jti) — the caller persists the jti in ``refresh_tokens`` so it
    can later be revoked (logout) or checked for reuse (rotation) without trusting
    the JWT payload alone."""
    settings = get_settings()
    jti = jti or uuid.uuid4()
    token = _create_token(
        {"sub": str(user_id), "jti": str(jti)},
        timedelta(days=settings.refresh_token_expire_days),
        "refresh",
    )
    return token, jti


def decode_token(token: str, expected_type: str) -> dict[str, Any]:
    settings = get_settings()
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=[settings.jwt_algorithm])
    except jwt.ExpiredSignatureError as exc:
        raise AuthenticationError("Token has expired", code="ERR_TOKEN_EXPIRED") from exc
    except jwt.InvalidTokenError as exc:
        raise AuthenticationError("Invalid token") from exc
    if payload.get("type") != expected_type:
        raise AuthenticationError("Invalid token type")
    return payload


# --- Request identity ----------------------------------------------------------


class CurrentUser:
    """Lightweight identity resolved from the access token (no DB hit)."""

    def __init__(self, payload: dict[str, Any]) -> None:
        self.id: uuid.UUID = uuid.UUID(payload["sub"])
        self.email: str = payload.get("email", "")
        self.company_id: uuid.UUID | None = (
            uuid.UUID(payload["company_id"]) if payload.get("company_id") else None
        )
        self.roles: list[str] = payload.get("roles", [])
        # Null for an ordinary session. Set only while a delegated user is inside a
        # client's tenant — see create_access_token.
        self.acting_company_id: uuid.UUID | None = (
            uuid.UUID(payload["acting_company_id"]) if payload.get("acting_company_id") else None
        )
        # Areas where an owner limited this person to their own documents (plan §20); set per
        # request by get_tenant_db.
        self.own_documents: list[str] = []


async def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> CurrentUser:
    if credentials is None:
        raise AuthenticationError("Not authenticated")
    return CurrentUser(decode_token(credentials.credentials, "access"))


async def get_tenant_db(
    request: Request,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> AsyncSession:
    """Session with the RLS tenant context applied for the active company.

    Publishes the acting firm two ways, which is not redundancy — the two readers
    cannot both use the same one:

    * ``audit.acting_company_var`` (a contextvar) is read by ``log_audit`` deep in
      the service layer, in the same task, so every audit entry carries the firm
      without each of ~140 call sites passing it.
    * ``request.state`` is read by the delegated-read middleware in ``app.main``.
      It *cannot* use the contextvar: Starlette's ``BaseHTTPMiddleware`` runs
      ``call_next`` in a separate task, so a contextvar set down here does not
      propagate back up after the response — it reads as ``None`` there, silently.

    ``services.audit`` is imported inside the function because it imports the ORM
    models, and ``core.security`` is imported early enough that doing it at module
    scope would be a cycle.
    """
    from app.core.permissions import get_user_roles
    from app.services.audit import acting_company_var

    # The token's roles are a snapshot from when it was issued (it lives 15 minutes).
    # Access can end sooner: a business ends a practice's access, a partner removes a
    # staff member, an end date passes. So the roles every permission check uses are
    # re-read here, once per request, and a token for a company the user no longer holds
    # any role in stops working at once. 401 rather than 403: the client then refreshes,
    # finds the visit's grant gone, and steps back into the user's own company.
    # ``user_roles`` carries no RLS, so this read needs no tenant context.
    roles = await get_user_roles(db, current_user.id, current_user.company_id)
    if current_user.company_id is not None and not roles:
        raise AuthenticationError(
            "Your access to this organisation has ended.", code="ERR_COMPANY_ACCESS_ENDED"
        )
    current_user.roles = roles

    current_user_var.set(current_user)
    acting_company_var.set(current_user.acting_company_id)
    request.state.current_user = current_user
    request.state.acting_company_id = current_user.acting_company_id
    await set_company_context(db, current_user.company_id)
    await _apply_document_scope(db, current_user)
    return db


async def _apply_document_scope(db: AsyncSession, current_user: CurrentUser) -> None:
    """Own documents only (plan §20): limit the session to the user's own documents in the
    areas an owner set for them here. Owners are never limited. One small read per request,
    after the tenant is set (``member_document_scopes`` is company-isolated)."""
    from sqlalchemy import select

    from app.core.database import set_document_scope
    from app.core.document_scopes import own_only_setting
    from app.core.permissions import SUPERUSER_ROLE
    from app.models.core import MemberDocumentScope

    if current_user.company_id is None or SUPERUSER_ROLE in (current_user.roles or []):
        return
    areas = (await db.scalars(select(MemberDocumentScope.area).where(
        MemberDocumentScope.company_id == current_user.company_id,
        MemberDocumentScope.user_id == current_user.id,
    ))).all()
    current_user.own_documents = sorted(areas)
    if areas:
        await set_document_scope(db, current_user.id, own_only_setting(set(areas)))


def get_refresh_token_from_cookie(request: Request) -> str:
    token = request.cookies.get(get_settings().refresh_cookie_name)
    if not token:
        raise AuthenticationError("Missing refresh token")
    return token
