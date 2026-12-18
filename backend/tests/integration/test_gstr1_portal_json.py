"""Integration: the GSTR-1 portal JSON is uploadable for the documents a real business issues.

Covers the cases the 2026-12-17 audit (docs/GST_FILING_AUDIT_2026-12-17.md) found broken:
a mixed-rate invoice (one item per rate, never a blended rate), paise rounding, credit notes to
walk-in customers (netted into B2C-Small) and to B2C-Large buyers (CDNUR), the fields CDNR
notes need, nil-rated sales (Table 8), the B2B/B2C HSN tabs with real unit codes, services,
and the document summary's type codes and cancelled count. Every export is also checked
against the portal's structural rules (``_assert_portal_shape``).
"""

from decimal import Decimal

import pytest

from tests.integration.conftest import coa_account

pytestmark = pytest.mark.asyncio

API = "/api/v1"
PERIOD = {"from_date": "2026-07-01", "to_date": "2026-07-31"}
VALID_RATES = {0, 0.1, 0.25, 1, 1.5, 3, 5, 6, 7.5, 12, 18, 28, 40}
VALID_UQC = {
    "BAG", "BAL", "BDL", "BKL", "BOU", "BOX", "BTL", "BUN", "CAN", "CBM", "CCM", "CMS", "CTN", "DOZ",
    "DRM", "GGK", "GMS", "GRS", "GYD", "KGS", "KLR", "KME", "LTR", "MLT", "MTR", "MTS", "NOS", "OTH",
    "PAC", "PCS", "PRS", "QTL", "ROL", "SET", "SQF", "SQM", "SQY", "TBS", "TGM", "THD", "TON", "TUB",
    "UGS", "UNT", "YDS", "NA",
}


# ---------------------------------------------------------------- structural portal checks


def _need(obj: dict, keys: set, where: str) -> None:
    missing = keys - set(obj)
    assert not missing, f"{where}: missing {sorted(missing)} in {obj}"


def _check_det(det: dict, where: str) -> None:
    _need(det, {"txval", "rt"}, where)
    assert det["rt"] in VALID_RATES, f"{where}: rate {det['rt']} is not a GST rate"
    for k, v in det.items():
        assert isinstance(v, (int, float)), f"{where}: {k} must be a number"


