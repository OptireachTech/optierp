"""The difference explainer: why a bank line differs from the invoices it settles
(docs/BANK_RECONCILIATION_SETTLEMENT_PLAN.md §4.2). No database."""

import uuid
from datetime import date
from decimal import Decimal

from app.schemas.accounts.payments import InvoiceSplit
from app.services.settlement import _pick, allocations_for, explain, tax_due_date

D = Decimal


def split(name: str, outstanding: str, taxable: str, *, tds: str = "0", gst_tds: str = "0", discount: str = "0",
          interest: str = "0", days_late: int = 0, rate: str | None = None) -> InvoiceSplit:
    out, t, g = D(outstanding), D(taxable), D(gst_tds)
    return InvoiceSplit(
        invoice_type="Sales Invoice", invoice_id=uuid.uuid4(), name=name, party_id=uuid.uuid4(), party_name="Acme",
        posting_date=date(2026, 11, 1), due_date=date(2026, 11, 30), grand_total=out, outstanding_amount=out,
        taxable_open=t, gst_open=out - t, expected_tds=D(tds), expected_gst_tds=g,
        expected_net=out - D(tds) - g, tds_rate=D(rate) if rate else None, tds_section="194J" if rate else None,
        discount_amount=D(discount), discount_until=date(2026, 11, 11) if discount != "0" else None,
        interest_due=D(interest), days_late=days_late,
    )


def _explain(splits, line, payment_type="Receive", fifo=False, gst=True):
    for s in splits:
        s.selected = True
    return explain(splits, D(line), payment_type, fifo=fifo, has_gst={s.invoice_id: gst for s in splits})


def test_tds_on_the_taxable_value_explains_the_line():
    s = split("INV-1", "11800", "10000", tds="1000", rate="10")
    adj, rest, notes = _explain([s], "10800")
    assert [(a.kind, a.amount, a.section_code) for a in adj] == [("TDS", D("1000.00"), "194J")]
    assert rest == 0 and not notes
    allocations_for([s], D("10800"), adj, fifo=False)
    assert s.allocate == D("11800.00")  # the invoice closes: bank 10,800 + TDS 1,000


def test_tds_and_gst_tds_together():
    s = split("INV-2", "354000", "300000", tds="6000", gst_tds="6000", rate="2")
    adj, rest, _ = _explain([s], "342000")
    assert sorted((a.kind, a.amount) for a in adj) == [("GST TDS", D("6000.00")), ("TDS", D("6000.00"))]
    assert rest == 0


def test_rupee_rounding_of_tds_becomes_round_off():
    s = split("INV-3", "11800.40", "10000.34", tds="1000", rate="10")
    adj, rest, _ = _explain([s], "10800")
    assert ("Round Off", D("0.40")) in [(a.kind, a.amount) for a in adj]
    assert rest == 0


def test_early_payment_discount_within_the_days():
    s = split("INV-4", "11800", "10000", discount="236")
    adj, rest, _ = _explain([s], "11564")
    assert [(a.kind, a.amount, a.gst_mode) for a in adj] == [("Discount", D("236.00"), "Credit Note")]
    assert rest == 0


def test_tds_guessed_when_the_customer_has_no_section():
    s = split("INV-5", "11800", "10000")
    adj, rest, notes = _explain([s], "10800")
    assert len(adj) == 1 and adj[0].kind == "TDS" and adj[0].guessed and adj[0].rate == D("10")
    assert rest == 0 and "set the TDS section" in notes[0]


def test_late_interest_on_top_is_explained_as_interest():
    s = split("INV-6", "11800", "10000", interest="174.58", days_late=30)
    adj, rest, _ = _explain([s], "11974.58")
    assert [(a.kind, a.amount, a.gst_mode) for a in adj] == [("Interest", D("-174.58"), "Invoice")]
    assert rest == 0
    allocations_for([s], D("11974.58"), adj, fifo=False)
    assert s.allocate == D("11800.00")


def test_unexplained_shortfall_is_left_to_the_user():
    s = split("INV-7", "11800", "10000", tds="1000", rate="10")
    adj, rest, notes = _explain([s], "10500")
    assert [a.kind for a in adj] == ["TDS"]
    assert rest == D("300.00") and "not explained" in notes[0]


def test_supplier_side_has_no_withholding_expected():
    s = split("BILL-1", "58000", "50000")
    adj, rest, _ = _explain([s], "58000", payment_type="Pay")
    assert adj == [] and rest == 0


def test_pick_finds_the_invoices_whose_net_adds_up():
    a = split("INV-A", "11800", "10000", tds="1000", rate="10")
    b = split("INV-B", "5900", "5000", tds="500", rate="10")
    c = split("INV-C", "2360", "2000", tds="200", rate="10")
    picked = _pick([a, b, c], D("12960"))  # 10,800 + 2,160
    assert picked is not None and {p.name for p in picked} == {"INV-A", "INV-C"}


def test_tax_due_dates():
    assert tax_due_date("TDS", date(2026, 11, 30)) == date(2026, 12, 7)
    assert tax_due_date("TDS", date(2027, 3, 31)) == date(2027, 4, 30)
    assert tax_due_date("GST", date(2026, 11, 30)) == date(2026, 12, 20)
