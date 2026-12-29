"""Unit: the metadata engine's update keeps values the caller was never shown.

The API path is in tests/integration/test_registry_masked_save.py; this pins the rule
(``app.services.registry._keep_masked_values``) and the assumption it rests on."""

from app.registry import REGISTRY
from app.services.audit import _field_sensitivity, is_masked
from app.services.registry import _keep_masked_values

NO_CLEARANCE = (False, False)
PII_ONLY = (True, False)
FULL = (True, True)


def test_blank_values_of_hidden_fields_are_dropped():
    data = {"first_name": "Asha", "email_id": None, "mobile_no": "", "phone": None, "designation": None}
    _keep_masked_values(REGISTRY["contact"], data, NO_CLEARANCE)
    # Hidden personal fields left out, so the stored values stay; standard fields untouched,
    # including a deliberate null.
    assert data == {"first_name": "Asha", "designation": None}


def test_a_typed_value_of_a_hidden_field_is_kept():
    data = {"email_id": "new@example.com", "mobile_no": None}
    _keep_masked_values(REGISTRY["contact"], data, NO_CLEARANCE)
    assert data == {"email_id": "new@example.com"}


def test_with_clearance_a_null_still_clears():
    data = {"email_id": None, "mobile_no": ""}
    _keep_masked_values(REGISTRY["contact"], data, PII_ONLY)
    assert data == {"email_id": None, "mobile_no": ""}
    data = {"account_number": None, "iban": ""}
    _keep_masked_values(REGISTRY["bank-account"], data, FULL)
    assert data == {"account_number": None, "iban": ""}


def test_the_rule_matches_the_masking_of_every_registered_field():
    # Whatever a read masks, an update must protect: both go through is_masked.
    for descriptor in REGISTRY.values():
        declared = {spec.name: spec.sensitivity for spec in descriptor.fields}
        for spec in descriptor.fields:
            if not spec.is_persisted:
                continue
            data = {spec.name: None}
            _keep_masked_values(descriptor, data, NO_CLEARANCE)
            assert (spec.name not in data) == is_masked(spec.name, declared, NO_CLEARANCE), (
                descriptor.slug, spec.name,
            )


def test_no_registered_child_table_has_a_sensitive_field():
    # Child rows are replaced wholesale on update, so a masked child value could not be
    # kept the same way. If this fails, update_document must merge child rows first.
    offenders = []
    for descriptor in REGISTRY.values():
        for child in descriptor.children:
            declared = {spec.name: spec.sensitivity for spec in child.fields}
            for column in child.model.__table__.columns:
                if _field_sensitivity(column.key, declared) != "standard":
                    offenders.append(f"{descriptor.slug}.{child.field}.{column.key}")
    assert offenders == []
