"""Handing a client their own account, re-run under real row-level security.

This is the test that would have caught the first version of ownership transfer, which
passed every ordinary integration test and failed outright in production with
``new row violates row-level security policy``: the integration schema has no policies,
so "move a row to another tenant" cannot fail there.

Everything in ``tests/integration/test_entity_transfer.py`` runs again here, against a
database built by ``alembic upgrade head`` and used as the restricted application role.
The tests below are the ones that only make sense with the policies present: they probe
the move policy itself rather than the flow built on top of it.
"""

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from tests.integration.test_entity_transfer import *  # noqa: F401,F403
from tests.integration.test_entity_transfer import (  # noqa: F401 (autouse + helpers)
    _managed_client,
    _receiver,
    _roles_seeded,
)

pytestmark = pytest.mark.asyncio


async def _move_attempt(*, as_company: str, entity_id: str, to_company: str, transfer_to: str | None):
    """Try to re-point one entity row at ``to_company``, the way the service does, but
    with the destination setting under the test's control. Returns nothing; raises if the
    database refuses."""
    from app.core.database import async_session_factory, set_company_context

    async with async_session_factory() as db:
        await set_company_context(db, as_company)
        if transfer_to is not None:
            await db.execute(
                text("SELECT set_config('app.transfer_to', :dest, true)"), {"dest": transfer_to}
            )
        await db.execute(
            text("UPDATE secretarial_entities SET company_id = CAST(:to AS uuid) WHERE id = CAST(:id AS uuid)"),
            {"to": to_company, "id": entity_id},
        )
        await db.commit()


async def test_the_database_refuses_to_move_a_row_unless_the_destination_is_named(ctx):
    """With no ``app.transfer_to`` the ordinary isolation policy is the only one that
    applies, and it rejects a row being written to another tenant."""
    client, firm, headers = ctx
    seeded = await _managed_client(client, headers, firm["id"])
    receiver = await _receiver(client, headers)

    with pytest.raises(DBAPIError, match="row-level security"):
        await _move_attempt(
            as_company=firm["id"],
            entity_id=seeded["entity_id"],
            to_company=receiver["company"]["id"],
            transfer_to=None,
        )


async def test_the_database_refuses_a_move_to_a_tenant_other_than_the_one_named(ctx):
    """Naming a destination authorises moving rows *there* and nowhere else."""
    client, firm, headers = ctx
    seeded = await _managed_client(client, headers, firm["id"])
    receiver = await _receiver(client, headers)
    bystander = await _receiver(
        client, headers, email="bystander@example.com", name="Bystander Ltd", abbr="BYST"
    )

    with pytest.raises(DBAPIError, match="row-level security"):
        await _move_attempt(
            as_company=firm["id"],
            entity_id=seeded["entity_id"],
            to_company=bystander["company"]["id"],
            transfer_to=receiver["company"]["id"],
        )


async def test_naming_a_destination_does_not_let_you_move_another_tenants_rows(ctx):
    """The move policy is for rows of the *current* tenant. A session scoped to the firm
    cannot use it to lift a row out of some third tenant."""
    client, firm, headers = ctx
    seeded = await _managed_client(client, headers, firm["id"])
    receiver = await _receiver(client, headers)
    bystander = await _receiver(
        client, headers, email="bystander@example.com", name="Bystander Ltd", abbr="BYST"
    )

    # The receiver's session names the bystander as the destination and tries to move the
    # firm's row. The row is not the receiver's, so the session cannot even see it.
    from app.core.database import async_session_factory, set_company_context

    async with async_session_factory() as db:
        await set_company_context(db, receiver["company"]["id"])
        await db.execute(
            text("SELECT set_config('app.transfer_to', :dest, true)"),
            {"dest": bystander["company"]["id"]},
        )
        result = await db.execute(
            text("UPDATE secretarial_entities SET company_id = CAST(:to AS uuid) WHERE id = CAST(:id AS uuid)"),
            {"to": bystander["company"]["id"], "id": seeded["entity_id"]},
        )
        assert result.rowcount == 0, "a tenant must not be able to move rows it cannot see"
        await db.rollback()

    from app.models.secretarial import SecretarialEntity

    still = await _row_as(SecretarialEntity, seeded["entity_id"], firm["id"])
    assert still is not None and str(still.company_id) == firm["id"]


async def test_the_destination_setting_dies_with_the_transaction(ctx):
    """``set_config(..., true)`` is transaction-local. If it leaked onto the pooled
    connection, the next request to reuse it would inherit a standing licence to move rows."""
    client, firm, headers = ctx
    receiver = await _receiver(client, headers)

    from app.core.database import async_session_factory, set_company_context

    async with async_session_factory() as db:
        await set_company_context(db, firm["id"])
        await db.execute(
            text("SELECT set_config('app.transfer_to', :dest, true)"),
            {"dest": receiver["company"]["id"]},
        )
        await db.commit()
    async with async_session_factory() as db:
        leaked = await db.scalar(text("SELECT NULLIF(current_setting('app.transfer_to', true), '')"))
    assert leaked is None


async def test_every_table_the_transfer_touches_carries_the_move_policy(ctx):  # noqa: ARG001
    """The migration's list and the ORM's closure agree -- checked against the database
    itself, so a table added to the closure but missing its policy fails here, in CI,
    rather than as a ``row-level security`` error part-way through a client's handover."""
    from app.core.database import async_session_factory
    from app.services.secretarial.ownership import closure_table_names

    async with async_session_factory() as db:
        have = set(
            (
                await db.execute(
                    text(
                        "SELECT tablename FROM pg_policies "
                        "WHERE policyname IN ('entity_transfer_in', 'entity_transfer_out') "
                        "GROUP BY tablename HAVING count(DISTINCT policyname) = 2"
                    )
                )
            )
            .scalars()
            .all()
        )
    missing = set(closure_table_names()) - have
    assert not missing, f"no move policy on: {sorted(missing)}"
    extra = have - set(closure_table_names())
    assert not extra, f"move policy on tables the closure does not include: {sorted(extra)}"


async def _row_as(model, row_id: str, company_id: str):
    from app.core.database import async_session_factory, set_company_context

    async with async_session_factory() as db:
        await set_company_context(db, company_id)
        return await db.get(model, uuid.UUID(row_id))
