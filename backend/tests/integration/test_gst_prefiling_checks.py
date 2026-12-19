"""Integration: GST pre-filing checks (GET /gst-returns/checks).

A clean period raises nothing (the default series SINV/26-27/00001 fits GST's 16 characters);
each seeded problem is reported under its own check, naming the document to fix. The sales
invoice series is set per company in GST settings and must itself fit the GST rules.
"""

import pytest

from app.core.gst_states import gstin_check_char, gstin_problem
from tests.integration.conftest import coa_account

pytestmark = pytest.mark.asyncio

API = "/api/v1"
PERIOD = {"from_date": "2026-07-01", "to_date": "2026-07-31"}


def _gstin(first14: str) -> str:
    """A GSTIN with a correct check character."""
    return first14 + gstin_check_char(first14)


COMPANY_GSTIN = _gstin("27AAPFU0939F1Z")
MH_GSTIN = _gstin("27AABCM1234D1Z")
KA_GSTIN = _gstin("29AABCK5678E1Z")
SUP_GSTIN = _gstin("27AABCS4321F1Z")


def test_gstin_validation():
    assert gstin_problem("27AAPFU0939F1ZV") is None  # a real, published GSTIN
    assert gstin_problem(COMPANY_GSTIN) is None
    assert "check" in gstin_problem("27AAPFU0939F1ZW")
    assert "15 characters" in gstin_problem("27AAPFU0939F1Z")
    assert "pattern" in gstin_problem("27AAPFU093901ZV")
    assert "state code" in gstin_problem("00AAPFU0939F1ZV")
    assert gstin_problem(None) is not None


