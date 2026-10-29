"""Integration: the Data Quality report finds the planted problems and nothing else."""

import pytest

from tests.integration.test_module03_05_supply_chain import make_item, make_warehouse

pytestmark = pytest.mark.asyncio

API = "/api/v1"
VALID_GSTIN = "27AAPFU0939F1ZV"
VALID_PAN = "AAPFU0939F"


async def _party(client, headers, path, name_key, name, tax_id=None):
    body = {name_key: name}
    if tax_id:
        body["tax_id"] = tax_id
    r = await client.post(f"{API}/{path}", json=body, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


async def _invoice(client, headers, customer_id, rate, hsn=None):
    line = {"item_name": "Widget", "qty": 1, "rate": rate}
    if hsn:
        line["hsn_sac_code"] = hsn
    r = await client.post(
        f"{API}/sales-invoices",
        json={"customer_id": customer_id, "posting_date": "2026-06-10", "items": [line]},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    s = await client.post(f"{API}/sales-invoices/{r.json()['id']}/submit", headers=headers)
    assert s.status_code == 200, s.text


async def _run(client, headers, **params):
    r = await client.get(f"{API}/analytics/reports/data-quality", params=params, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


async def test_data_quality_finds_planted_problems(ctx):
    client, _company, headers = ctx
    good = await _party(client, headers, "customers", "customer_name", "Good Co", VALID_GSTIN)
    await _party(client, headers, "customers", "customer_name", "Twin Co", VALID_GSTIN)  # same GSTIN
    await _party(client, headers, "customers", "customer_name", "Bad Co", "27AAPFU0939F1Z")  # 14 chars
    await _party(client, headers, "customers", "customer_name", "No Id Co")
    await _party(client, headers, "customers", "customer_name", "Acme Pvt Ltd")
    await _party(client, headers, "customers", "customer_name", "ACME Private Limited")
    await _party(client, headers, "suppliers", "supplier_name", "Sup Good", VALID_PAN)
    await _party(client, headers, "suppliers", "supplier_name", "Sup Bad", "XYZ")
    wh = await make_warehouse(client, headers, "Main Store")
    await make_item(client, headers, "NO-HSN", wh["id"])
    await _invoice(client, headers, good["id"], 1000, hsn="9983")  # has HSN
    await _invoice(client, headers, good["id"], 500)               # no HSN
    await _invoice(client, headers, good["id"], 0)                 # zero value

    body = await _run(client, headers, from_date="2026-04-01", to_date="2026-06-30")
    by_id = {r["check_id"]: r for r in body["rows"]}
    assert {k: v["count"] for k, v in by_id.items()} == {
        "customers-bad-tax-id": 1,
        "suppliers-bad-tax-id": 1,
        "sales-lines-no-hsn": 2,  # the 500 invoice and the zero-value one
        "zero-value-invoices": 1,
        "items-no-hsn": 1,
        "duplicate-customers": 2,  # Acme twins by name, Good/Twin by GSTIN
        "customers-no-tax-id": 3,  # No Id, Acme, ACME
    }
    # errors first, then warnings, then info
    assert [r["severity"] for r in body["rows"]] == sorted(
        (r["severity"] for r in body["rows"]), key={"Error": 0, "Warning": 1, "Info": 2}.get)
    assert body["totals"]["errors"] == 3 and body["totals"]["checks_run"] == 11
    assert by_id["customers-bad-tax-id"]["examples"] == "Bad Co"
    assert "GST portal" in by_id["customers-bad-tax-id"]["why"]


async def test_data_quality_detail_lists_affected_records(ctx):
    client, _company, headers = ctx
    await _party(client, headers, "customers", "customer_name", "Bad Co", "27AAPFU0939F1Z")
    await _party(client, headers, "customers", "customer_name", "Fine Co", VALID_PAN)

    body = await _run(client, headers, check="customers-bad-tax-id")
    assert [(r["record"], r["doctype"]) for r in body["rows"]] == [("Bad Co", "Customer")]
    assert "not a valid GSTIN or PAN" in body["rows"][0]["problem"]
    assert body["totals"]["records"] == 1

    r = await client.get(f"{API}/analytics/reports/data-quality", params={"check": "nonsense"}, headers=headers)
    assert r.status_code == 422, r.text


async def test_data_quality_on_a_clean_company_reports_nothing(ctx):
    client, _company, headers = ctx
    body = await _run(client, headers)
    assert body["rows"] == [] and body["totals"]["checks_failing"] == 0