def _assert_portal_shape(j: dict) -> None:
    """The GSTR-1 offline-tool rules each section must meet (field names per the
    reverse-engineered schema; rates and UQCs per the portal masters)."""
    _need(j, {"gstin", "fp", "version", "hash"}, "root")
    assert len(j["fp"]) == 6
    for blk in j.get("b2b", []):
        _need(blk, {"ctin", "inv"}, "b2b")
        for inv in blk["inv"]:
            _need(inv, {"inum", "idt", "val", "pos", "rchrg", "inv_typ", "itms"}, "b2b.inv")
            rates = [it["itm_det"]["rt"] for it in inv["itms"]]
            assert len(rates) == len(set(rates)), f"b2b {inv['inum']}: one item per rate"
            for it in inv["itms"]:
                _check_det(it["itm_det"], f"b2b {inv['inum']}")
    for blk in j.get("b2cl", []):
        for inv in blk["inv"]:
            for it in inv["itms"]:
                _check_det(it["itm_det"], f"b2cl {inv['inum']}")
                assert "camt" not in it["itm_det"], "B2CL is inter-state: IGST only"
    for row in j.get("b2cs", []):
        _need(row, {"sply_ty", "pos", "typ", "txval", "rt"}, "b2cs")
        assert row["sply_ty"] in ("INTER", "INTRA")
        assert row["rt"] in VALID_RATES
    for blk in j.get("cdnr", []):
        _need(blk, {"ctin", "nt"}, "cdnr")
        for nt in blk["nt"]:
            _need(nt, {"ntty", "nt_num", "nt_dt", "val", "pos", "rchrg", "inv_typ", "itms"}, "cdnr.nt")
            assert nt["ntty"] in ("C", "D")
            for it in nt["itms"]:
                _check_det(it["itm_det"], f"cdnr {nt['nt_num']}")
    for nt in j.get("cdnur", []):
        _need(nt, {"typ", "ntty", "nt_num", "nt_dt", "val", "itms"}, "cdnur")
        assert nt["typ"] in ("B2CL", "EXPWP", "EXPWOP")
        if nt["typ"] == "B2CL":
            assert nt["pos"] != j["gstin"][:2], "a B2CL note is inter-state by definition"
    if "nil" in j:
        for row in j["nil"]["inv"]:
            assert row["sply_ty"] in ("INTRB2B", "INTRAB2B", "INTRB2C", "INTRAB2C")
            _need(row, {"nil_amt", "expt_amt", "ngsup_amt"}, "nil")
    if "hsn" in j:
        assert set(j["hsn"]) <= {"hsn_b2b", "hsn_b2c"}, "Table 12 is split into B2B / B2C tabs"
        for tab in j["hsn"].values():
            for row in tab:
                _need(row, {"num", "hsn_sc", "desc", "uqc", "qty", "rt", "txval"}, "hsn")
                assert row["uqc"] in VALID_UQC, f"hsn: bad UQC {row['uqc']}"
                assert row["rt"] in VALID_RATES
                if row["hsn_sc"].startswith("99"):
                    assert row["uqc"] == "NA" and row["qty"] == 0, "services carry no quantity"
    for det in j.get("doc_issue", {}).get("doc_det", []):
        assert 1 <= det["doc_num"] <= 12
        for d in det["docs"]:
            _need(d, {"num", "from", "to", "totnum", "cancel", "net_issue"}, "doc_issue")
            assert d["net_issue"] == d["totnum"] - d["cancel"]


# ---------------------------------------------------------------- fixtures


async def _seed_hsn() -> None:
    from app.core.database import async_session_factory
    from app.models.core import HsnCode

    async with async_session_factory() as db:
        db.add(HsnCode(hsn_code="84182100", description="Refrigerator", gst_rate=18, gst_treatment="Taxable"))
        db.add(HsnCode(hsn_code="09041100", description="Pepper", gst_rate=5, gst_treatment="Taxable"))
        db.add(HsnCode(hsn_code="10063020", description="Rice", gst_rate=0, gst_treatment="Nil-Rated"))
        db.add(HsnCode(hsn_code="998314", description="IT design", gst_rate=18, gst_treatment="Taxable"))
        await db.commit()


