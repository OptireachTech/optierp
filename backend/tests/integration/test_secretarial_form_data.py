"""Integration: the form data sheet and fee estimate in the filing pack.

Pins what the sheet promises: values come from the records with their source, a value the module
could hold but does not is listed as missing, a value it never holds is listed to gather (and does not
stop the pack being ready), and the fee is an estimate that says so.
"""

import pytest
import pytest_asyncio

from tests.integration.test_secretarial_compliance import API, _entity, _generate, _items, _publish, _set_facts

pytestmark = pytest.mark.asyncio

FY = "2025-26"
OFFICE = {"line1": "Plot 4, MIDC", "city": "Pune", "state": "Maharashtra", "pincode": "411019"}


@pytest_asyncio.fixture(autouse=True)
async def _schema(ctx):  # noqa: ARG001
    return None


async def _form_rule(company_id: str, code: str, form: str, due: dict) -> str:
    from app.core.database import async_session_factory, set_company_context
    from app.models.secretarial import SecretarialComplianceRule

    async with async_session_factory() as db:
        await set_company_context(db, company_id)
        rule = SecretarialComplianceRule(
            company_id=None, code=code, title=f"Test {form}", form_code=form, due_formula=due,
            applicability={"kinds": ["company"]}, is_system=True, review_status="draft",
        )
        db.add(rule)
        await db.commit()
        return str(rule.id)


async def _director(client, headers, entity_id, name, din, **person):
    p = await client.post(f"{API}/secretarial/persons", json={"full_name": name, "din": din, **person}, headers=headers)
    assert p.status_code == 201, p.text
    seat = await client.post(
        f"{API}/secretarial/appointments",
        json={"entity_id": entity_id, "person_id": p.json()["id"], "role_type": "director", "appointed_on": "2020-04-01"},
        headers=headers,
    )
    assert seat.status_code == 201, seat.text


async def _pack(client, headers, item_id):
    resp = await client.get(f"{API}/secretarial/compliance/items/{item_id}/filing-pack", headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


def _value(sheet, section, label):
    [sec] = [s for s in sheet["sections"] if s["title"] == section]
    [field] = [f for f in sec["fields"] if f["label"] == label]
    return field


async def test_the_annual_return_sheet_takes_the_records_and_separates_gaps_from_things_to_gather(ctx):
    client, company, headers = ctx
    entity_id = await _entity(client, headers, email="cs@kestrel.example", registered_office=OFFICE)
    await _set_facts(client, headers, entity_id, FY, paid_up_capital=120_000_000, turnover=1_200_000_000, net_worth=300_000_000)
    await _director(client, headers, entity_id, "Anita Rao", "10000011")
    await _publish(client, headers, await _form_rule(company["id"], "MGT-7", "MGT-7", {"anchor": "fy_end", "month": 7, "day": 29}))
    await _generate(client, headers, entity_id)
    [item] = [i for i in await _items(client, headers, entity_id) if i["rule_code"] == "MGT-7"]

    pack = await _pack(client, headers, item["id"])
    sheet = pack["data_sheet"]
    assert sheet["form"] == "MGT-7" and "instruction kit" in sheet["caveat"]
    assert _value(sheet, "Company", "CIN")["value"] == "U29100MH2016PTC500001"
    assert _value(sheet, "Share capital", "Paid-up capital")["value"] == 120_000_000
    assert "Anita Rao (DIN 10000011)" in _value(sheet, "Directors and key managerial personnel", "Directors at the year end")["value"][0]
    # Rs 12 crore paid-up is over the Rs 10 crore line: MGT-8 is needed, and the reading is flagged.
    mgt8 = _value(sheet, "Certification of compliances", "Certificate by a company secretary in practice (MGT-8) needed")
    assert mgt8["value"] == "Yes" and "confirm" in mgt8["note"]

    # The module could hold the authorised capital and does not: a gap, carried into the pack.
    assert "Share capital: Authorised capital" in sheet["missing"]
    assert "Share capital: Authorised capital" in pack["missing"] and pack["ready"] is False
    # The NIC code and the remuneration are never held here: to gather, not missing.
    nic = "Principal business activities: Business activity code and description (NIC)"
    assert nic in sheet["to_gather"] and nic not in pack["missing"]
    assert _value(sheet, "Principal business activities", "Business activity code and description (NIC)")["outside"] is True

    # No authorised capital on record, so no fee is guessed (the slabs are Table A, item 5).
    fee = sheet["fee"]
    assert fee["normal_fee"] is None and fee["total"] is None
    assert "not recorded" in fee["notes"][0]

    # An issue records the authorised capital it was made within. A company that never raised its
    # capital has no increase on the record, and that figure is what the fee needs.
    from tests.integration.test_secretarial_demat import CAPITAL, _held_meeting

    event = await client.post(
        f"{CAPITAL}/events",
        json={"entity_id": entity_id, "event_type": "right_issue", "title": "Rights issue",
              "board_meeting_id": await _held_meeting(company["id"], entity_id), "authorised_capital": 150_000_000},
        headers=headers,
    )
    assert event.status_code == 201, event.text
    approved = await client.post(f"{CAPITAL}/events/{event.json()['id']}/approve", json={}, headers=headers)
    assert approved.status_code == 200, approved.text
    sheet = (await _pack(client, headers, item["id"]))["data_sheet"]
    assert float(_value(sheet, "Share capital", "Authorised capital")["value"]) == 150_000_000
    assert sheet["fee"]["normal_fee"] == 600, sheet["fee"]  # Table A: Rs 1 crore or more


async def test_the_kyc_sheet_lists_each_director_with_the_triennial_basis(ctx):
    client, company, headers = ctx
    entity_id = await _entity(client, headers, email="cs@kestrel.example", registered_office=OFFICE)
    # Filed in FY 2025-26 (the filing for the year ended 31 March 2025): not due again until 30 June 2028.
    await _director(client, headers, entity_id, "Anita Rao", "10000011", mobile="9800000001",
                    email="anita@example.com", kyc_status="verified", kyc_verified_on="2025-09-10")
    await _director(client, headers, entity_id, "Vikram Shah", "10000012")
    await _publish(client, headers, await _form_rule(company["id"], "DIR-3-KYC", "DIR-3 KYC Web",
                                                     {"anchor": "fy_end", "month": 3, "day": 30}))
    await _generate(client, headers, entity_id)
    [item] = [i for i in await _items(client, headers, entity_id) if i["rule_code"] == "DIR-3-KYC"]

    sheet = (await _pack(client, headers, item["id"]))["data_sheet"]
    assert [s["title"] for s in sheet["sections"]] == ["Anita Rao", "Vikram Shah"]
    assert _value(sheet, "Anita Rao", "Due for this year")["value"] == "No"
    assert "943(E)" in _value(sheet, "Anita Rao", "Due for this year")["note"]
    assert "Vikram Shah: Personal mobile (OTP is sent here)" in sheet["missing"]
    assert "not recorded" in _value(sheet, "Vikram Shah", "Due for this year")["note"]
    fee = sheet["fee"]
    assert fee["per_person"] is True and fee["additional_fee_verified"] is True and "300(E)" in fee["basis"]
