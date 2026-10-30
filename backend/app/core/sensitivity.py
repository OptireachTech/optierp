"""Field-level data classification — Privacy Phase 1.

See ``docs/DATA_PRIVACY_ARCHITECTURE.md`` §1 (the tier table) and §4 (field-level
sensitivity), and ``docs/PRIVACY_IMPLEMENTATION_PLAN.md`` §3.1-3.2.

Two independent mechanisms tag a field's tier, both feeding the same three values:

- ``FieldSpec.sensitivity`` (``app/registry/base.py``) — the metadata-engine path.
  No default: a descriptor can't be registered without deciding a tier, so this
  never drifts silently.
- ``pii_field()`` / ``restricted_field()`` below — for bespoke Pydantic schemas
  outside the registry (most of the app). These aren't enforced at import time the
  way ``FieldSpec`` is; ``tests/unit/test_sensitivity_coverage.py`` is the safety
  net, scanning every schema field against ``classify_field_name`` and failing if a
  name that *looks* sensitive has no explicit tag.

``classify_field_name`` is also the fallback ``redact_for_audit`` (``app/services/
audit.py``) uses for ORM objects that aren't registry-served (most of them) and so
have no ``FieldSpec`` to consult.
"""

from typing import Any, Literal

from pydantic import Field
from pydantic.fields import FieldInfo

# Tier 0/1 (operational & financial — kept plaintext, RLS + RBAC only), Tier 2
# (identifying — email, phone, address, PAN, bank/IBAN), Tier 3 (restricted — KYC,
# DIN, DOB, identity documents; every read is audit-logged).
Sensitivity = Literal["standard", "pii", "restricted"]

_JSON_SCHEMA_EXTRA_KEY = "sensitivity"

# Name fragments that mark a field as at least Tier 2/3 by convention — the same
# vocabulary the architecture doc itself uses (§4: "email, phone, pan, bank, iban,
# din, dob, kyc, address..."). Token-matched against "_"-split field names, not
# substring-matched, so "is_company_account" doesn't false-positive on "pan" (it's
# a substring of "company"). A trailing "_id"/"id" is always a foreign/primary key
# reference in this codebase's naming convention (customer_id, bank_id, ...), never
# a raw value, so it's never flagged — except "email_id", a Frappe-style "<Thing>
# ID" name that actually means "the email address", not a row reference.
_PII_TOKENS = frozenset(
    {"email", "phone", "mobile", "address", "pan", "bank", "iban", "swift", "ifsc", "upi", "pincode"}
)
_RESTRICTED_TOKENS = frozenset({"din", "dob", "kyc", "aadhaar", "passport", "dsc"})
_PII_BIGRAMS = frozenset({("account", "number"), ("account", "no")})
_EXPLICIT_PII_NAMES = frozenset({"email_id"})
_EXPLICIT_RESTRICTED_NAMES = frozenset({"date_of_birth"})


def classify_field_name(name: str) -> Sensitivity:
    """Best-effort tier for a bare field name — the fallback for fields with no
    explicit tag (a FieldSpec, or a pii_field()/restricted_field() default)."""
    name = name.lower()
    if name in _EXPLICIT_RESTRICTED_NAMES:
        return "restricted"
    if name in _EXPLICIT_PII_NAMES:
        return "pii"
    if name.endswith("_id") or name == "id":
        return "standard"
    tokens = name.split("_")
    tokenset = set(tokens)
    if tokenset & _RESTRICTED_TOKENS:
        return "restricted"
    if tokenset & _PII_TOKENS:
        return "pii"
    if any(pair in _PII_BIGRAMS for pair in zip(tokens, tokens[1:])):
        return "pii"
    return "standard"


def standard_field(**kwargs: Any) -> FieldInfo:
    """Pydantic ``Field()`` explicitly tagged Tier 0/1 — for a field whose *name*
    matches the sensitive-name heuristic but genuinely isn't sensitive (a boolean
    toggle like ``send_email``, a container like ``bank: BankDetails`` whose own
    leaf fields carry the real tags, a dropdown-options list). Overriding on
    purpose and in writing beats leaving the guard test unable to tell "reviewed,
    not sensitive" from "never looked at"."""
    extra = dict(kwargs.pop("json_schema_extra", None) or {})
    extra[_JSON_SCHEMA_EXTRA_KEY] = "standard"
    return Field(json_schema_extra=extra, **kwargs)


def pii_field(**kwargs: Any) -> FieldInfo:
    """Pydantic ``Field()`` tagged Tier 2 — see the module docstring."""
    extra = dict(kwargs.pop("json_schema_extra", None) or {})
    extra[_JSON_SCHEMA_EXTRA_KEY] = "pii"
    return Field(json_schema_extra=extra, **kwargs)


def restricted_field(**kwargs: Any) -> FieldInfo:
    """Pydantic ``Field()`` tagged Tier 3 — see the module docstring."""
    extra = dict(kwargs.pop("json_schema_extra", None) or {})
    extra[_JSON_SCHEMA_EXTRA_KEY] = "restricted"
    return Field(json_schema_extra=extra, **kwargs)


def declared_sensitivity(field_info: FieldInfo) -> Sensitivity | None:
    """The explicit tier on a Pydantic field, if pii_field()/restricted_field() set
    one — None when the field carries no tag at all (test_sensitivity_coverage.py
    only requires a tag on fields classify_field_name would flag)."""
    extra = field_info.json_schema_extra
    if isinstance(extra, dict):
        value = extra.get(_JSON_SCHEMA_EXTRA_KEY)
        if value in ("standard", "pii", "restricted"):
            return value
    return None