async def _company(client, headers):
    r = await client.post(
        f"{API}/companies",
        json={"company_name": "Portal JSON Co", "abbr": "PJC", "default_currency": "INR",
              "country_code": "IN", "tax_id": "27AAEPM1234C1Z5"},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    company = r.json()
    r = await client.post(f"{API}/auth/switch-company", json={"company_id": company["id"]}, headers=headers)
    h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    duties = await coa_account(client, company, h, "Duties and Taxes")
    accts = {}
    for name in ("Output CGST", "Output SGST", "Output IGST", "Input GST"):
        rr = await client.post(
            f"{API}/accounts",
            json={"account_name": name, "parent_account_id": duties["id"], "account_type": "Tax"},
            headers=h,
        )
        assert rr.status_code == 201, rr.text
        accts[name] = rr.json()["id"]
    await _seed_hsn()
    wh = (await client.post(f"{API}/warehouses", json={"warehouse_name": "Main"}, headers=h)).json()
    return h, wh, accts


async def _item(client, h, wh, code, hsn, uom="Nos", **extra):
    body = {"item_code": code, "standard_rate": "0", "valuation_rate": "0", "default_warehouse_id": wh["id"],
            "hsn_sac_code": hsn, "stock_uom": uom, **extra}
    r = await client.post(f"{API}/items", json=body, headers=h)
    assert r.status_code == 201, r.text
    return r.json()


async def _cust(client, h, name, gstin=None):
    body = {"customer_name": name}
    if gstin:
        body["tax_id"] = gstin
    r = await client.post(f"{API}/customers", json=body, headers=h)
    assert r.status_code == 201, r.text
    return r.json()


async def _si(client, h, cust, lines, *, day="2026-07-10", submit=True, **extra):
    """Sales invoice; ``lines`` = [(item, qty, rate, uom-or-None)]. ``uom=None`` leaves the
    line without a unit, as API and imported invoices often do."""
    items = []
    for it, q, rate, uom in lines:
        line = {"item_id": it["id"], "item_name": it["item_code"], "qty": q, "rate": str(rate)}
        if uom:
            line["uom"] = uom
        items.append(line)
    r = await client.post(
        f"{API}/sales-invoices", json={"customer_id": cust["id"], "posting_date": day, **extra, "items": items},
        headers=h,
    )
    assert r.status_code == 201, r.text
    inv = r.json()
    if submit:
        s = await client.post(f"{API}/sales-invoices/{inv['id']}/submit", headers=h)
        assert s.status_code == 200, s.text
        inv = s.json()
    return inv


async def _get(client, h, path):
    r = await client.get(f"{API}/gst-returns/{path}", params=PERIOD, headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def _b2b_inv(j, name):
    return next(i for blk in j["b2b"] for i in blk["inv"] if i["inum"] == name)


# ---------------------------------------------------------------- the scenario


async def test_gstr1_json_is_portal_ready(ctx):
    client, _c, base = ctx
    h, wh, _accts = await _company(client, base)
    fridge = await _item(client, h, wh, "FRIDGE", "84182100")
    pepper = await _item(client, h, wh, "PEPPER", "09041100", uom="Kg")
    rice = await _item(client, h, wh, "RICE", "10063020", uom="Kg", gst_treatment="Nil-Rated")
    design = await _item(client, h, wh, "DESIGN", "998314", uom="Hour", is_stock_item=False)

    mh = await _cust(client, h, "MH Buyer", "27ABCDE1234F1Z5")
    walkin = await _cust(client, h, "Walk-in")
    far = await _cust(client, h, "Far Walk-in")

    # 1) mixed-rate B2B invoice: fridge 18% + pepper 5% (pepper line has no UOM → item's Kg)
    mixed = await _si(client, h, mh, [(fridge, 1, 10000, "Nos"), (pepper, 10, 1000, None)])
    # 2) B2B credit note: one fridge back
    cn_b2b = await _si(client, h, mh, [(fridge, 1, 10000, "Nos")], day="2026-07-20",
                       is_return=True, return_against_id=mixed["id"])
    # 3) intra-state walk-in sale + small credit note → nets in B2C-Small
    b2c = await _si(client, h, walkin, [(fridge, 1, 5000, "Nos")])
    await _si(client, h, walkin, [(fridge, 1, 1000, "Nos")], day="2026-07-21",
              is_return=True, return_against_id=b2c["id"])
    # 4) inter-state B2C-Large sale + credit note → CDNUR type B2CL
    big = await _si(client, h, far, [(fridge, 20, 10000, "Nos")], place_of_supply="29-Karnataka")
    cn_big = await _si(client, h, far, [(fridge, 5, 10000, "Nos")], day="2026-07-22",
                       place_of_supply="29-Karnataka", is_return=True, return_against_id=big["id"])
    # 5) nil-rated rice to a registered buyer → Table 8, not B2B
    nil = await _si(client, h, mh, [(rice, 50, 40, "Kg")])
    # 6) odd paise: 3 × ₹3.33 must still report 18%
    odd = await _si(client, h, mh, [(fridge, 3, "3.33", "Nos")])
    # 7) a service (SAC 99…) → HSN row with UQC NA and no quantity
    await _si(client, h, mh, [(design, 4, 2500, "Hour")])
    # 8) an invoice issued and then cancelled → counted in the document summary
    gone = await _si(client, h, mh, [(fridge, 1, 700, "Nos")])
    c = await client.post(f"{API}/sales-invoices/{gone['id']}/cancel", headers=h)
    assert c.status_code == 200, c.text

    g1 = await _get(client, h, "gstr-1")
    j = await _get(client, h, "gstr-1/json")
    _assert_portal_shape(j)

    # 1) one item per rate, at the real slabs
    m = _b2b_inv(j, mixed["name"])
    assert sorted((it["itm_det"]["rt"], it["itm_det"]["txval"]) for it in m["itms"]) == [(5, 10000), (18, 10000)]
    by_rate = {it["itm_det"]["rt"]: it["itm_det"] for it in m["itms"]}
    assert by_rate[18]["camt"] == 900 and by_rate[18]["samt"] == 900
    assert by_rate[5]["camt"] == 250 and by_rate[5]["samt"] == 250
    assert m["val"] == 22300
    # the screen shows the main rate and both slices
    scr = next(i for blk in g1["b2b"] for i in blk["invoices"] if i["name"] == mixed["name"])
    assert {Decimal(x["rate"]) for x in scr["items"]} == {Decimal(5), Decimal(18)}

    # 2) CDNR carries the fields the portal requires
    nt = next(n for blk in j["cdnr"] for n in blk["nt"] if n["nt_num"] == cn_b2b["name"])
    assert nt["rchrg"] == "N" and nt["inv_typ"] == "R" and nt["ntty"] == "C"
    assert nt["itms"][0]["itm_det"] == {"txval": 10000.0, "rt": 18.0, "camt": 900.0, "samt": 900.0, "csamt": 0.0}

    # 3) the walk-in credit note reduces B2C-Small; it is not reported as B2CL
    assert [r for r in j["b2cs"] if r["sply_ty"] == "INTRA"] == [
        {"sply_ty": "INTRA", "pos": "27", "typ": "OE", "txval": 4000.0, "rt": 18.0,
         "iamt": 0.0, "camt": 360.0, "samt": 360.0, "csamt": 0.0}
    ]

    # 4) the B2C-Large note is CDNUR type B2CL, inter-state, IGST only
    assert [n["nt_num"] for n in j["cdnur"]] == [cn_big["name"]]
    note = j["cdnur"][0]
    assert note["typ"] == "B2CL" and note["pos"] == "29"
    assert note["itms"][0]["itm_det"] == {"txval": 50000.0, "rt": 18.0, "iamt": 9000.0, "csamt": 0.0}

    # 5) nil-rated supply: Table 8 only
    assert all(i["inum"] != nil["name"] for blk in j["b2b"] for i in blk["inv"])
    assert j["nil"]["inv"] == [{"sply_ty": "INTRAB2B", "nil_amt": 2000.0, "expt_amt": 0.0, "ngsup_amt": 0.0}]

    # 6) paise rounding still reports a real slab
    assert [it["itm_det"]["rt"] for it in _b2b_inv(j, odd["name"])["itms"]] == [18]

    # 7) HSN tabs: units mapped (Kg → KGS, also for the line without a UOM), services NA / 0
    b2b_hsn = {(r["hsn_sc"], r["rt"]): r for r in j["hsn"]["hsn_b2b"]}
    assert b2b_hsn[("09041100", 5)]["uqc"] == "KGS" and b2b_hsn[("09041100", 5)]["qty"] == 10
    assert b2b_hsn[("10063020", 0)]["uqc"] == "KGS"
    assert b2b_hsn[("998314", 18)]["uqc"] == "NA" and b2b_hsn[("998314", 18)]["qty"] == 0
    assert b2b_hsn[("84182100", 18)]["uqc"] == "NOS"
    b2c_hsn = {(r["hsn_sc"], r["rt"]): r for r in j["hsn"]["hsn_b2c"]}
    # walk-in 5,000 − 1,000 and far walk-in 2,00,000 − 50,000
    assert b2c_hsn[("84182100", 18)]["txval"] == 154000 and b2c_hsn[("84182100", 18)]["qty"] == 15

    # 8) document summary: outward invoices (1) incl. the cancelled one, credit notes (5)
    det = {d["doc_num"]: d["docs"] for d in j["doc_issue"]["doc_det"]}
    assert set(det) == {1, 5}
    inv_docs = det[1][0]
    assert inv_docs["totnum"] == 7 and inv_docs["cancel"] == 1 and inv_docs["net_issue"] == 6
    assert det[5][0]["totnum"] == 3 and det[5][0]["cancel"] == 0

    # Every reported value ties back to the return's total taxable value
    t = sum(it["itm_det"]["txval"] for blk in j["b2b"] for i in blk["inv"] for it in i["itms"])
    t += sum(it["itm_det"]["txval"] for blk in j.get("b2cl", []) for i in blk["inv"] for it in i["itms"])
    t += sum(r["txval"] for r in j["b2cs"])
    t -= sum(it["itm_det"]["txval"] for blk in j["cdnr"] for n in blk["nt"] for it in n["itms"])
    t -= sum(it["itm_det"]["txval"] for n in j["cdnur"] for it in n["itms"])
    t += sum(r["nil_amt"] + r["expt_amt"] + r["ngsup_amt"] for r in j["nil"]["inv"])
    assert round(t, 2) == float(g1["totals"]["taxable_value"])
    hsn_t = sum(r["txval"] for tab in j["hsn"].values() for r in tab)
    assert round(hsn_t, 2) == float(g1["totals"]["taxable_value"])


async def test_item_tax_template_rate_wins_over_hsn(ctx):
    """An item with its own tax template (12%) under an 18% HSN is reported at 12%."""
    client, _c, base = ctx
    h, wh, accts = await _company(client, base)
    tmpl = await client.post(
        f"{API}/registry/item-tax-template",
        json={"title": "GST 12%", "details": [{"account_head_id": accts["Output CGST"], "rate": 6},
                                               {"account_head_id": accts["Output SGST"], "rate": 6}]},
        headers=h,
    )
    assert tmpl.status_code in (200, 201), tmpl.text
    special = await _item(client, h, wh, "SPECIAL", "84182100", item_tax_template_id=tmpl.json()["id"])
    fridge = await _item(client, h, wh, "FRIDGE", "84182100")
    mh = await _cust(client, h, "MH Buyer", "27ABCDE1234F1Z5")
    inv = await _si(client, h, mh, [(special, 1, 1000, "Nos"), (fridge, 1, 1000, "Nos")])
    assert Decimal(inv["total_taxes_and_charges"]) == Decimal("300")  # 120 + 180

    j = await _get(client, h, "gstr-1/json")
    _assert_portal_shape(j)
    got = sorted((it["itm_det"]["rt"], it["itm_det"]["camt"]) for it in _b2b_inv(j, inv["name"])["itms"])
    assert got == [(12, 60), (18, 90)]


async def test_iff_json_carries_rate_wise_items(ctx):
    """The QRMP monthly IFF upload shares the B2B serialiser — mixed rates split there too."""
    client, _c, base = ctx
    h, wh, _accts = await _company(client, base)
    fridge = await _item(client, h, wh, "FRIDGE", "84182100")
    pepper = await _item(client, h, wh, "PEPPER", "09041100", uom="Kg")
    ka = await _cust(client, h, "KA Buyer", "29ABCDE1234F1Z5")
    inv = await _si(client, h, ka, [(fridge, 1, 10000, "Nos"), (pepper, 2, 500, "Kg")])
    j = await _get(client, h, "iff/json")
    _assert_portal_shape(j)
    got = sorted((it["itm_det"]["rt"], it["itm_det"]["iamt"]) for it in _b2b_inv(j, inv["name"])["itms"])
    assert got == [(5, 50), (18, 1800)]
