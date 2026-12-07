"""Audit-redaction guard — Privacy Phase 1.

``docs/DATA_PRIVACY_ARCHITECTURE.md`` §4 flags ``audit_logs`` as "an unencrypted,
permanent, append-only second copy of every PII field" if nothing strips Tier-2/3
values before they're written. These tests prove ``redact_for_audit`` does that for
a registry-served model (using its ``FieldSpec.sensitivity`` as the source of
truth) and for an arbitrary dict keyed only by column name (the
``classify_field_name`` fallback for the ~140 ``log_audit`` call sites outside the
registry) — and that ``log_audit`` itself applies it, so no caller has to.

Runs without a database (introspection only, same idiom as test_descriptor_drift.py
and test_rls_coverage.py) — Contact is built in memory, never flushed.
"""

import uuid

from sqlalchemy.orm import configure_mappers

from app.models.selling import Contact
from app.registry import REGISTRY
from app.services.audit import REDACTED, log_audit, redact_for_audit, serialize_document


def _sample_contact() -> Contact:
    configure_mappers()
    return Contact(
        id=uuid.uuid4(),
        company_id=uuid.uuid4(),
        first_name="Asha",
        last_name="Rao",
        email_id="asha@example.com",
        mobile_no="+91-9000000000",
        phone="+91-8000000000",
        designation="CFO",
        disabled=False,
    )


def test_contact_is_registry_served_with_pii_fields():
    # Guards the fixture itself: if Contact's descriptor or tagging ever changes,
    # this test should fail loudly here rather than the assertions below going
    # quietly untested.
    descriptor = REGISTRY["contact"]
    tiers = {f.name: f.sensitivity for f in descriptor.fields}
    assert tiers["email_id"] == "pii"
    assert tiers["mobile_no"] == "pii"
    assert tiers["phone"] == "pii"
    assert tiers["first_name"] == "standard"


def test_redact_for_audit_uses_registry_sensitivity_for_a_known_doctype():
    contact = _sample_contact()
    raw = serialize_document(contact)  # the unmasked snapshot log_audit's callers build
    assert raw["email_id"] == "asha@example.com"  # sanity: the fixture really is unmasked

    redacted = redact_for_audit(raw, doctype="Contact")

    assert redacted["email_id"] == REDACTED
    assert redacted["mobile_no"] == REDACTED
    assert redacted["phone"] == REDACTED
    # Tier-1 fields are untouched — redaction targets tier, not doctype wholesale.
    assert redacted["first_name"] == "Asha"
    assert redacted["last_name"] == "Rao"
    assert redacted["designation"] == "CFO"
    assert redacted["disabled"] is False


def test_redact_for_audit_falls_back_to_name_heuristic_for_unregistered_doctypes():
    # "Sales Invoice" (and most doctypes) aren't registry-served — no FieldSpec to
    # consult — so redact_for_audit must fall back to classify_field_name.
    raw = {"customer_name": "Acme Pvt Ltd", "contact_email": None, "email": "buyer@acme.example", "grand_total": "1180.00"}
    redacted = redact_for_audit(raw, doctype="Sales Invoice")

    assert redacted["email"] == REDACTED
    assert redacted["contact_email"] is None  # None values are never rewritten to REDACTED
    assert redacted["customer_name"] == "Acme Pvt Ltd"  # name isn't in the Tier-2 vocabulary
    assert redacted["grand_total"] == "1180.00"


def test_redact_for_audit_with_no_doctype_still_applies_the_heuristic():
    redacted = redact_for_audit({"pan": "ABCDE1234F", "status": "Active"}, doctype=None)
    assert redacted["pan"] == REDACTED
    assert redacted["status"] == "Active"


class _FakeSession:
    """Enough of AsyncSession for log_audit: a synchronous .add() that records
    what it was given, no DB, no commit."""

    def __init__(self):
        self.added: list = []

    def add(self, obj):
        self.added.append(obj)


async def test_log_audit_redacts_before_persisting():
    db = _FakeSession()
    contact = _sample_contact()
    await log_audit(
        db,
        doctype="Contact",
        document_id=contact.id,
        action="INSERT",
        user_id=uuid.uuid4(),
        company_id=contact.company_id,
        data_after=serialize_document(contact),
    )
    assert len(db.added) == 1
    row = db.added[0]
    assert row.data_after["email_id"] == REDACTED
    assert row.data_after["mobile_no"] == REDACTED
    assert row.data_after["first_name"] == "Asha"


async def test_log_audit_tolerates_missing_before_after():
    db = _FakeSession()
    await log_audit(
        db,
        doctype="Contact",
        document_id=uuid.uuid4(),
        action="DELETE",
        user_id=uuid.uuid4(),
        company_id=uuid.uuid4(),
    )
    row = db.added[0]
    assert row.data_before is None
    assert row.data_after is None
