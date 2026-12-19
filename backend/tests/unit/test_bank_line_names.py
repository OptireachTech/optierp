"""Unit tests: does a bank statement line name an invoice's party (Pay & match guard)."""

from types import SimpleNamespace

import pytest

from app.services.bank_reconciliation_tool import _line_names


def _line(description, reference=None):
    return SimpleNamespace(description=description, reference_number=reference)


@pytest.mark.parametrize(
    ("description", "reference", "party", "invoice", "named"),
    [
        ("NEFT CR WAYNE DISTRIBUTORS", None, "Wayne Distributors", "ACC-SINV-2026-00022", True),
        ("NEFT CR WAYNE DISTRIBUTORS", None, "Stark Industries", "ACC-SINV-2026-00023", False),
        # a generic word shared by two names proves nothing
        ("NEFT CR HOOLI APPLIANCES", None, "Mango Appliances", "ACC-SINV-2026-00001", False),
        ("NEFT CR HOOLI APPLIANCES", None, "Hooli Appliances", "ACC-SINV-2026-00001", True),
        # bank narrations get cut short
        ("RTGS DR VANDELAY INDUS", None, "Vandelay Industries", "ACC-PINV-2026-00016", True),
        # the invoice number in the narration or reference is enough
        ("NEFT CR 4471", "ACC-SINV-2026-00025", "Initech", "ACC-SINV-2026-00025", True),
        ("Supplier RTGS", None, "Initech", "ACC-PINV-2026-00001", False),
        # GST-style numbers, with the bank stripping the "/" and "-"
        ("NEFT CR SINV/26-27/00042", None, "Initech", "SINV/26-27/00042", True),
        ("NEFT CR SINV262700042 INITECH", None, "Stark Industries", "SINV/26-27/00042", True),
        ("NEFT CR SINV262700043", None, "Stark Industries", "SINV/26-27/00042", False),
        # a name of nothing but generic words still matches on those words
        ("NEFT CR GLOBAL TRADERS", None, "Global Traders", "X-1", True),
        (None, None, "Initech", "X-1", False),
    ],
)
def test_line_names_party(description, reference, party, invoice, named):
    assert _line_names(_line(description, reference), party, invoice) is named
