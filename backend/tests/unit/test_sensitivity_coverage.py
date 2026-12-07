"""Sensitivity-coverage guard — Privacy Phase 1.

``FieldSpec.sensitivity`` (app/registry/base.py) forces a tier decision at import
time for every field the metadata engine serves — but most of this app's data
moves through bespoke, hand-written Pydantic schemas (app/schemas/**), which
FieldSpec never touches. This is the safety net for those: any schema field whose
*name* matches the same known-sensitive vocabulary the architecture doc uses
(email, phone, pan, bank, iban, din, dob, kyc, address...) must carry an explicit
``pii_field()``/``restricted_field()`` tag (app/core/sensitivity.py) — a bare
``Field()`` or plain default isn't enough, even if the value would otherwise be
correct, because an untagged field can't be found and masked by
``serialize_document``/``redact_for_audit`` if it's ever routed through them.

Runs without a database (introspection only) — same idiom as test_descriptor_drift.py.
"""

import importlib
import pkgutil

import pytest
from pydantic import BaseModel

import app.schemas
from app.core.sensitivity import classify_field_name, declared_sensitivity


def _iter_schema_models():
    """Every Pydantic BaseModel *defined* (not merely imported) in app.schemas.**."""
    for module_info in pkgutil.walk_packages(app.schemas.__path__, prefix="app.schemas."):
        module = importlib.import_module(module_info.name)
        for attr_name in dir(module):
            obj = getattr(module, attr_name)
            if (
                isinstance(obj, type)
                and issubclass(obj, BaseModel)
                and obj.__module__ == module.__name__
            ):
                yield module.__name__, obj


def _offenders() -> list[str]:
    offenders = []
    for module_name, model in _iter_schema_models():
        for field_name, field_info in model.model_fields.items():
            heuristic = classify_field_name(field_name)
            if heuristic == "standard":
                continue
            if declared_sensitivity(field_info) is None:
                offenders.append(
                    f"{module_name}.{model.__name__}.{field_name} "
                    f"(looks like tier={heuristic!r} by name, but carries no explicit tag)"
                )
    return offenders


def test_schemas_are_reachable():
    models = list(_iter_schema_models())
    assert models, "No Pydantic models found under app.schemas — walk_packages found nothing."


def test_known_sensitive_fields_carry_an_explicit_tier():
    offenders = _offenders()
    assert not offenders, (
        "These schema fields match a known-sensitive name pattern (see "
        "app/core/sensitivity.py::classify_field_name) but have no pii_field()/"
        "restricted_field() tag:\n" + "\n".join(sorted(offenders))
    )


@pytest.mark.parametrize(
    "name,expected",
    [
        ("email_id", "pii"),
        ("email", "pii"),
        ("phone", "pii"),
        ("mobile_no", "pii"),
        ("address_line1", "pii"),
        ("pan", "pii"),
        ("iban", "pii"),
        ("account_number", "pii"),
        ("din", "restricted"),
        ("date_of_birth", "restricted"),
        ("kyc_status", "restricted"),
        # Foreign keys are references, not raw values — never flagged, even when
        # the name contains a sensitive word (bank_id, gl_account_id, ...).
        ("bank_id", "standard"),
        ("gl_account_id", "standard"),
        ("customer_id", "standard"),
        # A name/title alone isn't in the architecture's Tier-2 list (§4) —
        # tagging it would defeat every list view that shows it.
        ("customer_name", "standard"),
    ],
)
def test_classify_field_name_examples(name, expected):
    assert classify_field_name(name) == expected
