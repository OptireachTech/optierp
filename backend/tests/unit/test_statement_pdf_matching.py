"""Lines as the PDF reader now produces them, against the reconciliation matchers."""

from types import SimpleNamespace

from app.services.bank_reconciliation_tool import _line_names, _reference_on_line

LINE = SimpleNamespace(description="CHQ PAID-MICR CTS-MU-MOHAMMED FAROOQ ISR", reference_number="000000000086")


def test_cheque_number_on_the_payment_matches_the_zero_padded_bank_reference():
    assert _reference_on_line(LINE, "000086")       # the 6 digits printed on the cheque
    assert _reference_on_line(LINE, "000000000086")
    assert not _reference_on_line(LINE, "000087")   # another cheque


def test_short_numeric_cheque_numbers_match_the_zero_padded_reference():
    assert _reference_on_line(LINE, "86")
    assert _reference_on_line(LINE, "0086")
    assert not _reference_on_line(LINE, "8")      # another cheque
    assert not _reference_on_line(LINE, "860")
    assert not _reference_on_line(LINE, "0")


def test_a_short_number_is_not_found_inside_other_text():
    narration_only = SimpleNamespace(description="UPI 86 TO SHOP 1086", reference_number="UPI4086123456")
    assert not _reference_on_line(narration_only, "86")    # digits in the narration or inside a longer number
    assert _reference_on_line(narration_only, "1086")      # 4+ characters: the existing substring rule
    assert _reference_on_line(narration_only, "4086123456")


def test_party_is_recognised_from_the_narration():
    assert _line_names(LINE, "Mohammed Farooq", "PINV-0001")
    assert not _line_names(LINE, "Sabirali Khan", "PINV-0001")
