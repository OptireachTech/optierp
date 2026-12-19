"""fit_line / _gap_explained: when a bank amount agrees with one invoice once TDS, GST-TDS, an
early-payment discount, late interest or TDS at a common rate is allowed for."""

import uuid
from datetime import date
from decimal import Decimal as D

from app.schemas.accounts.payments import InvoiceSplit
from app.services.settlement import _gap_explained, fit_line


def _split(outstanding="23600", taxable="20000", gst="3600", **kw) -> InvoiceSplit:
    base = dict(
        invoice_type="Sales Invoice", invoice_id=uuid.uuid4(), name="SINV-1", party_id=uuid.uuid4(),
        party_name="Sapphire", posting_date=date(2026, 12, 3), due_date=None, grand_total=D(outstanding),
        outstanding_amount=D(outstanding), taxable_open=D(taxable), gst_open=D(gst), expected_net=D(outstanding),
    )
    base.update(kw)
    return InvoiceSplit(**base)


def test_early_payment_discount_explains_the_short_line():
    fit = fit_line(_split(discount_amount=D("472")), D("23128"), "Receive")
    assert fit.matches and fit.net == D("23128")
    assert fit.label == "discount 472.00" and fit.kinds == ["discount"]


def test_tds_and_gst_tds_from_the_customer_master():
    s = _split("472000", "400000", "72000", expected_tds=D("8000"), expected_gst_tds=D("8000"), expected_net=D("456000"))
    fit = fit_line(s, D("456000"), "Receive")
    assert fit.matches and fit.label == "TDS 8,000.00, GST-TDS 8,000.00" and fit.kinds == ["TDS", "GST-TDS"]


def test_tds_plus_discount_together():
    s = _split("11800", "10000", "1800", expected_tds=D("1000"), expected_net=D("10800"), discount_amount=D("236"))
    fit = fit_line(s, D("10564"), "Receive")
    assert fit.matches and fit.kinds == ["TDS", "discount"]


def test_late_interest_explains_a_line_that_is_more():
    fit = fit_line(_split("11800", "10000", "1800", interest_due=D("174.58")), D("11974.58"), "Receive")
    assert fit.matches and fit.label == "interest 174.58" and fit.kinds == ["interest"]


def test_tds_at_a_common_rate_is_guessed_when_no_section_is_set():
    fit = fit_line(_split("11800", "10000", "1800"), D("10800"), "Receive")
    assert fit.matches and fit.label == "TDS 10%? 1,000.00" and fit.kinds == ["TDS"]


def test_no_tds_guess_on_a_payment():
    assert not fit_line(_split("11800", "10000", "1800"), D("10800"), "Pay").matches


def test_a_real_part_payment_is_not_explained():
    fit = fit_line(_split(discount_amount=D("472")), D("15000"), "Receive")
    assert not fit.matches and fit.label is None


def test_gap_explained_for_several_invoices():
    a, b = _split(discount_amount=D("472")), _split(discount_amount=D("472"))
    assert _gap_explained([a, b], D("46256"), "Receive")
    assert not _gap_explained([a, b], D("40000"), "Receive")
