"""Service identity for scheduled jobs — Privacy Phase 4.

No DB: a fake session stands in for the one real query resolve_system_actor
makes (same idiom as test_audit_redaction.py's _FakeSession).
"""

import uuid

from app.services.system_actor import resolve_system_actor


class _FakeSession:
    def __init__(self, scalar_result):
        self._scalar_result = scalar_result

    async def scalar(self, _stmt):
        return self._scalar_result


async def test_resolves_to_the_seeded_account_scoped_to_the_given_company():
    system_user_id = uuid.uuid4()
    company_id = uuid.uuid4()
    db = _FakeSession(system_user_id)

    actor = await resolve_system_actor(db, company_id)

    assert actor is not None
    assert actor.id == system_user_id
    assert actor.company_id == company_id
    assert actor.roles == ["System Manager"]


async def test_returns_none_when_the_seeded_account_is_missing():
    db = _FakeSession(None)

    actor = await resolve_system_actor(db, uuid.uuid4())

    assert actor is None
