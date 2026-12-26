"""Integration: amending a statutory rule, and the rules amended on 2026-12-25.

An amendment arrives as a new *version* of a rule. It is seeded as a draft beside the published one,
so nothing changes for clients until a named reviewer publishes it; publishing it supersedes the old
version, which stays on file for the calendars and documents made under it.

The second half drives the calendar with the amended DIR-3 KYC rule (G.S.R. 943(E), triennial from
31 March 2026) and the dated small-company limits (G.S.R. 880(E), 1 December 2025).
"""

from datetime import date

import pytest
import pytest_asyncio

pytestmark = pytest.mark.asyncio

API = "/api/v1"


@pytest_asyncio.fixture(autouse=True)
async def _schema(ctx):  # noqa: ARG001 - depended on for ordering; it builds the schema
    return None


async def _entity(client, headers, name, cin, **extra) -> str:
    resp = await client.post(
        f"{API}/secretarial/entities",
        json={"entity_name": name, "kind": "company", "entity_class": "private", "cin": cin, **extra},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


async def _director(client, headers, entity_id, name, din, *, kyc_filed_on=None) -> str:
    person = await client.post(f"{API}/secretarial/persons", json={"full_name": name, "din": din}, headers=headers)
    assert person.status_code == 201, person.text
    person_id = person.json()["id"]
    seat = await client.post(
        f"{API}/secretarial/appointments",
        json={"entity_id": entity_id, "person_id": person_id, "role_type": "director", "appointed_on": "2020-04-01"},
        headers=headers,
    )
    assert seat.status_code == 201, seat.text
    if kyc_filed_on:
        resp = await client.patch(
            f"{API}/secretarial/persons/{person_id}",
            json={"kyc_status": "verified", "kyc_verified_on": kyc_filed_on},
            headers=headers,
        )
        assert resp.status_code == 200, resp.text
    return person_id


async def _rule(company_id, code, *, version=1, due=None, applicability=None, title=None) -> str:
    from app.core.database import async_session_factory, set_company_context
    from app.models.secretarial import SecretarialComplianceRule

    async with async_session_factory() as db:
        await set_company_context(db, company_id)
        rule = SecretarialComplianceRule(
            company_id=None,
            code=code,
            version=version,
            title=title or f"{code} v{version}",
            due_formula=due,
            applicability=applicability or {"kinds": ["company"]},
            is_system=True,
            review_status="draft",
        )
        db.add(rule)
        await db.commit()
        return str(rule.id)


async def _publish(client, headers, rule_id) -> None:
    for status in ("reviewed", "approved"):
        resp = await client.post(
            f"{API}/secretarial/compliance/rules/{rule_id}/review", json={"review_status": status}, headers=headers
        )
        assert resp.status_code == 200, resp.text
    resp = await client.post(
        f"{API}/secretarial/compliance/rules/{rule_id}/review",
        json={
            "review_status": "published",
            "reviewer_name": "A. Reviewer",
            "reviewer_credential": "ACS 00000",
            "reviewed_on": "2026-01-01",
            "effective_from": "2020-01-01",
        },
        headers=headers,
    )
    assert resp.status_code == 200, resp.text


async def _generate(client, headers, entity_id, fy) -> dict:
    resp = await client.post(
        f"{API}/secretarial/compliance/generate", json={"fy": fy, "entity_id": entity_id}, headers=headers
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


async def _items(client, headers, entity_id, fy) -> list[dict]:
    resp = await client.get(
        f"{API}/secretarial/compliance/items", params={"entity_id": entity_id, "fy": fy}, headers=headers
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["items"]


async def _rule_row(company_id, rule_id):
    import uuid

    from app.core.database import async_session_factory, set_company_context
    from app.models.secretarial import SecretarialComplianceRule

    async with async_session_factory() as db:
        await set_company_context(db, company_id)
        return await db.get(SecretarialComplianceRule, uuid.UUID(rule_id))


# --- Amendment as a new version --------------------------------------------------------------------


async def test_publishing_a_new_version_supersedes_the_old_one(ctx):
    client, company, headers = ctx
    entity_id = await _entity(client, headers, "Alpha Pvt Ltd", "U29100MH2016PTC500001")
    old = await _rule(company["id"], "T-AMEND", due={"anchor": "fy_end", "month": 9, "day": 30})
    await _publish(client, headers, old)
    assert (await _generate(client, headers, entity_id, "2025-26"))["items_created"] == 1

    new = await _rule(company["id"], "T-AMEND", version=2, due={"anchor": "fy_end", "month": 6, "day": 30})
    # A draft amendment changes nothing yet.
    await _generate(client, headers, entity_id, "2025-26")
    assert [i["due_on"] for i in await _items(client, headers, entity_id, "2025-26")] == ["2026-09-30"]

    await _publish(client, headers, new)
    assert str((await _rule_row(company["id"], old)).superseded_by_id) == new
    assert (await _rule_row(company["id"], new)).superseded_by_id is None

    await _generate(client, headers, entity_id, "2025-26")
    rows = await _items(client, headers, entity_id, "2025-26")
    assert [i["due_on"] for i in rows] == ["2026-06-30"], "one row, moved to the amended date"


async def test_the_publish_script_supersedes_the_same_way(ctx):
    from types import SimpleNamespace

    from app.core.database import async_session_factory, set_company_context
    from app.models.secretarial import SecretarialComplianceRule
    from scripts.publish_secretarial_content import _publish as script_publish

    client, company, headers = ctx
    old = await _rule(company["id"], "T-SCRIPT")
    await _publish(client, headers, old)
    new = await _rule(company["id"], "T-SCRIPT", version=2)

    args = SimpleNamespace(codes=["T-SCRIPT"], dry_run=False, reviewer_name="A. Reviewer", reviewer_credential="ACS 1")
    async with async_session_factory() as db:
        await set_company_context(db, company["id"])
        assert await script_publish(db, SecretarialComplianceRule, "rule", args, date(2026, 12, 25)) == 1
        await db.commit()
    assert str((await _rule_row(company["id"], old)).superseded_by_id) == new


async def test_the_seeder_adds_an_amended_version_beside_the_published_one(ctx):
    from sqlalchemy import select

    from app.core.database import async_session_factory, set_company_context
    from app.models.secretarial import SecretarialComplianceRule
    from scripts.seed import _seed_secretarial_rules

    client, company, headers = ctx
    old = await _rule(company["id"], "DIR-3-KYC", due={"anchor": "fy_end", "month": 9, "day": 30})
    await _publish(client, headers, old)

    async with async_session_factory() as db:
        await set_company_context(db, company["id"])
        await _seed_secretarial_rules(db)
        await db.commit()
        rows = (
            await db.execute(
                select(SecretarialComplianceRule)
                .where(SecretarialComplianceRule.code == "DIR-3-KYC")
                .order_by(SecretarialComplianceRule.version)
            )
        ).scalars().all()
    assert [(r.version, r.review_status) for r in rows] == [(1, "published"), (2, "draft")]
    assert rows[1].due_formula == {"anchor": "fy_end", "month": 6, "day": 30}
    assert rows[1].law_as_at == date(2026, 12, 25)
    # The published version is left exactly as it was: same wording, and no borrowed review date.
    assert rows[0].due_formula == {"anchor": "fy_end", "month": 9, "day": 30} and rows[0].law_as_at is None


# --- DIR-3 KYC under the amended Rule 12A -------------------------------------------------------------


async def test_dir3_kyc_falls_due_in_the_third_year_and_retires_rows_the_annual_rule_made(ctx):
    from app.core.database import async_session_factory, set_company_context
    from app.models.secretarial import SecretarialComplianceItem

    client, company, headers = ctx
    entity_id = await _entity(client, headers, "Kestrel Components Pvt Ltd", "U29100MH2016PTC500003")
    await _director(client, headers, entity_id, "Anita Rao", "08123402", kyc_filed_on="2025-09-10")

    # What the annual rule left behind: a 2025-26 row due 30 September 2026, untouched.
    import uuid

    async with async_session_factory() as db:
        await set_company_context(db, company["id"])
        db.add(
            SecretarialComplianceItem(
                company_id=uuid.UUID(company["id"]),
                entity_id=uuid.UUID(entity_id),
                rule_code="DIR-3-KYC",
                title="Director KYC (DIR-3 KYC)",
                form_code="DIR-3 KYC",
                fy="2025-26",
                due_on=date(2026, 9, 30),
                status="overdue",
            )
        )
        await db.commit()

    await _publish(client, headers, await _rule(company["id"], "DIR-3-KYC", version=2, due={"anchor": "fy_end", "month": 6, "day": 30}))

    await _generate(client, headers, entity_id, "2025-26")
    [old_row] = await _items(client, headers, entity_id, "2025-26")
    assert old_row["status"] == "not_applicable"
    assert "943(E)" in old_row["notes"] and "30 June 2028" in old_row["notes"]

    await _generate(client, headers, entity_id, "2026-27")
    assert await _items(client, headers, entity_id, "2026-27") == []

    await _generate(client, headers, entity_id, "2027-28")
    [due_row] = await _items(client, headers, entity_id, "2027-28")
    assert due_row["due_on"] == "2028-06-30" and due_row["status"] == "upcoming"
    assert "Anita Rao" in (due_row["notes"] or "")


async def test_a_director_with_no_recorded_kyc_is_cannot_tell_never_exempt(ctx):
    client, company, headers = ctx
    entity_id = await _entity(client, headers, "Riverdale Foods Pvt Ltd", "U15400MH2015PTC500004")
    await _director(client, headers, entity_id, "Vikram Shah", "08123401")
    await _publish(client, headers, await _rule(company["id"], "DIR-3-KYC", version=2, due={"anchor": "fy_end", "month": 6, "day": 30}))

    result = await _generate(client, headers, entity_id, "2026-27")
    assert result["applicability_unknown"] == 1
    [row] = await _items(client, headers, entity_id, "2026-27")
    assert row["due_on"] == "2027-06-30"
    assert "Vikram Shah" in row["notes"] and "last DIR-3 KYC" in row["notes"]


async def test_the_kyc_tracker_dates_each_director_from_their_last_filing(ctx):
    client, company, headers = ctx
    entity_id = await _entity(client, headers, "Sunrise Textiles Pvt Ltd", "U17100MH2014PTC500005")
    await _director(client, headers, entity_id, "Filed Director", "08123406", kyc_filed_on="2025-09-10")
    await _director(client, headers, entity_id, "Unknown Director", "08123407")

    rows = {r["name"]: r for r in (await client.get(f"{API}/secretarial/kyc-tracker", headers=headers)).json()}
    assert rows["Filed Director"]["next_due"] == "2028-06-30"
    assert rows["Filed Director"]["overdue"] is False
    assert rows["Unknown Director"]["next_due"] is None
    assert "not recorded" in rows["Unknown Director"]["next_due_basis"]


# --- Size rules reach the calendar with the year's own limits ------------------------------------------


async def test_a_six_crore_company_files_mgt7a_for_2025_26(ctx):
    client, company, headers = ctx
    entity_id = await _entity(client, headers, "Mid Size Pvt Ltd", "U29100MH2016PTC500006")
    # Paid-up capital at the year end, and turnover for the preceding year (s.2(85)(ii)).
    for fy in ("2024-25", "2025-26"):
        resp = await client.put(
            f"{API}/secretarial/entities/{entity_id}/facts",
            json={"fy": fy, "paid_up_capital": 60_000_000, "turnover": 300_000_000},
            headers=headers,
        )
        assert resp.status_code == 200, resp.text
    for code in ("MGT-7", "MGT-7A"):
        await _publish(client, headers, await _rule(company["id"], code, due={"anchor": "agm_due", "offset_days": 60}))

    await _generate(client, headers, entity_id, "2025-26")
    assert [i["rule_code"] for i in await _items(client, headers, entity_id, "2025-26")] == ["MGT-7A"]
