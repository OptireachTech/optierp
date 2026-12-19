"""Unit tests — the invoice status tracker's rules (no DB): payment state, the GST input-credit
time limit, output GST due dates, and how a tile's state rolls up from its rows."""

import uuid
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from app.schemas.document_links import GstPosition
from app.services.invoice_tracker import TrackerInput, _gst, _payment, _returns, _roll


def _inv(**kw):
    base = dict(id="i1", name="SINV-1", docstatus=1, is_return=False, outstanding_amount=Decimal("0"),
                due_date=date(2026, 8, 16), posting_date=date(2026, 8, 9), is_reverse_charge=False,
                gst_category="Regular", tax_withholding_amount=0, items=[], company_id="c")
    base.update(kw)
    return SimpleNamespace(**base)


def _gst_pos(total="1800", gstin="27AAAAA0000A1Z5"):
    return GstPosition(taxable_value=Decimal("10000"), cgst=Decimal("900"), sgst=Decimal("900"), igst=Decimal(0),
                       cess=Decimal(0), total_tax=Decimal(total), supply_type="Intra-state", party_gstin=gstin,
                       return_period="Aug 2026", reported_in="GSTR-1 · Table 4A B2B")


def _t(inv, *, sales=True, gst=None, today=date(2026, 9, 1), payments=(), returns=(), tax_payments=()):
    return TrackerInput(doctype="Sales Invoice" if sales else "Purchase Invoice", inv=inv, sales=sales,
                        payments=list(payments), allocated={}, deductions=[], delivery_docs=[], returns=list(returns),
                        original=None, tax_payments=list(tax_payments), gst=gst, today=today)


def test_roll_up():
    assert _roll(["na", "na"]) == "na"
    assert _roll(["done", "na"]) == "done"
    assert _roll(["done", "pending"]) == "partial"
    assert _roll(["pending", "pending"]) == "pending"
    assert _roll(["done", "overdue"]) == "overdue"


def test_payment_states():
    assert _payment(_t(_inv()), True).state == "done"
    unpaid = _payment(_t(_inv(outstanding_amount=Decimal("500")), today=date(2026, 8, 10)), True)
    assert unpaid.state == "pending" and unpaid.headline.startswith("Unpaid")
    late = _payment(_t(_inv(outstanding_amount=Decimal("500")), today=date(2026, 8, 26)), True)
    assert late.state == "overdue" and "overdue by 10 days" in late.headline
    pe = SimpleNamespace(id=uuid.uuid4(), name="PE-1", posting_date=date(2026, 8, 12), payment_type="Receive")
    part = _payment(_t(_inv(outstanding_amount=Decimal("500")), payments=[pe], today=date(2026, 8, 13)), True)
    assert part.state == "partial"
    assert _payment(_t(_inv(docstatus=0)), True).state == "na"


def test_output_gst_is_due_with_gstr3b_on_the_20th():
    pending = _gst(_t(_inv(), gst=_gst_pos(), today=date(2026, 9, 15)), {})
    assert pending.state == "pending" and "due 20-09-2026" in pending.headline
    late = _gst(_t(_inv(), gst=_gst_pos(), today=date(2026, 9, 21)), {})
    assert late.state == "overdue"
    paid = _gst(_t(_inv(), gst=_gst_pos(), tax_payments=[SimpleNamespace(
        id="tp", kind="GST", docstatus=1, payment_date=date(2026, 9, 18), challan_no="CPIN1", amount=Decimal("1800"),
        period_from=date(2026, 8, 1), period_to=date(2026, 8, 31))]), {})
    assert paid.state == "done" and any("CPIN1" in ln for ln in paid.lines)


def test_no_gst_is_not_applicable():
    assert _gst(_t(_inv(), gst=_gst_pos(total="0")), {}).state == "na"
    assert _gst(_t(_inv(), gst=None), {}).state == "na"


def test_input_credit_stays_claimable_until_30_november_after_the_year():
    bill = _inv(posting_date=date(2026, 8, 9), outstanding_amount=Decimal("0"))
    later = _gst(_t(bill, sales=False, gst=_gst_pos(), today=date(2027, 3, 1)), {})
    assert later.state == "pending" and any("30-11-2027" in ln for ln in later.lines)
    lapsed = _gst(_t(bill, sales=False, gst=_gst_pos(), today=date(2027, 12, 1)), {})
    assert lapsed.state == "overdue" and "time limit" in lapsed.headline
    unregistered = _gst(_t(bill, sales=False, gst=_gst_pos(gstin=None)), {})
    assert unregistered.state == "na"


def test_input_credit_on_a_bill_unpaid_180_days_must_be_reversed():
    bill = _inv(posting_date=date(2026, 1, 10), outstanding_amount=Decimal("100"))
    tile = _gst(_t(bill, sales=False, gst=_gst_pos(), today=date(2026, 8, 1)), {})
    assert tile.state == "overdue" and "180 days" in tile.headline


def test_credit_notes_tile():
    note = SimpleNamespace(id=uuid.uuid4(), name="CN-1", docstatus=1, posting_date=date(2026, 9, 1),
                           rounded_total=Decimal("-236"), grand_total=Decimal("-236"), remarks=None)
    tile = _returns(_t(_inv(), returns=[note]))
    assert tile.state == "done" and "1 credit note for ₹236.00" == tile.headline
    assert _returns(_t(_inv())).state == "na"
