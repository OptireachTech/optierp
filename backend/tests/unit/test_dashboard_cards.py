"""Which Home cards each built-in role gets, checked against docs/MOBILE_PERMISSION_MATRIX.md
(the generated table of what each role may do), plus the period and ageing rules."""

import json
import re
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from app.services.dashboard import _COMPUTE, CARDS, _lift, ageing, cards_for, resolve_periods, visible_cards
from app.services.dashboard_common import inr, months_ahead, months_back, plural, qty
from app.services.dashboard_personas import PERSONAS, SECTIONS, card_order, order_personas, persona_of_role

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
ROLES_JSON = Path(__file__).resolve().parents[2] / "data" / "seeds" / "roles.json"
_SALES = ["sales", "sales_orders", "quotations", "receivables", "customers", "drafts", "low_stock"]
_PURCHASE = ["purchases", "purchase_orders", "payables", "material_requests", "suppliers", "drafts", "low_stock"]
_STOCK = ["stock_value", "low_stock", "goods_to_receive", "goods_to_dispatch", "material_requests", "drafts"]
_MFG = ["production", "job_cards", "quality_pending", "production_output", "low_stock", "drafts"]
_CS = ["obligations", "meetings", "evidence_pending", "sec_tasks", "sec_approvals", "dsc_expiring"]
_ACCOUNTS = ["cash_bank", "receivables", "payables", "collections", "expenses", "bank_unreconciled", "drafts", "tax_due",
             "profit", "sales", "purchases", "practice_due", "practice_clients"]
# (persona, Home cards in order) per built-in role with its default permissions. Before 2026-12-29 the
# CS roles had no card at all, stock one, manufacturing two, sales and purchase four.
EXPECTED = {
    "Sales Manager": ("sales", _SALES),
    "Sales User": ("sales", _SALES),
    "Purchase Manager": ("purchase", _PURCHASE),
    "Purchase User": ("purchase", _PURCHASE),
    "Stock Manager": ("stock", _STOCK),
    "Stock User": ("stock", _STOCK),
    "Manufacturing Manager": ("manufacturing", _MFG),
    "Manufacturing User": ("manufacturing", _MFG),
    "Accounts Manager": ("accounts", [*_ACCOUNTS, "sec_approvals"]),  # may decide secretarial approvals
    "Accounts User": ("accounts", _ACCOUNTS),
    "Company Secretary": ("compliance", [*_CS, "practice_due", "practice_clients"]),
    "CS Associate": ("compliance", _CS),
    "CS Trainee": ("compliance", _CS),
    "Compliance Reviewer": ("compliance", _CS),
    "Viewer": ("viewer", ["sales", "profit", "cash_bank", "receivables", "payables", "purchases", "stock_value",
                          "low_stock", "production", "tax_due", "sales_orders", "purchase_orders", "customers",
                          "suppliers", "collections", "expenses"]),
}


def _builtin_roles() -> dict[str, dict]:
    return {r["name"]: r for r in json.loads(ROLES_JSON.read_text(encoding="utf-8"))}


def _persona(role: str) -> str:
    r = _builtin_roles()[role]
    return order_personas({persona_of_role(role, r["kind"], r["module"])} - {None})[0]


def test_matrix_parses_every_business_role():
    assert set(_business_role_permissions()) == set(EXPECTED)


@pytest.mark.parametrize("role", sorted(EXPECTED))
def test_home_per_builtin_role_matches_the_matrix_and_the_persona(role):
    persona, cards = EXPECTED[role]
    assert _persona(role) == persona
    perms = _business_role_permissions()[role]
    assert [c.key for c in cards_for(perms, owner=False, shown=[persona])] == cards
    assert 6 <= len(cards) <= 16, "a Home is meant to be a handful of cards, never blank"


def test_every_builtin_role_a_person_can_hold_maps_to_a_persona():
    for name, r in _builtin_roles().items():
        if r["kind"] == "inactive":
            continue
        assert persona_of_role(name, r["kind"], r["module"]) is not None, name
    # A firm person inside a client: books and tax roles are accounts, CS roles compliance.
    assert persona_of_role("Delegated CS Ledger", "delegated", None) == "compliance"
    assert persona_of_role("Delegated GST Returns", "delegated", None) == "accounts"
    assert persona_of_role("Practice Preparer", "projected", None) == "accounts"
    assert persona_of_role("Practice Viewer", "projected", None) == "viewer"
    # An owner-made role maps by its module; one with no module says nothing.
    assert persona_of_role("Godown In-charge", "module", "stock") == "stock"
    assert persona_of_role("Something Extra", "extra", None) is None


