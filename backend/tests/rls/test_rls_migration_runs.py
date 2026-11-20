"""Data-migration runs under real RLS: the ways a run used to get stuck on "Importing".

Reported 2026-11-20 from a real Tally file: the progress bar sat at "Importing —
cost_centre… 0%" for ever. Three faults, none visible in tests/integration (which runs
as a superuser, so RLS never applies there):

* a run whose **last row in a stage failed** crashed: the row's rollback expired the
  import object and the heartbeat read ``session.id`` off it (MissingGreenlet);
* the crash backstop then tried to mark the run Failed in a session **with no tenant
  context**, matched no row under FORCE RLS, and the run stayed "Importing";
* the stale-run **reaper** swept with no tenant context too, so it never retired anything.
"""

import asyncio
import base64
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

pytestmark = pytest.mark.asyncio

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "migration" / "masters.xml"


async def _upload(client, headers) -> dict:
    body = {
        "file_name": "masters.xml",
        "content_base64": base64.b64encode(FIXTURE.read_bytes()).decode("ascii"),
        "title": "Tally masters",
        "opening_date": "2026-04-01",
    }
    resp = await client.post("/api/v1/migration/imports", json=body, headers=headers)
    assert resp.status_code == 201, resp.text
    imp = resp.json()
    assert (await client.post(f"/api/v1/migration/imports/{imp['id']}/automap", headers=headers)).status_code == 200
    return imp


async def _status(client, headers, import_id) -> dict:
    resp = await client.get(f"/api/v1/migration/imports/{import_id}/status", headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


async def _run_and_wait(client, headers, import_id, *, timeout: float = 60.0) -> dict:
    """Start the run, then poll like the browser does. Returns the last status, which
    is still ``is_running`` if the run got stuck (the old behaviour)."""
    from app.services.migration import background

    resp = await client.post(f"/api/v1/migration/imports/{import_id}/run", headers=headers)
    assert resp.status_code == 202, resp.text
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while True:
        status = await _status(client, headers, import_id)
        if not status["is_running"] or loop.time() > deadline:
            break
        await asyncio.sleep(0.25)
    while background.active_run_count() and loop.time() < deadline:
        await asyncio.sleep(0.05)
    return status


async def _force_stuck(company_id: str, import_id: str, *, minutes_ago: int) -> None:
    """What a dead run leaves behind: "Importing", heartbeat stopped some time ago."""
    from sqlalchemy import update

    from app.core.database import async_session_factory, set_company_context
    from app.models.migration import MigrationImport

    async with async_session_factory() as db:
        await set_company_context(db, uuid.UUID(company_id))
        await db.execute(
            update(MigrationImport)
            .where(MigrationImport.id == uuid.UUID(import_id))
            .values(status="Importing", heartbeat_at=datetime.now(timezone.utc) - timedelta(minutes=minutes_ago))
        )
        await db.commit()


async def test_a_failed_master_row_is_reported_and_the_bar_ends_full(ctx, monkeypatch):
    from app.core.exceptions import ValidationError
    from app.services.migration.importers import masters as master_importers

    real = master_importers.import_ledgers

    async def last_ledger_fails(context, rows):
        await real(context, rows[:-1])
        async with context.row(rows[-1]):
            raise ValidationError("Forced failure on the last ledger of the stage")

    monkeypatch.setattr(master_importers, "import_ledgers", last_ledger_fails)
    client, _company, headers = ctx
    imp = await _upload(client, headers)

    status = await _run_and_wait(client, headers, imp["id"])

    assert status["status"] == "Partially Imported", status
    assert status["error_count"] >= 1 and status["imported_count"] > 0
    # The bar was fed from counters written only at the very end; it now ends full.
    assert status["percent"] == 100 and status["processed"] > 0

    # The failed row says why, and a second run resumes rather than refusing.
    rows = (await client.get(f"/api/v1/migration/imports/{imp['id']}/records",
                             params={"status": "Error"}, headers=headers)).json()["items"]
    assert any("Forced failure" in m["message"] for r in rows for m in (r.get("messages") or []))


async def test_the_reaper_retires_a_stuck_run_under_rls(ctx):
    from app.services.migration.background import reap_stale_runs

    client, company, headers = ctx
    imp = await _upload(client, headers)

    await _force_stuck(company["id"], imp["id"], minutes_ago=5)
    assert await reap_stale_runs() == 0  # still within the 15-minute grace
    assert (await _status(client, headers, imp["id"]))["status"] == "Importing"

    await _force_stuck(company["id"], imp["id"], minutes_ago=30)
    assert await reap_stale_runs() == 1
    after = await _status(client, headers, imp["id"])
    assert after["status"] == "Failed" and "stopped responding" in after["error_message"]

    # Failed is resumable: the run picks up what is left.
    resumed = await _run_and_wait(client, headers, imp["id"])
    assert resumed["status"] in ("Imported", "Partially Imported"), resumed


async def test_the_crash_backstop_marks_the_run_failed_under_rls(ctx):
    from app.services.migration import background

    client, company, headers = ctx
    imp = await _upload(client, headers)
    await _force_stuck(company["id"], imp["id"], minutes_ago=0)

    await background._mark_failed(uuid.UUID(imp["id"]), uuid.UUID(company["id"]), "The import stopped unexpectedly.")

    after = await _status(client, headers, imp["id"])
    assert after["status"] == "Failed" and after["error_message"] == "The import stopped unexpectedly."


async def test_a_run_whose_last_voucher_in_a_batch_fails_still_finishes(ctx, monkeypatch):
    """The reported crash: the heartbeat after a voucher batch whose last row failed."""
    from app.core.exceptions import ValidationError
    from app.services.migration.importers import vouchers as voucher_importers
    from tests.integration.test_migration_import import TALLY_XML

    async def receipts_fail(context, rows):
        for row in rows:
            async with context.row(row):
                raise ValidationError("Forced failure on the receipt")

    monkeypatch.setattr(voucher_importers, "import_payments", receipts_fail)
    client, _company, headers = ctx
    body = {"file_name": "acme.xml", "title": "Acme FY26",
            "content_base64": base64.b64encode(TALLY_XML.encode("utf-8")).decode("ascii")}
    resp = await client.post("/api/v1/migration/imports", json=body, headers=headers)
    assert resp.status_code == 201, resp.text
    imp = resp.json()
    await client.post(f"/api/v1/migration/imports/{imp['id']}/automap", headers=headers)

    status = await _run_and_wait(client, headers, imp["id"])

    assert status["status"] == "Partially Imported", status
    assert status["percent"] == 100
