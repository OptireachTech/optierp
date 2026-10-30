"""Integration: recurring commitments (the master) and their effect on the 13-week Cash Forecast (as on 3 Aug 2026).

Uses the same receivables and bills as the cash forecast tests, whose closing cash without any commitment is
24,000 / 28,000 / 19,000 / 25,000 then 25,000 for the remaining weeks."""

import pytest

from tests.integration.analytics_helpers import API, run
from tests.integration.test_analytics_cash_forecast import _bills, _closing
from tests.integration.test_analytics_receivables_forecast import AS_OF, _book

pytestmark = pytest.mark.asyncio

URL = f"{API}/registry/recurring-commitment"


async def _commit(client, headers, title, amount, frequency, start, end=None, **extra):
    body = {"title": title, "amount": amount, "frequency": frequency, "start_date": start, **extra}
    if end:
        body["end_date"] = end
    r = await client.post(URL, json=body, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


async def test_commitments_are_created_validated_and_kept_per_company(ctx):
    client, _company, headers = ctx
    made = await _commit(client, headers, "Office rent", 5000, "Monthly", "2026-05-05", kind="Rent")
    assert made["title"] == "Office rent" and made["kind"] == "Rent" and made["disabled"] is False

    bad_amount = await client.post(URL, json={"title": "Free", "amount": 0, "frequency": "Monthly",
                                              "start_date": "2026-05-05"}, headers=headers)
    assert bad_amount.status_code == 422 and "greater than zero" in bad_amount.text
    backwards = await client.post(URL, json={"title": "Backwards", "amount": 10, "frequency": "Monthly",
                                             "start_date": "2026-05-05", "end_date": "2026-05-04"}, headers=headers)
    assert backwards.status_code == 422 and "End date" in backwards.text
    duplicate = await client.post(URL, json={"title": "Office rent", "amount": 10, "frequency": "Monthly",
                                             "start_date": "2026-05-05"}, headers=headers)
    assert duplicate.status_code in (409, 422)

    r = await client.post(f"{API}/companies", json={
        "company_name": "Company B", "abbr": "CB", "default_currency": "INR", "country_code": "IN"}, headers=headers)
    sw = await client.post(f"{API}/auth/switch-company", json={"company_id": r.json()["id"]}, headers=headers)
    headers_b = {"Authorization": f"Bearer {sw.json()['access_token']}"}
    assert (await client.get(URL, headers=headers_b)).json()["items"] == []
    other = await run(client, headers_b, "cash-forecast-13-week", as_of=AS_OF)
    assert float(other["totals"]["total_commitments"]) == 0


async def test_cash_forecast_counts_each_commitment_on_its_due_dates(ctx):
    client, _company, headers = ctx
    await _book(ctx)
    await _bills(ctx)
    # Window: 3 Aug to 1 Nov 2026 (weeks 1-13).
    await _commit(client, headers, "Rent", 5000, "Monthly", "2026-05-31")          # 31 Aug, 30 Sep, 31 Oct -> weeks 5, 9, 13
    await _commit(client, headers, "Salary", 1000, "Weekly", "2026-07-31")         # 7 Aug ... 30 Oct -> every week
    await _commit(client, headers, "Term loan", 12000, "Quarterly", "2026-05-15")  # 15 Aug -> week 2 (15 Nov is outside)
    await _commit(client, headers, "Old lease", 7000, "Monthly", "2026-01-10", end="2026-08-10")  # 10 Aug only -> week 2
    await _commit(client, headers, "Cancelled plan", 99999, "Monthly", "2026-05-01", disabled=True)  # left out

    body = await run(client, headers, "cash-forecast-13-week", as_of=AS_OF)
    assert [float(r["commitments"]) for r in body["rows"]] == [
        1000, 20000, 1000, 1000, 6000, 1000, 1000, 1000, 6000, 1000, 1000, 1000, 6000]
    # Cumulative commitments subtract from the baseline 24k, 28k, 19k, 25k, 25k ... :
    assert _closing(body) == [23000, 7000, -3000, 2000, -4000, -5000, -6000, -7000, -13000,
                              -14000, -15000, -16000, -22000]
    assert [r["status"] for r in body["rows"]][:3] == ["OK", "OK", "Cash short"]
    t = body["totals"]
    assert float(t["total_commitments"]) == 47000  # 15,000 rent + 13,000 salary + 12,000 loan + 7,000 lease
    assert (t["first_short_week"], t["lowest_cash_week"], float(t["lowest_cash"])) == ("Week 3", "Week 13", -22000)
    note = next(n for n in body["notes"] if n.startswith("Recurring commitments counted"))
    assert "Rent (monthly, 5000.00 x 3)" in note and "Term loan (quarterly, 12000.00 x 1)" in note
    assert "Cancelled plan" not in note

    # Extra spend sits on top of the commitments.
    extra = await run(client, headers, "cash-forecast-13-week", as_of=AS_OF, weekly_other_outflow=100)
    assert _closing(extra)[0] == 22900


async def test_without_commitments_the_note_says_where_to_record_them(ctx):
    client, _company, headers = ctx
    body = await run(client, headers, "cash-forecast-13-week", as_of=AS_OF)
    assert float(body["totals"]["total_commitments"]) == 0
    assert any("Recurring Commitment" in n for n in body["notes"])