def test_several_personas_put_the_senior_job_first():
    assert order_personas({"stock", "manufacturing"}) == ["manufacturing", "stock"]  # production supervisor preset
    assert order_personas({"accounts", "sales", "purchase", "stock"})[0] == "accounts"  # accountant preset
    assert order_personas(set()) == ["custom"]


def test_view_all_and_custom_add_every_other_card_after_the_persona_list():
    order = card_order(["stock"], ALL, view_all=True)
    assert order[:6] == _STOCK and set(order) == set(ALL)
    assert card_order(["custom"], ALL, view_all=False) == ALL
    # Two personas: the first's list, then the second's cards not already shown.
    two = card_order(["manufacturing", "stock"], ALL, view_all=False)
    assert two[:6] == _MFG and two[6:] == ["stock_value", "goods_to_receive", "goods_to_dispatch", "material_requests"]


def test_owner_sees_every_card_and_no_role_sees_a_card_it_cannot_read():
    assert [c.key for c in visible_cards({}, owner=True)] == ALL
    assert visible_cards({}) == []
    # Every card names a document type to gate on: read, except the drafts list, which is
    # about what the person may submit.
    for c in CARDS:
        assert c.needs and {a for _, a in c.needs} == ({"submit"} if c.key == "drafts" else {"read"}), c.key


def test_catalogue_personas_sections_and_reports_agree():
    assert set(_COMPUTE) | {"tax_due"} == set(ALL)
    in_a_persona = {k for p in PERSONAS.values() for k in p.cards}
    assert in_a_persona <= set(ALL)
    assert set(ALL) <= in_a_persona, "every card is on some job's Home"
    assert {c.section for c in CARDS} <= set(SECTIONS)
    import app.services.reports  # noqa: F401  (registers the reports)
    from app.services.reports import registry

    for c in CARDS:
        assert c.report is None or registry.get_report(c.report) is not None, c.key


def test_a_store_keeper_never_gets_order_cards_without_order_permission():
    perms = _business_role_permissions()["Stock User"]
    keys = [c.key for c in cards_for(perms, owner=False, shown=["stock"], view_all=True)]
    assert "purchase_orders" not in keys and "sales_orders" not in keys
    assert {"goods_to_receive", "goods_to_dispatch"} <= set(keys)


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


def test_monthly_windows_run_twelve_months():
    back = months_back(date(2026, 12, 29))
    assert back[0] == (2026, 1) and back[-1] == (2026, 12) and len(back) == 12
    assert months_back(date(2027, 2, 1))[0] == (2026, 3)
    ahead = months_ahead(date(2026, 12, 29))
    assert ahead[0] == (2026, 12) and ahead[-1] == (2027, 11)


def test_summary_numbers_use_indian_grouping():
    assert inr(Decimal("1234567.40")) == "₹12,34,567"
    assert inr(None) == "₹0"
    assert qty(Decimal("12.500000")) == "12.5" and qty(1200) == "1,200"
    assert plural(1, "journal entry") == "1 journal entry" and plural(3, "journal entry") == "3 journal entries"
    assert plural(2, "delivery note") == "2 delivery notes" and plural(2, "day") == "2 days"


def test_tone_and_summary_for_the_original_cards_and_the_cache_is_not_mutated():
    detail = {"overdue_count": 2, "overdue_amount": Decimal("5000"), "due_next_7_days": {"amount": Decimal("100"), "count": 1}}
    out, tone, summary, points = _lift("receivables", Decimal("9000"), detail)
    assert tone == "warning" and summary == "₹5,000 overdue on 2 invoices · ₹100 to collect this week"
    assert points is None and out == detail and out is not detail
    _, tone, summary, _ = _lift("tax_due", Decimal("1"), {"overdue": 1, "due_within_7_days": 0})
    assert tone == "critical" and summary == "1 overdue"
    _, tone, _, _ = _lift("profit", Decimal("-1"), {"total_income": 1, "total_expense": 2})
    assert tone == "critical"
    cached = {"x": 1, "_series": {"basis": "last_12_months"}, "_tone": "good", "_summary": "fine"}
    out, tone, summary, points = _lift("collections", Decimal("1"), cached)
    assert (tone, summary, points["basis"]) == ("good", "fine", "last_12_months") and out == {"x": 1}
    assert "_series" in cached, "the shared cached detail must keep its keys for the next caller"
