"""GSTR-3B Table 6.1: credit is set off in the order s.49(5) / rule 88A require."""

from decimal import Decimal as D

from app.services.gst_returns import set_off


def _rows(rows):
    return {r.head: r for r in rows}


def test_december_demo_month():
    """IGST credit first; CGST credit spills to IGST, SGST credit then tops it up;
    reverse-charge tax is cash only; SGST credit is never used for CGST."""
    rows, left = set_off({"igst": D(35136), "cgst": D(15507), "sgst": D(15507)},
                         {"cgst": D(4050), "sgst": D(4050)},
                         {"igst": D(15750), "cgst": D(33300), "sgst": D(33300)})
    r = _rows(rows)
    assert (r["IGST"].paid_igst_itc, r["IGST"].paid_cgst_itc, r["IGST"].paid_sgst_itc) == (15750, 17793, 1593)
    assert r["IGST"].paid_cash == 0
    assert (r["CGST"].paid_cgst_itc, r["CGST"].paid_cash) == (15507, 4050)
    assert (r["SGST"].paid_sgst_itc, r["SGST"].paid_cash) == (15507, 4050)
    assert left == {"igst": 0, "cgst": 0, "sgst": 16200, "cess": 0}


def test_igst_credit_used_fully_before_cgst_sgst_credit():
    """Spare IGST credit goes where CGST/SGST's own credit falls short, then anywhere."""
    rows, left = set_off({"igst": D(100), "cgst": D(500), "sgst": D(500)}, {},
                         {"igst": D(700), "cgst": D(400), "sgst": D(0)})
    r = _rows(rows)
    assert r["IGST"].paid_igst_itc == 100
    # 600 IGST credit left: 100 to cover CGST's shortfall, 500 to SGST (no SGST credit)
    assert (r["CGST"].paid_igst_itc, r["CGST"].paid_cgst_itc) == (100, 400)
    assert (r["SGST"].paid_igst_itc, r["SGST"].paid_cash) == (500, 0)
    assert left == {"igst": 0, "cgst": 0, "sgst": 0, "cess": 0}


def test_cgst_credit_never_pays_sgst():
    rows, left = set_off({"sgst": D(1000)}, {}, {"cgst": D(5000)})
    assert _rows(rows)["SGST"].paid_cash == 1000
    assert left["cgst"] == 5000


def test_negative_liability_is_nil_and_cess_is_separate():
    rows, left = set_off({"igst": D(-50), "cess": D(300)}, {}, {"igst": D(200), "cess": D(100)})
    r = _rows(rows)
    assert r["IGST"].paid_cash == 0 and r["Cess"].paid_cess_itc == 100 and r["Cess"].paid_cash == 200
    assert left["igst"] == 200
