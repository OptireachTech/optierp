"""Integration: AOC-4 figures in the heads of Schedule III, Division I (workbench plan 2.3).

From the ledger for a company whose books are kept here; uploaded for one whose books are not. A loan,
which may be long-term or short-term, is not guessed: it is listed until the CS places it, and the
balance sheet shows the difference meanwhile.
"""

import base64
import uuid

import pytest
import pytest_asyncio

from tests.integration.analytics_helpers import (
    bank_account,
    customer,
    je,
    purchase_invoice,
    sales_invoice,
    supplier,
    tenant_session,
)
from tests.integration.test_secretarial_compliance import API, _entity

pytestmark = pytest.mark.asyncio
FY = "2026-27"


@pytest_asyncio.fixture(autouse=True)
async def _schema(ctx):  # noqa: ARG001
    return None


async def _link(company_id: str, entity_id: str) -> None:
    from app.models.secretarial import SecretarialEntity

    async with tenant_session(company_id) as db:
        entity = await db.get(SecretarialEntity, uuid.UUID(entity_id))
        entity.linked_company_id = uuid.UUID(company_id)
        await db.commit()


async def _statement(client, headers, entity_id, fy=FY):
    resp = await client.get(f"{API}/secretarial/aoc4", params={"entity_id": entity_id, "fy": fy}, headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


def _head(statement, code):
    return next(line for line in statement["balance_sheet"] + statement["profit_and_loss"] if line["code"] == code)


async def test_the_ledger_is_laid_out_in_schedule_iii_heads_and_a_loan_waits_to_be_placed(ctx):
    client, company, headers = ctx
    entity_id = await _entity(client, headers)
    await _link(company["id"], entity_id)
    bank = await bank_account(client, company, headers)
    buyer = await customer(client, headers, "Asha Traders")
    maker = await supplier(client, headers, "Tiny Works", msme_category="Micro")
    await sales_invoice(client, headers, buyer["id"], "2026-06-10", 10000)
    await purchase_invoice(client, headers, maker["id"], "2026-06-05", 4000)

    s = await _statement(client, headers, entity_id)
    assert s["source"] == "ledger" and s["layout"].startswith("Schedule III, Division I")
    assert _head(s, "revenue")["current"] == 10000
    assert _head(s, "trade_receivables")["current"] == 10000
    assert _head(s, "trade_payables")["current"] == 4000
    assert s["trade_payables_split"]["micro_and_small"] == 4000 and s["trade_payables_split"]["others"] == 0
    assert s["totals"]["profit_for_the_year"] == 6000
    assert _head(s, "reserves_surplus")["current"] == 6000, "the year's profit, not yet closed, is the surplus"
    assert s["totals"]["difference"] == 0 and s["unplaced"] == []
    assert _head(s, "revenue")["previous"] is None and "not known" in s["previous_note"]

    chart = (await client.get(f"{API}/companies/{company['id']}/chart-of-accounts", headers=headers)).json()
    loans = next(a for a in chart if a["account_name"] == "Loans (Liabilities)")
    made = await client.post(f"{API}/accounts", json={"account_name": "Term loan from State Bank",
                                                      "parent_account_id": loans["id"]}, headers=headers)
    assert made.status_code == 201, made.text
    loan_id = made.json()["id"]
    await je(client, headers, "2026-07-01", bank, loan_id, 50000)

    s = await _statement(client, headers, entity_id)
    [waiting] = s["unplaced"]
    assert waiting["account_id"] == loan_id and "long-term or short-term" in waiting["reason"]
    assert s["totals"]["difference"] == -50000, "the bank is counted, the loan is not yet"

    placed = await client.put(f"{API}/secretarial/aoc4/heads",
                              json={"entity_id": entity_id, "fy": FY, "account_heads": {loan_id: "long_term_borrowings"}},
                              headers=headers)
    assert placed.status_code == 200, placed.text
    s = placed.json()
    assert s["unplaced"] == [] and s["totals"]["difference"] == 0
    assert _head(s, "long_term_borrowings")["accounts"] == [
        {"account_id": loan_id, "account": "Term loan from State Bank", "amount": 50000, "how": "chosen by you"}]
    # The choice is carried to the next year.
    later = await _statement(client, headers, entity_id, fy="2027-28")
    assert _head(later, "long_term_borrowings")["current"] == 50000

    bad = await client.put(f"{API}/secretarial/aoc4/heads",
                           json={"entity_id": entity_id, "fy": FY, "account_heads": {loan_id: "goodwill"}}, headers=headers)
    assert bad.status_code == 422 and "Not a Schedule III head" in bad.text

    refused = await client.post(f"{API}/secretarial/aoc4/upload", json={
        "entity_id": entity_id, "fy": FY, "file_name": "x.csv",
        "content_base64": base64.b64encode(b"code,current_year\nrevenue,1\n").decode()}, headers=headers)
    assert refused.status_code == 422 and "come from the ledger" in refused.text


async def test_a_company_whose_books_are_elsewhere_uploads_its_figures(ctx):
    client, company, headers = ctx
    entity_id = await _entity(client, headers)
    s = await _statement(client, headers, entity_id)
    assert s["source"] == "none"

    template = await client.get(f"{API}/secretarial/aoc4/template", headers=headers)
    assert template.status_code == 200 and template.text.startswith("code,head,current_year,previous_year")
    rows = {
        "share_capital": ("100000", "100000"), "reserves_surplus": ("40000", "25000"),
        "trade_payables": ("60000", "50000"), "ppe": ("120000", "110000"), "cash": ("80000", "65000"),
        "revenue": ("500000", "420000"), "other_expenses": ("480000", "405000"), "current_tax": ("5000", "0"),
    }
    lines = ["code,head,current_year,previous_year"] + [f"{k},,{c},{p}" for k, (c, p) in rows.items()]
    up = await client.post(f"{API}/secretarial/aoc4/upload", json={
        "entity_id": entity_id, "fy": FY, "file_name": "kestrel-fy27.csv",
        "content_base64": base64.b64encode("\n".join(lines).encode()).decode()}, headers=headers)
    assert up.status_code == 200, up.text
    s = up.json()
    assert s["source"] == "upload" and s["file_name"] == "kestrel-fy27.csv"
    assert _head(s, "reserves_surplus")["current"] == 40000 and _head(s, "reserves_surplus")["previous"] == 25000
    assert _head(s, "share_warrants")["current"] == 0, "a head left blank is nil"
    assert s["totals"]["difference"] == 0 and s["previous_totals"]["difference"] == 0
    assert s["totals"]["profit_for_the_year"] == 15000

    wrong = await client.post(f"{API}/secretarial/aoc4/upload", json={
        "entity_id": entity_id, "fy": FY, "file_name": "x.csv",
        "content_base64": base64.b64encode(b"code,head,current_year\nbrand_value,,9\n").decode()}, headers=headers)
    assert wrong.status_code == 422 and "brand_value" in wrong.text
