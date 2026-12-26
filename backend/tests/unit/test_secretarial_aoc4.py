"""Unit: AOC-4 figures in the heads of Schedule III, Division I (workbench plan 2.3).

Schedule III to the Companies Act, 2013, Division I, Part I (balance sheet) and Part II (statement of
profit and loss), headings as amended by G.S.R. 207(E) of 24 March 2021 ("Property, Plant and
Equipment"). Not re-read against the Gazette text on 25 December 2026; the layout is the module's.
"""

import uuid
from types import SimpleNamespace

import pytest

from app.core.exceptions import ValidationError
from app.services.secretarial import aoc4


def _chart(*rows):
    """rows: (name, parent name or None, root_type, account_type, is_group)."""
    accounts, by_name = {}, {}
    for name, parent, root, kind, group in rows:
        a = SimpleNamespace(id=uuid.uuid4(), account_name=name, parent_account_id=by_name[parent].id if parent else None,
                            root_type=root, account_type=kind, is_group=group)
        accounts[a.id] = a
        by_name[name] = a
    return accounts, by_name


ACCOUNTS, BY = _chart(
    ("Source of Funds (Liabilities)", None, "Liability", None, True),
    ("Capital Account", "Source of Funds (Liabilities)", "Liability", None, True),
    ("Shareholders Funds", "Capital Account", "Liability", None, True),
    ("Equity Share Capital", "Shareholders Funds", "Liability", None, False),
    ("Reserves and Surplus", "Capital Account", "Liability", None, True),
    ("General Reserve", "Reserves and Surplus", "Liability", None, False),
    ("Current Liabilities", "Source of Funds (Liabilities)", "Liability", None, True),
    ("Loans (Liabilities)", "Current Liabilities", "Liability", None, True),
    ("Term loan", "Loans (Liabilities)", "Liability", None, False),
    ("Bank Overdraft Account", "Loans (Liabilities)", "Liability", None, False),
    ("Creditors", "Current Liabilities", "Liability", "Payable", False),
    ("Provision for bonus", "Current Liabilities", "Liability", None, False),
    ("Application of Funds (Assets)", None, "Asset", None, True),
    ("Fixed Assets", "Application of Funds (Assets)", "Asset", None, True),
    ("Computer Software", "Fixed Assets", "Asset", "Fixed Asset", False),
    ("Plants and Machineries", "Fixed Assets", "Asset", "Fixed Asset", False),
    ("Investments", "Application of Funds (Assets)", "Asset", None, True),
    ("Shares in Kestrel Ltd", "Investments", "Asset", None, False),
    ("Expenses", None, "Expense", None, True),
    ("Salary", "Expenses", "Expense", None, False),
    ("Interest on term loan", "Expenses", "Expense", None, False),
    ("Cost of Goods Sold", "Expenses", "Expense", "Cost of Goods Sold", False),
    ("Income", None, "Income", None, True),
    ("Indirect Income", "Income", "Income", "Income Account", True),
    ("Interest received", "Indirect Income", "Income", "Income Account", False),
)


@pytest.mark.parametrize(("account", "head"), [
    ("Equity Share Capital", "share_capital"),
    ("General Reserve", "reserves_surplus"),
    ("Bank Overdraft Account", "short_term_borrowings"),
    ("Creditors", "trade_payables"),
    ("Provision for bonus", "short_term_provisions"),
    ("Computer Software", "intangible_assets"),
    ("Plants and Machineries", "ppe"),
    ("Salary", "employee_benefits"),
    ("Interest on term loan", "finance_costs"),
    ("Cost of Goods Sold", "materials_and_stock"),
    ("Interest received", "other_income"),
])
def test_an_account_goes_under_its_head_with_the_reason(account, head):
    got, why = aoc4.auto_head(BY[account], ACCOUNTS)
    assert got == head and why


@pytest.mark.parametrize(("account", "question"), [
    ("Term loan", "long-term or short-term"),
    ("Shares in Kestrel Ltd", "current or non-current"),
])
def test_what_cannot_be_told_is_left_for_the_cs(account, question):
    got, why = aoc4.auto_head(BY[account], ACCOUNTS)
    assert got is None and question in why


def test_the_heads_follow_division_i():
    codes = [h.code for h in aoc4.HEADS]
    assert codes.index("share_capital") < codes.index("long_term_borrowings") < codes.index("short_term_borrowings")
    assert codes.index("ppe") < codes.index("current_investments") < codes.index("cash")
    assert aoc4.BY_CODE["ppe"].label == "Property, plant and equipment", "G.S.R. 207(E), 2021"
    assert {h.part for h in aoc4.HEADS} == {"equity_liabilities", "assets", "income", "expenses", "tax"}


def test_the_upload_reads_the_template_and_names_what_it_does_not_know():
    text = "code,head,current_year,previous_year\nshare_capital,,1,00,000,90000\n"
    with pytest.raises(ValidationError):
        aoc4.parse_upload(text.encode(), "f.csv")  # an unquoted comma splits the amount: not an amount
    ok = '"code","head","current_year","previous_year"\n,"Trade payables","(1,500)",\nrevenue,,"2,00,000","1,50,000"\n'
    cur, prev = aoc4.parse_upload(ok.encode(), "f.csv")
    assert cur == {"trade_payables": "-1500", "revenue": "200000"} and prev == {"revenue": "150000"}
    with pytest.raises(ValidationError, match="brand"):
        aoc4.parse_upload(b"code,head,current_year\nbrand,,9\n", "f.csv")


def test_the_data_sheet_lists_accounts_not_placed_as_missing():
    statement = {
        "source": "ledger", "file_name": None,
        "balance_sheet": [{"label": "Share capital", "current": 100.0, "previous": None}],
        "profit_and_loss": [{"label": "Revenue from operations", "current": 50.0, "previous": 40.0}],
        "totals": {"difference": -10.0, "profit_for_the_year": 5.0},
        "unplaced": [{"account": "Term loan", "amount": 10.0, "reason": "a loan"}],
    }
    bs, pl = aoc4.sheet_sections(statement)
    labels = {f["label"]: f for f in bs["fields"]}
    assert labels["Accounts not placed under a head"]["missing"] is True
    assert "Does not balance" in labels["Balances (equity and liabilities less assets)"]["note"]
    assert pl["fields"][0]["note"] == "Preceding year: 40.00"
    [none] = aoc4.sheet_sections({"source": "none"})
    assert none["fields"][0]["missing"] is True
