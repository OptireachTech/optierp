"""GSTR-2B files come in more than one shape; the reconciler must read each the same way."""

from decimal import Decimal

from app.services.gstr2b_recon import _parse_2b

CTIN = "27AABCD1234E1Z5"


def _doc(inv: dict) -> dict:
    return {"data": {"docdata": {"b2b": [{"ctin": CTIN, "inv": [{"inum": "A-1", "dt": "05-12-2026", **inv}]}]}}}


def test_portal_items_flat():
    """What the portal's GSTR-2B download actually has: ``items`` with the amounts on each."""
    (rec,) = _parse_2b(_doc({"items": [
        {"num": 1, "rt": 18, "txval": 1000, "igst": 0, "cgst": 90, "sgst": 90, "cess": 0},
        {"num": 2, "rt": 5, "txval": 200, "igst": 10, "cgst": 0, "sgst": 0, "cess": 0},
    ]}))
    assert (rec["taxable"], rec["tax"]) == (Decimal("1200"), Decimal("190"))


def test_gstr1_style_itms():
    (rec,) = _parse_2b(_doc({"itms": [{"num": 1, "itm_det": {"txval": 500, "iamt": 90}}]}))
    assert (rec["taxable"], rec["tax"]) == (Decimal("500"), Decimal("90"))


def test_invoice_totals_when_no_lines():
    (rec,) = _parse_2b(_doc({"txval": 800, "igst": 144, "cess": 0}))
    assert (rec["taxable"], rec["tax"]) == (Decimal("800"), Decimal("144"))
    assert rec["ctin"] == CTIN and rec["inum"] == "A-1"
