"""Which Home cards each built-in role gets, checked against docs/MOBILE_PERMISSION_MATRIX.md
(the generated table of what each role may do), plus the period and ageing rules."""

import re
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from app.services.dashboard import CARDS, ageing, resolve_periods, visible_cards

MATRIX = Path(__file__).resolve().parents[3] / "docs" / "MOBILE_PERMISSION_MATRIX.md"
ACTIONS = {"R": "read", "C": "create", "W": "write", "D": "delete", "S": "submit", "X": "cancel", "A": "amend",
           "P": "print", "E": "email", "Q": "report", "L": "download", "O": "export"}


def _business_role_permissions() -> dict[str, dict[str, set[str]]]:
    """Section 2 of the matrix: {role: {doctype: {action, …}}} for the business roles."""
    text = MATRIX.read_text(encoding="utf-8")
    section = text.split("## 2. Business roles", 1)[1].split("## 3.", 1)[0]
    keys = dict(re.findall(r"\*\*(\w+)\*\* ([A-Za-z ]+?)(?:,|\.)", section.split("Column keys:", 1)[1].split("\n", 1)[0]))
    out: dict[str, dict[str, set[str]]] = {name.strip(): {} for name in keys.values()}
    order: list[str] = []
    for line in section.splitlines():
        if line.startswith("| Document type"):
            order = [keys[c.strip()].strip() for c in line.strip("|").split("|")[1:]]
        elif line.startswith("| ") and order and not line.startswith("|---"):
            cells = [c.strip() for c in line.strip("|").split("|")]
            doctype = re.sub(r" \(doc\)$", "", cells[0])
            for role, cell in zip(order, cells[1:]):
                letters = {ACTIONS[ch] for ch in cell.split("+")[0] if ch in ACTIONS}
                if letters:
                    out[role].setdefault(doctype, set()).update(letters)
    return out


ALL = [c.key for c in CARDS]
FINANCE = ["sales", "purchases", "profit", "cash_bank", "receivables", "payables", "low_stock", "tax_due", "practice_due"]
EXPECTED = {
    "Sales Manager": ["sales", "receivables", "low_stock", "tax_due"],
    "Sales User": ["sales", "receivables", "low_stock", "tax_due"],
    "Purchase Manager": ["purchases", "payables", "low_stock", "tax_due"],
    "Purchase User": ["purchases", "payables", "low_stock", "tax_due"],
    "Stock Manager": ["low_stock"],
    "Stock User": ["low_stock"],
    "Manufacturing Manager": ["low_stock", "production"],
    "Manufacturing User": ["low_stock", "production"],
    "Accounts Manager": FINANCE,
    "Accounts User": FINANCE,
    "Company Secretary": ["practice_due"],
    "CS Associate": [],
    "CS Trainee": [],
    "Compliance Reviewer": [],
    "Viewer": ["sales", "purchases", "profit", "cash_bank", "receivables", "payables", "low_stock", "production", "tax_due"],
}


def test_matrix_parses_every_business_role():
    assert set(_business_role_permissions()) == set(EXPECTED)


@pytest.mark.parametrize("role", sorted(EXPECTED))
def test_cards_per_builtin_role_match_the_matrix(role):
    perms = _business_role_permissions()[role]
    assert [c.key for c in visible_cards(perms)] == EXPECTED[role]


def test_owner_sees_every_card_and_no_role_sees_a_card_it_cannot_read():
    assert [c.key for c in visible_cards({}, owner=True)] == ALL
    assert visible_cards({}) == []
    # Every card names at least one document type to gate on, and only ever on read.
    assert all(c.needs and {a for _, a in c.needs} == {"read"} for c in CARDS)


def test_a_card_needing_two_doctypes_needs_both():
    assert [c.key for c in visible_cards({"GL Entry": {"read"}})] == []
    assert "profit" in [c.key for c in visible_cards({"GL Entry": {"read"}, "Account": {"read"}})]


def test_either_tax_return_unlocks_the_tax_card():
    assert [c.key for c in visible_cards({"TDS Return": {"read"}})] == ["tax_due"]


def test_periods_are_to_date_and_comparable():
    today = date(2026, 12, 23)
    cur, prev = resolve_periods("today", today)
    assert (cur.from_date, cur.to_date, prev.from_date, prev.to_date) == (today, today, date(2026, 12, 22), date(2026, 12, 22))
    cur, prev = resolve_periods("month", today)
    assert (cur.from_date, cur.to_date) == (date(2026, 12, 1), today)
    assert (prev.from_date, prev.to_date) == (date(2026, 11, 1), date(2026, 11, 23))
    cur, prev = resolve_periods("fy", today)  # Indian FY: April to March
    assert (cur.from_date, cur.to_date) == (date(2026, 4, 1), today)
    assert (prev.from_date, prev.to_date) == (date(2025, 4, 1), date(2025, 12, 23))
    assert resolve_periods("fy", date(2027, 2, 10))[0].from_date == date(2026, 4, 1)


def test_month_comparison_clamps_to_a_shorter_previous_month():
    _, prev = resolve_periods("month", date(2026, 3, 31))
    assert (prev.from_date, prev.to_date) == (date(2026, 2, 1), date(2026, 2, 28))


def test_ageing_is_by_due_date_not_posting_date():
    today = date(2026, 12, 23)
    rows = [
        (date(2026, 12, 23), date(2026, 11, 1), Decimal("100")),  # due today: not overdue yet
        (date(2026, 12, 22), date(2026, 12, 1), Decimal("10")),   # 1 day late
        (date(2026, 11, 1), date(2026, 10, 1), Decimal("20")),    # 52 days late
        (date(2026, 8, 1), date(2026, 7, 1), Decimal("30")),      # 144 days late
        (None, date(2026, 12, 20), Decimal("5")),                 # no due date: posting date stands in
    ]
    out = ageing(rows, today)
    assert out["ageing"] == {
        "current": Decimal("100.00"), "overdue_1_30": Decimal("15.00"), "overdue_31_60": Decimal("20.00"),
        "overdue_61_90": Decimal("0.00"), "overdue_90_plus": Decimal("30.00"),
    }
    assert (out["overdue_amount"], out["overdue_count"], out["open_count"]) == (Decimal("65.00"), 4, 5)
