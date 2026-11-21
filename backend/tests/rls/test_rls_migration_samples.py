"""The sample exports in docs/migration, imported and rolled back under real RLS.

These are the files testers are handed, so they are the files that must work. Run end
to end they turned up what no synthetic fixture had (2026-11-21):

* every sales order failed — ``submit_sales_order`` returns ``(order, warnings)``;
* a Tally godown that holds stock *and* has sub-godowns ("Main Warehouse") was refused
  as a group warehouse, and stock with no godown at all had nowhere to go;
* a batch number on an item not managed in batches failed the whole voucher;
* Zoho stock adjustments name their warehouse by id (WH002), which nothing translated;
* rollback stopped working at the first document it could not cancel: the failed
  cancel's rollback expired the session and every later cancel died with
  MissingGreenlet, leaving 480 of 501 documents live.
"""
# ruff: noqa: F811 -- pytest fixtures are imported by name

import asyncio
import base64
import uuid
from pathlib import Path

import pytest

from tests.rls.test_rls_organisations import API, _signup, app_client  # noqa: F401

pytestmark = pytest.mark.asyncio

SAMPLES = Path(__file__).resolve().parents[3] / "docs" / "migration"
IMPORTS = f"{API}/migration/imports"


async def _import(client, headers, path: Path, **options) -> dict:
    body = {"file_name": path.name, "title": path.name,
            "content_base64": base64.b64encode(path.read_bytes()).decode("ascii")}
    if options:
        body["options"] = options
    resp = await client.post(IMPORTS, json=body, headers=headers)
    assert resp.status_code == 201, resp.text
    imp = resp.json()
    assert (await client.post(f"{IMPORTS}/{imp['id']}/automap", headers=headers)).status_code == 200
    assert (await client.post(f"{IMPORTS}/{imp['id']}/run", headers=headers)).status_code == 202

    from app.services.migration import background

    loop = asyncio.get_running_loop()
    deadline = loop.time() + 300
    while (await client.get(f"{IMPORTS}/{imp['id']}/status", headers=headers)).json()["is_running"]:
        assert loop.time() < deadline, "the import never finished"
        await asyncio.sleep(0.5)
    while background.active_run_count():
        await asyncio.sleep(0.1)
    return (await client.get(f"{IMPORTS}/{imp['id']}/summary", headers=headers)).json()


async def _records(client, headers, import_id, **params) -> list[dict]:
    resp = await client.get(f"{IMPORTS}/{import_id}/records", headers=headers, params={"limit": 500, **params})
    assert resp.status_code == 200, resp.text
    return resp.json()["items"]


def _messages(rows: list[dict]) -> list[str]:
    return [m["message"] for r in rows for m in (r.get("messages") or [])]


async def _gl(company_id: str) -> tuple[float, float, int]:
    """(debit, credit, accounts not netting to zero) straight from the ledger."""
    from sqlalchemy import func, select

    from app.core.database import async_session_factory, set_company_context
    from app.models.accounts.gl import GLEntry

    async with async_session_factory() as db:
        await set_company_context(db, uuid.UUID(company_id))
        dr, cr = (await db.execute(select(func.sum(GLEntry.debit), func.sum(GLEntry.credit)))).one()
        nets = (await db.execute(
            select(func.sum(GLEntry.debit - GLEntry.credit)).group_by(GLEntry.account_id)
        )).scalars().all()
    return float(dr or 0), float(cr or 0), sum(1 for n in nets if abs(n or 0) > 0.005)


async def _warehouses(company_id: str) -> dict[str, tuple[bool, str | None]]:
    """name -> (is_group, parent name)."""
    from sqlalchemy import select
    from sqlalchemy.orm import aliased

    from app.core.database import async_session_factory, set_company_context
    from app.models.stock import Warehouse

    parent = aliased(Warehouse)
    async with async_session_factory() as db:
        await set_company_context(db, uuid.UUID(company_id))
        rows = (await db.execute(
            select(Warehouse.warehouse_name, Warehouse.is_group, parent.warehouse_name)
            .outerjoin(parent, parent.id == Warehouse.parent_warehouse_id)
        )).all()
    return {name: (is_group, parent_name) for name, is_group, parent_name in rows}