async def _setup(client, headers, *, tax_id=COMPANY_GSTIN):
    from app.core.database import async_session_factory
    from app.models.core import HsnCode

    r = await client.post(
        f"{API}/companies",
        json={"company_name": "Checks Co", "abbr": "CHK", "default_currency": "INR",
              "country_code": "IN", "tax_id": tax_id},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    company = r.json()
    r = await client.post(f"{API}/auth/switch-company", json={"company_id": company["id"]}, headers=headers)
    h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    duties = await coa_account(client, company, h, "Duties and Taxes")
    accts = {}
    for name in ("Output CGST", "Output SGST", "Output IGST", "Input GST"):
        rr = await client.post(f"{API}/accounts", json={"account_name": name, "parent_account_id": duties["id"],
                                                        "account_type": "Tax"}, headers=h)
        assert rr.status_code == 201, rr.text
        accts[name] = rr.json()["id"]
    async with async_session_factory() as db:
        db.add(HsnCode(hsn_code="84182100", description="Refrigerator", gst_rate=18, gst_treatment="Taxable"))
        db.add(HsnCode(hsn_code="09041100", description="Pepper", gst_rate=5, gst_treatment="Taxable"))
        await db.commit()
    wh = (await client.post(f"{API}/warehouses", json={"warehouse_name": "Main"}, headers=h)).json()
    return h, wh, accts


async def _item(client, h, wh, code, hsn=None, uom="Nos"):
    body = {"item_code": code, "standard_rate": "0", "valuation_rate": "0", "default_warehouse_id": wh["id"],
            "stock_uom": uom}
    if hsn:
        body["hsn_sac_code"] = hsn
    r = await client.post(f"{API}/items", json=body, headers=h)
    assert r.status_code == 201, r.text
    return r.json()


async def _party(client, h, kind, name, gstin=None):
    body = {f"{kind}_name": name}
    if gstin:
        body["tax_id"] = gstin
    r = await client.post(f"{API}/{kind}s", json=body, headers=h)
    assert r.status_code == 201, r.text
    return r.json()


async def _si(client, h, cust, item, rate, *, submit=True, qty=1, **extra):
    r = await client.post(
        f"{API}/sales-invoices",
        json={"customer_id": cust["id"], "posting_date": "2026-07-10", **extra,
              "items": [{"item_id": item["id"], "item_name": item["item_code"], "qty": qty, "rate": str(rate)}]},
        headers=h,
    )
    assert r.status_code == 201, r.text
    inv = r.json()
    if submit:
        s = await client.post(f"{API}/sales-invoices/{inv['id']}/submit", headers=h)
        assert s.status_code == 200, s.text
        inv = s.json()
    return inv


async def _pi(client, h, sup, item, rate, *, bill_no=None, submit=True, **extra):
    body = {"supplier_id": sup["id"], "posting_date": "2026-07-12", **extra,
            "items": [{"item_id": item["id"], "item_name": item["item_code"], "qty": 1, "rate": str(rate)}]}
    if bill_no:
        body["bill_no"] = bill_no
    r = await client.post(f"{API}/purchase-invoices", json=body, headers=h)
    assert r.status_code == 201, r.text
    inv = r.json()
    if submit:
        s = await client.post(f"{API}/purchase-invoices/{inv['id']}/submit", headers=h)
        assert s.status_code == 200, s.text
        inv = s.json()
    return inv


async def _checks(client, h):
    r = await client.get(f"{API}/gst-returns/checks", params=PERIOD, headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def _by_code(report):
    return {c["code"]: c for c in report["checks"]}


def _names(check):
    return {d["name"] for d in check["documents"]}


async def test_clean_period_is_ready_to_file(ctx):
    client, _c, base = ctx
    h, wh, _accts = await _setup(client, base)
    fridge = await _item(client, h, wh, "FRIDGE", "84182100")
    mh = await _party(client, h, "customer", "MH Buyer", MH_GSTIN)
    inv = await _si(client, h, mh, fridge, 10000)
    sup = await _party(client, h, "supplier", "MH Supplier", SUP_GSTIN)
    await _pi(client, h, sup, fridge, 6000, bill_no="S-101")

    # the default series: 16 characters, financial year taken from the posting date
    assert inv["name"] == "SINV/26-27/00001"

    rep = await _checks(client, h)
    assert rep["checks"] == [], rep["checks"]
    assert rep["ready"] is True and rep["error_count"] == 0 and rep["warning_count"] == 0
    assert "Invoice and note numbers the GST portal won't accept" in rep["passed"]
    assert "Your company's GSTIN" in rep["passed"]
    assert "Tax charged differs from the HSN / item rate" in rep["passed"]


async def test_each_problem_is_reported_with_its_document(ctx):
    client, _c, base = ctx
    h, wh, accts = await _setup(client, base, tax_id="27AAPFU0939F1ZW")  # bad check character
    fridge = await _item(client, h, wh, "FRIDGE", "84182100")
    pepper = await _item(client, h, wh, "PEPPER", "09041100", uom="Kg")
    no_hsn = await _item(client, h, wh, "MYSTERY")
    short = await _item(client, h, wh, "SHORTHSN", "8418")
    unknown = await _item(client, h, wh, "ODDHSN", "12345678")
    other_line = await _item(client, h, wh, "FRIDGEPART", "84182190")  # subheading 841821 is listed
    service = await _item(client, h, wh, "SUPPORT", "998313")  # the test HSN list has no SAC codes
    oddunit = await _item(client, h, wh, "ODDUNIT", "84182100", uom="Each")

    mh = await _party(client, h, "customer", "MH Buyer", MH_GSTIN)
    ka = await _party(client, h, "customer", "KA Buyer", KA_GSTIN)
    typo = await _party(client, h, "customer", "Typo Buyer", "27AABCM1234D1ZZ")
    walkin = await _party(client, h, "customer", "Bengaluru Walk-in")
    addr = await client.post(
        f"{API}/registry/address",
        json={"address_title": "Home", "address_line1": "MG Road", "city": "Bengaluru", "state": "Karnataka",
              "customer_id": walkin["id"]},
        headers=h,
    )
    assert addr.status_code in (200, 201), addr.text

    bad_gstin_inv = await _si(client, h, typo, fridge, 1000)
    missing_hsn_inv = await _si(client, h, mh, no_hsn, 1000)
    short_inv = await _si(client, h, mh, short, 1000)
    unknown_inv = await _si(client, h, mh, unknown, 1000)
    await _si(client, h, mh, other_line, 1000)
    await _si(client, h, mh, service, 1000)
    unit_inv = await _si(client, h, mh, oddunit, 1000)
    # IGST charged on an intra-state sale → wrong tax head
    igst_intra = await _si(client, h, mh, fridge, 1000, taxes=[
        {"account_head_id": accts["Output IGST"], "rate": "18", "description": "IGST"}])
    # 18% charged on a 5% item → tax mismatch
    over = await _si(client, h, ka, pepper, 1000, taxes=[
        {"account_head_id": accts["Output IGST"], "rate": "18", "description": "IGST"}])
    # walk-in with a Karnataka address, place of supply left at the default → taxed as Maharashtra
    pos_inv = await _si(client, h, walkin, fridge, 1000)
    # export without shipping bill
    foreign = await _party(client, h, "customer", "Overseas Ltd")
    export_inv = await _si(client, h, foreign, fridge, 5000, gst_category="Export")
    # drafts
    draft_si = await _si(client, h, mh, fridge, 1000, submit=False)

    sup_typo = await _party(client, h, "supplier", "Typo Supplier", "27AABCS4321F1ZZ")
    sup_ok = await _party(client, h, "supplier", "Good Supplier", SUP_GSTIN)
    sup_unreg = await _party(client, h, "supplier", "Local Shop")
    await _pi(client, h, sup_typo, fridge, 500, bill_no="T-1")
    no_bill = await _pi(client, h, sup_ok, fridge, 500)
    unreg_itc = await _pi(client, h, sup_unreg, fridge, 500, taxes=[
        {"account_head_id": accts["Input GST"], "rate": "18", "description": "Input GST"}])
    draft_pi = await _pi(client, h, sup_ok, fridge, 500, bill_no="D-1", submit=False)

    # an invoice numbered under an older, longer series (issued before the switch)
    from sqlalchemy import update

    from app.core.database import async_session_factory
    from app.models.accounts.invoicing import SalesInvoice

    async with async_session_factory() as db:
        await db.execute(update(SalesInvoice).where(SalesInvoice.id == bad_gstin_inv["id"])
                         .values(name="ACC-SINV-2026-00099"))
        await db.commit()

    rep = await _checks(client, h)
    c = _by_code(rep)

    assert c["COMPANY_GSTIN"]["severity"] == "error"
    assert "check" in c["COMPANY_GSTIN"]["documents"][0]["detail"]
    assert _names(c["CUSTOMER_GSTIN"]) == {"Typo Buyer"}
    assert _names(c["DOC_NUMBER"]) == {"ACC-SINV-2026-00099"}
    assert c["DOC_NUMBER"]["documents"][0]["detail"] == "19 characters"
    assert missing_hsn_inv["name"] in _names(c["MISSING_HSN"])
    assert _names(c["HSN_SHORT"]) == {short_inv["name"]}
    # 8418 is a known heading; 84182190 sits under the listed 84182100; SAC codes aren't listed
    assert _names(c["HSN_UNKNOWN"]) == {unknown_inv["name"]}
    assert _names(c["UNIT_UNKNOWN"]) == {unit_inv["name"]}
    assert _names(c["WRONG_TAX_TYPE"]) == {igst_intra["name"]}
    assert over["name"] in _names(c["TAX_MISMATCH"])
    assert igst_intra["name"] not in _names(c["TAX_MISMATCH"])  # 18% is the right amount
    assert _names(c["POS_MISMATCH"]) == {pos_inv["name"]}
    assert "Karnataka" in c["POS_MISMATCH"]["documents"][0]["detail"]
    assert _names(c["EXPORT_DETAILS"]) == {export_inv["name"]}
    assert {d["id"] for d in c["DRAFT_SALES"]["documents"]} == {draft_si["id"]}
    assert _names(c["SUPPLIER_GSTIN"]) == {"Typo Supplier"}
    assert _names(c["PURCHASE_NO_BILL_NO"]) == {no_bill["name"]}
    assert _names(c["ITC_UNREGISTERED"]) == {unreg_itc["name"]}
    assert {d["id"] for d in c["DRAFT_PURCHASES"]["documents"]} == {draft_pi["id"]}

    # documents link back by id; errors are listed before warnings
    assert c["WRONG_TAX_TYPE"]["documents"][0]["id"] == igst_intra["id"]
    sev = [x["severity"] for x in rep["checks"]]
    assert sev == sorted(sev, key=lambda s: 0 if s == "error" else 1)
    assert rep["ready"] is False
    assert rep["error_count"] == sum(1 for x in rep["checks"] if x["severity"] == "error")


async def test_sales_invoice_series_is_set_per_company(ctx):
    client, _c, base = ctx
    h, wh, _accts = await _setup(client, base)
    fridge = await _item(client, h, wh, "FRIDGE", "84182100")
    mh = await _party(client, h, "customer", "MH Buyer", MH_GSTIN)

    r = await client.get(f"{API}/gst-settings", headers=h)
    assert r.status_code == 200, r.text
    settings = r.json()
    assert settings["sales_invoice_series"] == "SINV/.FY./"
    assert settings["next_sales_invoice"].startswith("SINV/") and len(settings["next_sales_invoice"]) == 16

    # a series GST can't accept is refused, with the reason
    r = await client.put(f"{API}/gst-settings", json={**settings, "sales_invoice_series": "ACC-SINV-.YYYY.-"},
                         headers=h)
    assert r.status_code == 422, r.text
    assert "19 characters" in r.text
    r = await client.put(f"{API}/gst-settings", json={**settings, "sales_invoice_series": "INV_.FY."}, headers=h)
    assert r.status_code == 422, r.text

    r = await client.put(f"{API}/gst-settings", json={**settings, "sales_invoice_series": "MUM/.FY./.####"},
                         headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["sales_invoice_series"] == "MUM/.FY./.####"
    assert r.json()["next_sales_invoice"].startswith("MUM/")

    first = await _si(client, h, mh, fridge, 1000)
    second = await _si(client, h, mh, fridge, 1000, submit=False)
    april = await _si(client, h, mh, fridge, 1000, submit=False, posting_date="2027-04-02")
    assert first["name"] == "MUM/26-27/0001"
    assert second["name"] == "MUM/26-27/0002"
    assert april["name"] == "MUM/27-28/0001"  # the count restarts with the financial year

    # the other company keeps its own (default) series
    r = await client.get(f"{API}/gst-settings", headers=base)
    assert r.json()["sales_invoice_series"] == "SINV/.FY./"


async def test_company_pan_must_match_gstin(ctx):
    """Characters 3–12 of the GSTIN are the PAN; a company PAN that differs is flagged."""
    from sqlalchemy import update

    from app.core.database import async_session_factory
    from app.models.core import Company

    client, _c, base = ctx
    h, _wh, _accts = await _setup(client, base)

    async def set_pan(pan):
        async with async_session_factory() as db:
            await db.execute(update(Company).where(Company.tax_id == COMPANY_GSTIN).values(pan=pan))
            await db.commit()

    await set_pan("AABCM1234C")
    report = await _checks(client, h)
    (check,) = [c for c in report["checks"] if c["code"] == "COMPANY_PAN"]
    assert check["severity"] == "warning" and report["ready"]
    assert COMPANY_GSTIN[2:12] in check["documents"][0]["detail"]

    await set_pan(COMPANY_GSTIN[2:12])
    assert "COMPANY_PAN" not in {c["code"] for c in (await _checks(client, h))["checks"]}
