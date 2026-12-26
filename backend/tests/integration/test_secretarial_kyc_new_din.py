"""Integration: DIR-3 KYC for a new DIN, and the thirty-day filing for a change of particulars.

Rule 12A of the Companies (Appointment and Qualification of Directors) Rules, 2014, as substituted by
G.S.R. 943(E) (in force from 31 March 2026). Sub-rule (1): once every three consecutive financial years,
by 30 June. Sub-rule (2): within thirty days of a change in the holder's personal mobile number, email
address or residential address.
"""

from datetime import date, timedelta

import pytest
import pytest_asyncio

from tests.integration.test_secretarial_rule_amendments import (
    API,
    _entity,
    _generate,
    _items,
    _publish,
    _rule,
)

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture(autouse=True)
async def _schema(ctx):  # noqa: ARG001
    return None


async def _new_director(client, headers, entity_id, name, din, *, allotted_on, appointed_on) -> str:
    person = await client.post(
        f"{API}/secretarial/persons",
        json={"full_name": name, "din": din, "din_allotted_on": allotted_on},
        headers=headers,
    )
    assert person.status_code == 201, person.text
    assert person.json()["din_allotted_on"] == allotted_on
    seat = await client.post(
        f"{API}/secretarial/appointments",
        json={"entity_id": entity_id, "person_id": person.json()["id"], "role_type": "director", "appointed_on": appointed_on},
        headers=headers,
    )
    assert seat.status_code == 201, seat.text
    return person.json()["id"]


async def _tracker(client, headers) -> dict[str, dict]:
    resp = await client.get(f"{API}/secretarial/kyc-tracker", headers=headers)
    assert resp.status_code == 200, resp.text
    return {r["name"]: r for r in resp.json()}


async def test_a_new_din_is_first_due_in_its_third_year_on_the_calendar_and_the_tracker(ctx):
    client, company, headers = ctx
    entity_id = await _entity(client, headers, "Heron Logistics Pvt Ltd", "U63000MH2025PTC500010")
    await _new_director(client, headers, entity_id, "Kavya Menon", "10912345", allotted_on="2025-05-20", appointed_on="2025-06-01")
    await _publish(client, headers, await _rule(company["id"], "DIR-3-KYC", version=2, due={"anchor": "fy_end", "month": 6, "day": 30}))

    for fy in ("2025-26", "2026-27"):
        await _generate(client, headers, entity_id, fy)
        assert await _items(client, headers, entity_id, fy) == [], f"nothing due for {fy}"

    await _generate(client, headers, entity_id, "2027-28")
    [row] = await _items(client, headers, entity_id, "2027-28")
    assert row["due_on"] == "2028-06-30"
    assert "Kavya Menon (first filing; DIN allotted on 20 May 2025)" in row["notes"]
    assert "module's reading" in row["notes"] and "30 June 2029" in row["notes"]

    kavya = (await _tracker(client, headers))["Kavya Menon"]
    assert kavya["next_due"] == "2028-06-30"
    assert kavya["next_due_from"] == "allotment" and kavya["next_due_to_confirm"] is True
    assert kavya["din_allotted_on"] == "2025-05-20"


