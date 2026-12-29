"""Audit trail (Section 4.7) — service-layer interceptor, not a DB trigger,
so the acting user, company and client IP are captured with each entry.

Privacy Phase 1 (docs/DATA_PRIVACY_ARCHITECTURE.md §4) adds two things here:

- ``serialize_document`` can mask Tier-2/3 columns for a viewer without
  ``can_read_pii``/``can_read_restricted`` clearance — the single choke point
  both API responses (``app/services/registry.py``) and audit snapshots pass
  through, so masking is applied once rather than at every call site.
- ``redact_for_audit`` strips Tier-2/3 values before they reach
  ``audit_logs.data_before``/``data_after`` — an unencrypted, permanent,
  append-only copy is exactly the kind of second copy the tiering model exists
  to avoid. ``log_audit`` calls it automatically, so none of its ~140 existing
  call sites across the service layer needed to change.
"""

import contextvars
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Mapping

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import object_mapper

from app.core.sensitivity import Sensitivity, classify_field_name
from app.models.core import AuditLog

# Set by the request middleware in app.main
request_ip_var: contextvars.ContextVar[str | None] = contextvars.ContextVar("request_ip", default=None)

# The firm a delegated user is acting *from*, as distinct from the tenant they are
# acting *in* (``company_id``). Set by ``get_tenant_db`` off the access token's
# ``acting_company_id`` claim, which ``POST /auth/switch-company`` mints when the
# target tenant is reached through an engagement rather than owned outright.
#
# A contextvar rather than a ``log_audit`` parameter on purpose: plan §2.2 wants
# *three* facts on every entry — who acted, from which firm, on whose data — and
# threading a new argument through ~140 existing call sites would mean the one that
# got missed is silently the one that matters. Null for every ordinary in-house
# session, which is why an entry with it set reads as "an outside firm did this".
acting_company_var: contextvars.ContextVar[uuid.UUID | None] = contextvars.ContextVar(
    "acting_company_id", default=None
)

# Placeholder written into audit_logs in place of a Tier-2/3 value. Distinct from
# None/null so "redacted" is never confused with "field was actually empty".
REDACTED = "[REDACTED]"


def _sensitivity_by_doctype_name() -> dict[str, dict[str, Sensitivity]]:
    """{descriptor.name: {field_name: sensitivity}} for every registry-served
    DocType — lazily built (REGISTRY is only guaranteed populated once
    ``app.registry`` has been imported) and cached for the process lifetime."""
    if not hasattr(_sensitivity_by_doctype_name, "_cache"):
        from app.registry import REGISTRY

        _sensitivity_by_doctype_name._cache = {
            d.name: {name: spec.sensitivity for name, spec in d.field_map().items()}
            for d in REGISTRY.values()
        }
    return _sensitivity_by_doctype_name._cache


def _field_sensitivity(key: str, declared: Mapping[str, Sensitivity]) -> Sensitivity:
    """A registry FieldSpec's tier is the source of truth when one exists (a human
    decided it, deliberately, at registration time); classify_field_name is the
    fallback for every column outside the metadata engine."""
    return declared.get(key) or classify_field_name(key)


def serialize_document(
    obj: Any,
    *,
    sensitivity_map: Mapping[str, Sensitivity] | None = None,
    clearance: tuple[bool, bool] | None = None,
) -> dict[str, Any]:
    """JSON-safe snapshot of an ORM row's column values.

    With ``clearance`` omitted, every column is returned as-is — the shape every
    existing caller (audit before/after snapshots, internal service logic) relies
    on; ``log_audit`` redacts separately before persisting (see
    ``redact_for_audit``). Pass ``clearance`` (from
    ``app.core.permissions.get_field_clearance``) together with
    ``sensitivity_map`` (e.g. a registry ``DocTypeDescriptor.field_map()``, reduced
    to its ``sensitivity`` values) to mask Tier-2/3 columns the viewer isn't
    cleared for — the API-response path (``app/services/registry.py``). A column
    with no entry in ``sensitivity_map`` falls back to ``classify_field_name``.
    """
    data: dict[str, Any] = {}
    for column in object_mapper(obj).columns:
        value = getattr(obj, column.key)
        if isinstance(value, (uuid.UUID, Decimal)):
            value = str(value)
        elif isinstance(value, (datetime, date)):
            value = value.isoformat()
        data[column.key] = value

    if clearance is not None:
        declared = sensitivity_map or {}
        for key, value in data.items():
            if value is None:
                continue
            if is_masked(key, declared, clearance):
                data[key] = None

    return data


