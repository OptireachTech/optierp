"""A supplier's MSME status arrives with it, from Tally and from a spreadsheet.

Suppliers gained ``msme_category`` / ``udyam_number`` (migration 0117) after the
importer was written, so every migrated supplier arrived as "not MSME" — and the
45-day payment rule for Micro and Small suppliers (MSMED Act; s.43B(h)) never
applied to them.
"""

import asyncio
import base64
import io

import pytest

pytestmark = pytest.mark.asyncio

TALLY_XML = """<ENVELOPE>
 <HEADER><TALLYREQUEST>Import Data</TALLYREQUEST></HEADER>
 <BODY><IMPORTDATA>
  <REQUESTDESC><STATICVARIABLES><SVCURRENTCOMPANY>Acme Traders</SVCURRENTCOMPANY></STATICVARIABLES></REQUESTDESC>
  <REQUESTDATA>
   <TALLYMESSAGE><LEDGER NAME="Shree Packaging"><GUID>m-1</GUID>
     <PARENT>Sundry Creditors</PARENT>
     <MSMEREGISTRATIONDETAILS.LIST><DATE>20220401</DATE>
       <MSMEENTERPRISETYPE>Small</MSMEENTERPRISETYPE>
       <MSMEUDYAMREGNUMBER>UDYAM-MH-26-0011111</MSMEUDYAMREGNUMBER></MSMEREGISTRATIONDETAILS.LIST>
     <MSMEREGISTRATIONDETAILS.LIST><DATE>20240401</DATE>
       <MSMEENTERPRISETYPE>Micro</MSMEENTERPRISETYPE>
       <MSMEUDYAMREGNUMBER>UDYAM-MH-26-0022222</MSMEUDYAMREGNUMBER></MSMEREGISTRATIONDETAILS.LIST>
   </LEDGER></TALLYMESSAGE>
   <TALLYMESSAGE><LEDGER NAME="Typo Traders"><GUID>m-2</GUID>
     <PARENT>Sundry Creditors</PARENT>
     <MSMEREGISTRATIONDETAILS.LIST><MSMEENTERPRISETYPE>Medium</MSMEENTERPRISETYPE>
       <MSMEUDYAMREGNUMBER>UDYAM 1234</MSMEUDYAMREGNUMBER></MSMEREGISTRATIONDETAILS.LIST>
   </LEDGER></TALLYMESSAGE>
   <TALLYMESSAGE><LEDGER NAME="Big Buyer"><GUID>m-3</GUID>
     <PARENT>Sundry Debtors</PARENT>
     <MSMEREGISTRATIONDETAILS.LIST><MSMEENTERPRISETYPE>Micro</MSMEENTERPRISETYPE>
     </MSMEREGISTRATIONDETAILS.LIST>
   </LEDGER></TALLYMESSAGE>
  </REQUESTDATA>
 </IMPORTDATA></BODY>
</ENVELOPE>"""


async def _import(client, headers, raw: bytes, file_name: str) -> dict:
    resp = await client.post("/api/v1/migration/imports", headers=headers, json={
        "file_name": file_name, "title": file_name,
        "content_base64": base64.b64encode(raw).decode("ascii"),
    })
    assert resp.status_code == 201, resp.text
    session = resp.json()
    assert (await client.post(f"/api/v1/migration/imports/{session['id']}/automap",
                              headers=headers)).status_code == 200
    assert (await client.post(f"/api/v1/migration/imports/{session['id']}/run",
                              headers=headers)).status_code == 202

    from app.services.migration import background

    loop = asyncio.get_running_loop()
    deadline = loop.time() + 120
    while (await client.get(f"/api/v1/migration/imports/{session['id']}/status",
                            headers=headers)).json()["is_running"]:
        assert loop.time() < deadline
        await asyncio.sleep(0.2)
    while background.active_run_count():
        await asyncio.sleep(0.05)
    return session


async def _suppliers(client, headers) -> dict[str, dict]:
    rows = (await client.get("/api/v1/suppliers", headers=headers)).json()["items"]
    return {s["supplier_name"]: s for s in rows}


async def test_tally_msme_registration_reaches_the_supplier(ctx):
    client, _company, headers = ctx
    session = await _import(client, headers, TALLY_XML.encode("utf-8"), "msme.xml")

    suppliers = await _suppliers(client, headers)
    # The latest registration is the one in force.
    assert suppliers["Shree Packaging"]["msme_category"] == "Micro"
    assert suppliers["Shree Packaging"]["udyam_number"] == "UDYAM-MH-26-0022222"
    # A malformed Udyam number is left off, with the reason on the row; the category stays.
    assert suppliers["Typo Traders"]["msme_category"] == "Medium"
    assert suppliers["Typo Traders"]["udyam_number"] is None
    rows = (await client.get(f"/api/v1/migration/imports/{session['id']}/records", headers=headers,
                             params={"entity_key": "supplier"})).json()["items"]
    notes = [m["message"] for r in rows for m in (r.get("messages") or [])]
    assert any("Udyam number 'UDYAM 1234' is not in the UDYAM-XX-00-0000000 form" in m for m in notes)
    # MSME status is about what we owe, so a customer's is not carried.
    customers = (await client.get("/api/v1/customers", headers=headers)).json()["items"]
    assert any(c["customer_name"] == "Big Buyer" for c in customers)


async def test_the_template_has_msme_columns_and_they_import(ctx):
    client, _company, headers = ctx
    resp = await client.get("/api/v1/migration/template.xlsx", headers=headers)
    assert resp.status_code == 200, resp.text

    from openpyxl import load_workbook

    book = load_workbook(io.BytesIO(resp.content))
    sheet = book["Accounts"]
    header = [str(c.value or "") for c in sheet[1]]
    assert {"Msme Category", "Udyam Number"} <= set(header), header
    row = [None] * len(header)
    for name, value in {"Account Name": "Laxmi Fabricators", "Parent Group": "Sundry Creditors",
                        "Msme Category": "micro", "Udyam Number": "udyam-gj-01-0033333"}.items():
        row[header.index(name)] = value
    sheet.append(row)
    out = io.BytesIO()
    book.save(out)

    await _import(client, headers, out.getvalue(), "filled-template.xlsx")
    laxmi = (await _suppliers(client, headers))["Laxmi Fabricators"]
    assert (laxmi["msme_category"], laxmi["udyam_number"]) == ("Micro", "UDYAM-GJ-01-0033333")
