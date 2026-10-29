"""Integration: ledger-based analytics reports — cash/bank book, day book, expense analysis."""

import pytest

from tests.integration.conftest import coa_account

pytestmark = pytest.mark.asyncio

API = "/api/v1"


async def _je(client, headers, posting_date, debit_id, credit_id, amount):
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


async def _run(client, headers, report_id, **params):
    r = await client.get(f"{API}/analytics/reports/{report_id}", params=params, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


async def _another_expense_account(client, company, headers, not_name):
    r = await client.get(f"{API}/companies/{company['id']}/chart-of-accounts", headers=headers)
    return next(
        a for a in r.json()
        if a["root_type"] == "Expense" and not a["is_group"] and a["account_name"] != not_name
    )


async def test_cash_book_running_balance_and_opening(ctx):
    client, company, headers = ctx
    cash = await coa_account(client, company, headers, "Cash")
    travel = await coa_account(client, company, headers, "Travel Expenses")
    await _je(client, headers, "2026-05-01", cash["id"], travel["id"], 500)   # before the window
    await _je(client, headers, "2026-06-10", cash["id"], travel["id"], 1000)  # receipt
    await _je(client, headers, "2026-06-20", travel["id"], cash["id"], 300)   # payment

    body = await _run(client, headers, "cash-bank-book", from_date="2026-06-01", to_date="2026-06-30")
    rows = body["rows"]
    assert rows[0]["voucher_type"] == "Opening balance" and float(rows[0]["balance"]) == 500
    assert [float(r["balance"]) for r in rows] == [500, 1500, 1200]
    assert rows[1]["receipt"] is not None and rows[1]["payment"] is None
    assert rows[2]["payment"] is not None and rows[2]["receipt"] is None
    t = body["totals"]
    assert (float(t["opening_balance"]), float(t["total_receipts"]), float(t["total_payments"]),
            float(t["closing_balance"])) == (500, 1000, 300, 1200)

    bank = await _run(client, headers, "cash-bank-book", from_date="2026-06-01", to_date="2026-06-30",
                      book="bank")
    assert len(bank["rows"]) == 1 and float(bank["totals"]["closing_balance"]) == 0

    one = await _run(client, headers, "cash-bank-book", from_date="2026-06-01", to_date="2026-06-30",
                     account_id=cash["id"])
    assert float(one["totals"]["closing_balance"]) == 1200

    r = await client.get(f"{API}/analytics/reports/cash-bank-book",
                         params={"account_id": travel["id"]}, headers=headers)
    assert r.status_code == 422, r.text  # not a cash/bank account


async def test_day_book_lists_vouchers_with_filter_and_limit(ctx):
    client, company, headers = ctx
    cash = await coa_account(client, company, headers, "Cash")
    travel = await coa_account(client, company, headers, "Travel Expenses")
    await _je(client, headers, "2026-06-10", cash["id"], travel["id"], 1000)
    await _je(client, headers, "2026-06-20", travel["id"], cash["id"], 300)

    body = await _run(client, headers, "day-book", from_date="2026-06-01", to_date="2026-06-30")
    assert [float(r["amount"]) for r in body["rows"]] == [1000, 300]
    assert body["totals"]["vouchers"] == 2 and float(body["totals"]["amount_shown"]) == 1300
    assert all(r["entry"] == "Posting" for r in body["rows"])

    one = await _run(client, headers, "day-book", from_date="2026-06-01", to_date="2026-06-30", limit=1)
    assert len(one["rows"]) == 1 and one["totals"]["vouchers"] == 2
    assert any("first 1 of 2" in n for n in one["notes"])

    none = await _run(client, headers, "day-book", from_date="2026-06-01", to_date="2026-06-30",
                      voucher_type="Sales Invoice")
    assert none["rows"] == [] and none["totals"]["vouchers"] == 0


async def test_expense_analysis_compares_periods_and_sorts(ctx):
    client, company, headers = ctx
    cash = await coa_account(client, company, headers, "Cash")
    travel = await coa_account(client, company, headers, "Travel Expenses")
    other = await _another_expense_account(client, company, headers, "Travel Expenses")
    await _je(client, headers, "2026-06-10", travel["id"], cash["id"], 1000)
    await _je(client, headers, "2026-05-10", travel["id"], cash["id"], 400)   # in the compared period
    await _je(client, headers, "2026-06-15", other["id"], cash["id"], 700)

    body = await _run(client, headers, "expense-analysis", from_date="2026-06-01", to_date="2026-06-30")
    rows = {r["account_name"]: r for r in body["rows"]}
    assert [r["account_name"] for r in body["rows"]][0] == "Travel Expenses"  # largest first
    tr = rows["Travel Expenses"]
    assert (float(tr["amount"]), float(tr["compare_amount"]), float(tr["change"])) == (1000, 400, 600)
    assert float(tr["change_pct"]) == 150 and float(tr["share_pct"]) == 58.82
    ot = rows[other["account_name"]]
    assert float(ot["amount"]) == 700 and float(ot["change"]) == 700 and ot["change_pct"] is None
    t = body["totals"]
    assert (float(t["total_expense"]), float(t["compare_total"]), float(t["change"])) == (1700, 400, 1300)
    assert float(t["change_pct"]) == 325

    movers = await _run(client, headers, "expense-analysis", from_date="2026-06-01",
                        to_date="2026-06-30", sort="change")
    assert movers["rows"][0]["account_name"] == other["account_name"]  # +700 beats +600

    r = await client.get(f"{API}/analytics/reports/expense-analysis",
                         params={"compare": "nonsense"}, headers=headers)
    assert r.status_code == 422, r.text