async def test_recording_the_first_filing_takes_over_from_the_allotment(ctx):
    client, company, headers = ctx
    entity_id = await _entity(client, headers, "Ibis Foods Pvt Ltd", "U15400MH2025PTC500011")
    person_id = await _new_director(client, headers, entity_id, "Rohan Das", "10912346", allotted_on="2025-05-20", appointed_on="2025-06-01")
    resp = await client.patch(
        f"{API}/secretarial/persons/{person_id}",
        json={"kyc_status": "verified", "kyc_verified_on": "2026-04-20"},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    rohan = (await _tracker(client, headers))["Rohan Das"]
    assert rohan["next_due_from"] == "filing" and rohan["next_due_to_confirm"] is False
    assert rohan["next_due"] == "2029-06-30", "a filing in FY 2026-27 is next due three years on"


async def test_a_change_of_particulars_is_due_in_thirty_days_and_is_filed_once(ctx):
    client, _company, headers = ctx
    entity_id = await _entity(client, headers, "Jacana Textiles Pvt Ltd", "U17100MH2020PTC500012")
    person_id = await _new_director(client, headers, entity_id, "Meera Iyer", "10912347", allotted_on="2021-02-01", appointed_on="2021-03-01")
    changed = date.today() - timedelta(days=40)
    resp = await client.post(
        f"{API}/secretarial/persons/{person_id}/kyc-changes",
        json={"changed_on": changed.isoformat(), "particulars": ["email", "mobile", "email"]},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    change = resp.json()
    assert change["due_on"] == (changed + timedelta(days=30)).isoformat()
    assert change["particulars"] == ["email", "mobile"], "each particular once"
    assert change["overdue"] is True

    meera = (await _tracker(client, headers))["Meera Iyer"]
    assert meera["change_overdue"] is True and meera["change_due"] == change["due_on"]
    assert meera["next_due"] is None, "the change does not stand in for the three-yearly filing"

    too_early = await client.post(
        f"{API}/secretarial/kyc-changes/{change['id']}/filed",
        json={"filed_on": (changed - timedelta(days=1)).isoformat()},
        headers=headers,
    )
    assert too_early.status_code == 422, too_early.text
    filed = await client.post(
        f"{API}/secretarial/kyc-changes/{change['id']}/filed",
        json={"filed_on": date.today().isoformat(), "srn": "T12345678"},
        headers=headers,
    )
    assert filed.status_code == 200, filed.text
    assert filed.json()["open"] is False and filed.json()["overdue"] is False
    meera = (await _tracker(client, headers))["Meera Iyer"]
    assert meera["change_due"] is None and meera["change_overdue"] is False

    kept = await client.delete(f"{API}/secretarial/kyc-changes/{change['id']}", headers=headers)
    assert kept.status_code == 422, "a filed change stays on record"

    slip = await client.post(
        f"{API}/secretarial/persons/{person_id}/kyc-changes",
        json={"changed_on": date.today().isoformat(), "particulars": ["residential_address"]},
        headers=headers,
    )
    assert slip.status_code == 201, slip.text
    gone = await client.delete(f"{API}/secretarial/kyc-changes/{slip.json()['id']}", headers=headers)
    assert gone.status_code == 200, gone.text
    assert [c["id"] for c in (await _tracker(client, headers))["Meera Iyer"]["change_filings"]] == [change["id"]]


async def test_what_rule_12a_2_does_not_reach_is_refused(ctx):
    client, _company, headers = ctx
    entity_id = await _entity(client, headers, "Kite Motors Pvt Ltd", "U34100MH2020PTC500013")
    person_id = await _new_director(client, headers, entity_id, "Arjun Pillai", "10912348", allotted_on="2025-07-01", appointed_on="2025-07-15")
    no_din = await client.post(f"{API}/secretarial/persons", json={"full_name": "No Din Person"}, headers=headers)
    assert no_din.status_code == 201, no_din.text

    def post(pid, **body):
        return client.post(f"{API}/secretarial/persons/{pid}/kyc-changes", json=body, headers=headers)

    today = date.today().isoformat()
    assert (await post(no_din.json()["id"], changed_on=today, particulars=["email"])).status_code == 422
    future = (date.today() + timedelta(days=1)).isoformat()
    assert (await post(person_id, changed_on=future, particulars=["email"])).status_code == 422
    assert (await post(person_id, changed_on="2025-06-30", particulars=["email"])).status_code == 422, "before the DIN"
    assert (await post(person_id, changed_on=today, particulars=[])).status_code == 422
    assert (await post(person_id, changed_on=today, particulars=["pan"])).status_code == 422, "not a rule 12A(2) particular"
    assert (await post(person_id, changed_on=today, particulars=["email"])).status_code == 201
    assert (await post(person_id, changed_on=today, particulars=["mobile"])).status_code == 409, "one change a day"

    allotted_later = await client.patch(
        f"{API}/secretarial/persons/{person_id}", json={"din_allotted_on": future}, headers=headers
    )
    assert allotted_later.status_code == 422, "a DIN cannot be allotted in the future"


async def test_another_company_cannot_reach_a_change(ctx):
    client, _company, headers = ctx
    entity_id = await _entity(client, headers, "Lark Pharma Pvt Ltd", "U24200MH2020PTC500014")
    person_id = await _new_director(client, headers, entity_id, "Sara Khan", "10912349", allotted_on="2022-01-10", appointed_on="2022-02-01")
    change = await client.post(
        f"{API}/secretarial/persons/{person_id}/kyc-changes",
        json={"changed_on": date.today().isoformat(), "particulars": ["mobile"]},
        headers=headers,
    )
    assert change.status_code == 201, change.text

    other = await client.post(
        f"{API}/companies",
        json={"company_name": "Other Co", "abbr": "OTH", "default_currency": "INR", "country_code": "IN"},
        headers=headers,
    )
    assert other.status_code == 201, other.text
    switched = await client.post(f"{API}/auth/switch-company", json={"company_id": other.json()["id"]}, headers=headers)
    other_headers = {"Authorization": f"Bearer {switched.json()['access_token']}"}

    filed = await client.post(
        f"{API}/secretarial/kyc-changes/{change.json()['id']}/filed",
        json={"filed_on": date.today().isoformat()},
        headers=other_headers,
    )
    assert filed.status_code == 404, filed.text
    removed = await client.delete(f"{API}/secretarial/kyc-changes/{change.json()['id']}", headers=other_headers)
    assert removed.status_code == 404, removed.text
    assert "Sara Khan" not in await _tracker(client, other_headers)
