"""AI gateway guard — Privacy Phase 3 scaffolding.

`app/services/ai_gateway.py` is interface-only today (see its module
docstring): no real caller is wired through it yet, since the OCR pipeline
it's meant to gate is deferred pending a separate integration. These tests
prove the two behaviors the architecture doc requires exist and work *before*
anything depends on them: a Tier-3 (restricted) document call is hard-blocked
regardless of vendor, and an unapproved vendor is refused outright. No DB, no
network — a fake completer stands in for the vendor call, a fake session
(same idiom as test_audit_redaction.py) stands in for the audit write.
"""

import uuid

import pytest

from app.services.ai_gateway import APPROVED_AI_VENDORS, AIGatewayRefusedError, gated


class _FakeSession:
    def __init__(self):
        self.added: list = []

    def add(self, obj):
        self.added.append(obj)


async def _fake_complete(messages, settings):
    return "ok"


async def test_tier1_document_call_passes_through_an_approved_vendor():
    complete = gated(_fake_complete, vendor="openai", sensitivity="standard")
    assert await complete([{"role": "user", "content": "hi"}], settings=None) == "ok"


async def test_tier2_document_call_passes_through_an_approved_vendor():
    complete = gated(_fake_complete, vendor="openai", sensitivity="pii")
    assert await complete([], settings=None) == "ok"


async def test_tier3_document_call_is_hard_blocked_regardless_of_vendor():
    complete = gated(_fake_complete, vendor="openai", sensitivity="restricted")
    with pytest.raises(AIGatewayRefusedError, match="Tier-3"):
        await complete([], settings=None)


async def test_tier3_refusal_is_logged_as_a_read_attempt_when_a_session_is_given():
    db = _FakeSession()
    company_id, user_id, doc_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    complete = gated(
        _fake_complete,
        vendor="openai",
        sensitivity="restricted",
        doctype="Attachment",
        document_id=doc_id,
        user_id=user_id,
        company_id=company_id,
        db=db,
    )
    with pytest.raises(AIGatewayRefusedError):
        await complete([], settings=None)
    assert len(db.added) == 1
    row = db.added[0]
    assert row.action == "READ"
    assert row.doctype == "Attachment"
    assert row.document_id == doc_id
    assert row.company_id == company_id


async def test_unapproved_vendor_is_refused_before_any_tier_check():
    complete = gated(_fake_complete, vendor="some-unvetted-vendor", sensitivity="standard")
    with pytest.raises(AIGatewayRefusedError, match="not on the approved register"):
        await complete([], settings=None)


def test_approved_vendor_list_matches_this_codebase_s_provider_vocabulary():
    # ocr_provider (app/core/config.py) is "openai" | "azure" | "disabled" —
    # the gateway's vendor names should read the same way, not invent a
    # second vocabulary for the same thing.
    assert APPROVED_AI_VENDORS <= {"openai", "azure"}