async def _rollback_is_clean(client, headers, import_id, company_id) -> None:
    resp = await client.post(f"{IMPORTS}/{import_id}/rollback", headers=headers)
    assert resp.status_code == 200, resp.text
    result = resp.json()
    assert result["failed"] == [], result["failed"][:5]
    assert result["cancelled"] > 400
    _dr, _cr, still_open = await _gl(company_id)
    assert still_open == 0, f"{still_open} accounts still carry a balance after the rollback"


async def test_the_tally_sample_dump_imports_everything_its_data_allows(app_client):
    client = app_client
    owner, tok = await _signup(client, "business", "Sample Dump Pvt Ltd", "owner@sampledump.in",
                               source_system="tally")
    summary = await _import(client, owner, SAMPLES / "Tally_ERP_Complete_Sample_Dump_500_Transactions.xlsx",
                            allow_negative_stock=True)
    session = summary["session"]
    entities = {e["entity_key"]: e for e in summary["entities"]}

    # What is left is the file's own: six journals post to a ledger it never defines,
    # and both budgets are set on groups. Nothing else.
    assert session["status"] == "Partially Imported", session["error_message"]
    failed = {k: e["failed"] for k, e in entities.items() if e["failed"]}
    assert failed == {"voucher_journal": 6, "budget": 2}, failed
    errors = _messages(await _records(client, owner, session["id"], status="Error"))
    assert sum("'Rent Payable' is not mapped" in m for m in errors) == 6
    assert sum("is a group, and budgets here are set per ledger" in m for m in errors) == 2

    # Orders, deliveries and stock journals all arrive.
    for key in ("voucher_sales_order", "voucher_purchase_order", "voucher_delivery_note",
                "voucher_receipt_note", "voucher_stock_journal", "voucher_physical_stock"):
        assert entities[key]["created"] == entities[key]["total"], (key, entities[key])

    # "Main Warehouse" has sub-godowns and stock of its own; stock with no godown goes
    # where Tally keeps it.
    houses = await _warehouses(tok["company_id"])
    assert houses["Main Warehouse"] == (True, None)
    assert houses["Main Warehouse (own stock)"] == (False, "Main Warehouse")
    assert houses["Mumbai Store"] == (False, "Main Warehouse")
    assert houses["Main Location"][0] is False

    # Batch numbers on items not managed in batches are left out, and the row says so.
    warned = _messages(await _records(client, owner, session["id"], entity_key="voucher_delivery_note"))
    assert any("not batch-tracked here" in m for m in warned)

    dr, cr, _ = await _gl(tok["company_id"])
    assert dr > 0 and abs(dr - cr) < 0.01

    await _rollback_is_clean(client, owner, session["id"], tok["company_id"])


async def test_the_zoho_sample_finds_its_warehouses_by_id_and_says_why_stock_falls_short(app_client):
    client = app_client
    owner, tok = await _signup(client, "business", "Sample Zoho Pvt Ltd", "owner@samplezoho.in",
                               source_system="zoho")
    summary = await _import(client, owner, SAMPLES / "Zoho_Books_Complete_Sample_Backup_500_Transactions.xlsx")
    session = summary["session"]
    adjustments = next(e for e in summary["entities"] if e["entity_key"] == "voucher_stock_journal")

    # Adjustments name "WH002"; that is the Pune Warehouse, not a missing warehouse.
    # Three take out more than the file ever put in, and say how to import them anyway.
    assert (adjustments["created"], adjustments["failed"]) == (7, 3), adjustments
    errors = _messages(await _records(client, owner, session["id"], status="Error"))
    assert len(errors) == 3
    assert all("Insufficient stock" in m and "Let stock go below zero" in m for m in errors), errors

    await _rollback_is_clean(client, owner, session["id"], tok["company_id"])


async def test_the_flat_tally_sample_imports_and_rolls_back_whole(app_client):
    client = app_client
    owner, tok = await _signup(client, "business", "Sample Flat Pvt Ltd", "owner@sampleflat.in",
                               source_system="tally")
    summary = await _import(client, owner, SAMPLES / "Tally_Sample_500_Transactions_OptiERP.xlsx")
    session = summary["session"]
    assert session["status"] == "Imported" and session["error_count"] == 0, session["error_message"]
    # 501 documents, several invoices listed before the payments against them.
    await _rollback_is_clean(client, owner, session["id"], tok["company_id"])