def is_masked(key: str, declared: Mapping[str, Sensitivity], clearance: tuple[bool, bool]) -> bool:
    """Whether ``serialize_document`` hides ``key`` from a viewer with ``clearance``.

    The one rule for both directions: a response masks these fields to null, and the
    metadata engine's update path (``app/services/registry.py``) must therefore not take
    a null coming back for them as "clear it"."""
    can_read_pii, can_read_restricted = clearance
    tier = _field_sensitivity(key, declared)
    if tier == "pii":
        return not can_read_pii
    if tier == "restricted":
        return not can_read_restricted
    return False


def redact_for_audit(data: dict[str, Any], *, doctype: str | None = None) -> dict[str, Any]:
    """Replace Tier-2/3 values with ``REDACTED`` before they're written into
    ``audit_logs`` — called automatically by ``log_audit``, not by its callers."""
    declared = _sensitivity_by_doctype_name().get(doctype or "", {})
    out = dict(data)
    for key, value in data.items():
        if value is None:
            continue
        if _field_sensitivity(key, declared) in ("pii", "restricted"):
            out[key] = REDACTED
    return out


def json_safe(value: Any) -> Any:
    """Make a payload storable in a JSONB column.

    Audit payloads are built by ~140 call sites, and most pass plain dicts of whatever they
    have to hand -- including datetimes, UUIDs and Decimals, which ``json.dumps`` rejects.
    The failure is at flush time, far from the cause, and it takes the caller's whole
    transaction with it: a circular whose tally carried its ``expires_at`` could not record
    the vote that settled it. Converting here, once, means a call site cannot get this wrong.
    """
    if isinstance(value, dict):
        return {str(k): json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [json_safe(v) for v in value]
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, (uuid.UUID, Decimal)):
        return str(value)
    return value


async def log_audit(
    db: AsyncSession,
    *,
    doctype: str,
    document_id: uuid.UUID | None,
    action: str,
    user_id: uuid.UUID | None,
    company_id: uuid.UUID | None,
    data_before: dict[str, Any] | None = None,
    data_after: dict[str, Any] | None = None,
) -> None:
    db.add(
        AuditLog(
            doctype=doctype,
            document_id=document_id,
            action=action,
            user_id=user_id,
            company_id=company_id,
            data_before=json_safe(redact_for_audit(data_before, doctype=doctype))
            if data_before is not None
            else None,
            data_after=json_safe(redact_for_audit(data_after, doctype=doctype))
            if data_after is not None
            else None,
            ip_address=request_ip_var.get(),
            acting_company_id=acting_company_var.get(),
        )
    )


async def log_read(
    db: AsyncSession,
    *,
    doctype: str,
    document_id: uuid.UUID | None,
    user_id: uuid.UUID | None,
    company_id: uuid.UUID | None,
) -> None:
    """Mandatory Tier-3 read audit (architecture §4: "every read audited"). No
    payload: this records *that* restricted data was viewed, not what it was — the
    value itself lives in the response, not in a second permanent copy.

    Also carries the delegated-access obligation of plan §2.2.1: a firm reading a
    client's reports or ledger is recorded coarsely (report opened, ledger queried)
    with the firm on the row, which is what lets a client answer "what did they
    look at" without the log drowning in row-level noise.
    """
    db.add(
        AuditLog(
            doctype=doctype,
            document_id=document_id,
            action="READ",
            user_id=user_id,
            company_id=company_id,
            ip_address=request_ip_var.get(),
            acting_company_id=acting_company_var.get(),
        )
    )
