"""Integration: barcode / serial / batch scan lookup for the mobile app."""

import uuid
from datetime import date

import pytest

from tests.integration.analytics_helpers import API, tenant_session

pytestmark = pytest.mark.asyncio


async def test_scan_finds_by_barcode_code_serial_batch_and_reports_misses(ctx):
    client, company, headers = ctx
    r = await client.post(
        f"{API}/items",
        json={"item_code": "WIDGET-01", "item_name": "Widget", "stock_uom": "Nos",
              "standard_rate": 250, "barcode": "8901234567890"},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    item_id = r.json()["id"]

    async def scan(code, **params):
        resp = await client.get(f"{API}/stock/scan", params={"code": code, **params}, headers=headers)
        assert resp.status_code == 200, resp.text
        return resp.json()

    by_barcode = await scan("8901234567890")
    assert by_barcode["found"] and by_barcode["matched_on"] == "barcode"
    assert by_barcode["item"]["item_code"] == "WIDGET-01"
    assert by_barcode["item"]["uom"] == "Nos"
    assert float(by_barcode["item"]["selling_rate"]) == 250

    by_code = await scan("widget-01")  # case-insensitive
    assert by_code["matched_on"] == "item_code"

    from app.models.stock import Batch, SerialNo

    async with tenant_session(company["id"]) as db:
        cid = uuid.UUID(company["id"])
        db.add_all([
            SerialNo(company_id=cid, serial_no="SN-0001", item_id=uuid.UUID(item_id), status="In Stock"),
            Batch(company_id=cid, batch_no="LOT-7", item_id=uuid.UUID(item_id), expiry_date=date(2027, 1, 31)),
        ])
        await db.commit()
    serial = await scan("SN-0001")
    assert serial["matched_on"] == "serial_no" and serial["serial"]["status"] == "In Stock"
    assert serial["item"]["id"] == item_id
    batch = await scan("LOT-7")
    assert batch["matched_on"] == "batch_no" and batch["batch"]["expiry_date"] == "2027-01-31"

    miss = await scan("NO-SUCH-THING")
    assert miss["found"] is False and miss["item"] is None and miss["message"]
