"""Integration: the analytics report catalogue/runner and Cash & Bank Position."""

import pytest

from tests.integration.conftest import coa_account

pytestmark = pytest.mark.asyncio

API = "/api/v1"


async def _cash_bank_accounts(client, headers):
    r = await client.get(f"{API}/analytics/reports/cash-bank-position", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


async def test_catalogue_lists_registered_reports_and_gaps(ctx):
    client, _company, headers = ctx
    r = await client.get(f"{API}/analytics/reports", headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    ids = {rep["id"] for rep in body["reports"]}
    assert "cash-bank-position" in ids
    entry = next(rep for rep in body["reports"] if rep["id"] == "cash-bank-position")
    assert [p["name"] for p in entry["params"]] == ["as_of"]
    assert "sales-rep-performance" in {t["id"] for t in body["not_tracked"]}


async def test_cash_bank_position_starts_at_zero_and_has_the_envelope(ctx):
    client, _company, headers = ctx
    body = await _cash_bank_accounts(client, headers)
    assert body["status"] == "ok"
    assert [c["key"] for c in body["columns"]] == ["account_name", "account_type", "currency", "balance"]
    assert float(body["totals"]["total_liquidity"]) == 0
    assert body["notes"], "formula/assumption notes are part of the contract"
    # the seeded India COA has at least one cash or bank account, all at zero
    assert all(float(row["balance"]) == 0 for row in body["rows"])


async def test_unknown_report_is_404_and_typo_param_is_422(ctx):
    client, _company, headers = ctx
    r = await client.get(f"{API}/analytics/reports/no-such-report", headers=headers)
    assert r.status_code == 404, r.text
    r = await client.get(
        f"{API}/analytics/reports/cash-bank-position", params={"as_off": "2026-01-01"}, headers=headers
    )
    assert r.status_code == 422, r.text
    r = await client.get(
        f"{API}/analytics/reports/cash-bank-position", params={"as_of": "not-a-date"}, headers=headers
    )
    assert r.status_code == 422, r.text


async def test_not_tracked_topic_answers_explicitly(ctx):
    client, _company, headers = ctx
    r = await client.get(f"{API}/analytics/reports/project-profitability", headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "not_tracked"
    assert body["rows"] == []
    assert "not tracked" in body["notes"][0].lower()


async def test_requires_authentication(ctx):
    client, _company, _headers = ctx
    r = await client.get(f"{API}/analytics/reports")
    assert r.status_code in (401, 403), r.text


async def _post_je(client, headers, posting_date, debit_id, credit_id, amount):
    r = await client.post(
        f"{API}/journal-entries",
        json={"posting_date": posting_date,
              "accounts": [{"account_id": debit_id, "debit": amount},
                           {"account_id": credit_id, "credit": amount}]},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    s = await client.post(f"{API}/journal-entries/{r.json()['id']}/submit", headers=headers)
    assert s.status_code == 200, s.text


async def test_cash_bank_position_balances_follow_postings_and_as_of(ctx):
    client, company, headers = ctx
    cash = await coa_account(client, company, headers, "Cash")
    other = await coa_account(client, company, headers, "Travel Expenses")
    await _post_je(client, headers, "2026-06-10", cash["id"], other["id"], 1000)  # refund in
    await _post_je(client, headers, "2026-06-20", other["id"], cash["id"], 300)  # spend out

    def cash_row(body):
        return next(r for r in body["rows"] if r["account_id"] == cash["id"])

    r = await client.get(
        f"{API}/analytics/reports/cash-bank-position", params={"as_of": "2026-06-15"}, headers=headers
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert float(cash_row(body)["balance"]) == 1000  # the later payment is not yet counted
    assert float(body["totals"]["cash"]) == 1000
    assert float(body["totals"]["total_liquidity"]) == 1000
    assert body["as_of"] == "2026-06-15"

    r = await client.get(
        f"{API}/analytics/reports/cash-bank-position", params={"as_of": "2026-06-30"}, headers=headers
    )
    body = r.json()
    assert float(cash_row(body)["balance"]) == 700
    assert float(body["totals"]["total_liquidity"]) == 700
