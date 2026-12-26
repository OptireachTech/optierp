"""Integration: the calendar reads the preceding year where the Act does (plan 0.4), and D9.

D9 (market audit): the demo showed Kestrel with *both* MGT-7 and MGT-7A overdue for FY 2025-26. The MGT-7
row was raised in September, when every non-OPC company got MGT-7; the dated small-company limits then put
MGT-7A on the calendar beside it, and nothing retired the first. They are two forms of one duty, so the
calendar now closes the untouched one when the other is on the calendar for the year, and reopens it if
the figures swing back.

0.4: s.2(85)(ii) (the small company's turnover), s.135(1) (CSR) and r.13 of the Accounts Rules (internal
audit) test the immediately preceding financial year.
"""

import json
import uuid
from datetime import date
from pathlib import Path

import pytest
import pytest_asyncio

pytestmark = pytest.mark.asyncio

API = "/api/v1"
CR = 10_000_000
SEED = Path(__file__).resolve().parents[2] / "data" / "seeds" / "secretarial_compliance_rules.json"


@pytest_asyncio.fixture(autouse=True)
async def _schema(ctx):  # noqa: ARG001 - depended on for ordering; it builds the schema
    return None


def _seed_row(code: str) -> dict:
    return next(r for r in json.loads(SEED.read_text(encoding="utf-8")) if r["code"] == code)


async def _entity(client, headers, name, cin, **extra) -> str:
    resp = await client.post(
        f"{API}/secretarial/entities",
        json={"entity_name": name, "kind": "company", "entity_class": "private", "cin": cin, **extra},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


async def _published(client, headers, company_id, code, *, from_seed=True, **fields) -> str:
    """Seed a rule as a draft from the catalogue and publish it, as a reviewer would."""
    from app.core.database import async_session_factory, set_company_context
    from app.models.secretarial import SecretarialComplianceRule

    row = dict(_seed_row(code)) if from_seed else {}
    row.update(fields)
    async with async_session_factory() as db:
        await set_company_context(db, company_id)
        rule = SecretarialComplianceRule(
            company_id=None,
            code=code,
            version=int(row.get("version", 1)),
            title=row.get("title", code),
            form_code=row.get("form_code"),
            due_formula=row.get("due_formula"),
            applicability=row.get("applicability") or {"kinds": ["company"]},
            is_system=True,
            review_status="draft",
        )
        db.add(rule)
        await db.commit()
        rule_id = str(rule.id)
    for status in ("reviewed", "approved"):
        resp = await client.post(
            f"{API}/secretarial/compliance/rules/{rule_id}/review", json={"review_status": status}, headers=headers
        )
        assert resp.status_code == 200, resp.text
    resp = await client.post(
        f"{API}/secretarial/compliance/rules/{rule_id}/review",
        json={"review_status": "published", "reviewer_name": "A. Reviewer", "reviewer_credential": "ACS 00000",
              "reviewed_on": "2026-01-01", "effective_from": "2020-01-01"},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    return rule_id


async def _facts(client, headers, entity_id, fy, **figures) -> None:
    resp = await client.put(
        f"{API}/secretarial/entities/{entity_id}/facts",
        json={"fy": fy, **{k: str(v) for k, v in figures.items()}},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text


async def _generate(client, headers, entity_id, fy) -> dict:
    resp = await client.post(
        f"{API}/secretarial/compliance/generate", json={"fy": fy, "entity_id": entity_id}, headers=headers
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


async def _rows(client, headers, entity_id, fy) -> dict[str, dict]:
    resp = await client.get(
        f"{API}/secretarial/compliance/items", params={"entity_id": entity_id, "fy": fy}, headers=headers
    )
    assert resp.status_code == 200, resp.text
    return {i["rule_code"]: i for i in resp.json()["items"]}


# --- D9: two forms of one duty --------------------------------------------------------------------------


async def test_d9_a_small_company_has_one_annual_return_on_its_calendar_not_two(ctx):
    from app.core.database import async_session_factory, set_company_context
    from app.models.secretarial import SecretarialComplianceItem

    client, company, headers = ctx
    entity_id = await _entity(client, headers, "Kestrel Components Pvt Ltd", "U29100MH2016PTC500001",
                              incorporated_on="2016-08-03")
    await _published(client, headers, company["id"], "MGT-7")
    await _published(client, headers, company["id"], "MGT-7A")

    # What the September calendar left behind: MGT-7 for FY 2025-26, overdue and untouched.
    async with async_session_factory() as db:
        await set_company_context(db, company["id"])
        db.add(SecretarialComplianceItem(
            company_id=uuid.UUID(company["id"]), entity_id=uuid.UUID(entity_id), rule_code="MGT-7",
            title="Annual Return (MGT-7)", form_code="MGT-7", fy="2025-26", due_on=date(2026, 11, 29),
            status="overdue",
        ))
        await db.commit()

    # Kestrel's figures: paid-up Rs 2 cr; turnover Rs 28 cr in FY 2024-25 and Rs 31 cr in FY 2025-26.
    await _facts(client, headers, entity_id, "2025-26", paid_up_capital=2 * CR, turnover=31 * CR)
    await _facts(client, headers, entity_id, "2024-25", paid_up_capital=2 * CR, turnover=28 * CR)
    await _generate(client, headers, entity_id, "2025-26")

    rows = await _rows(client, headers, entity_id, "2025-26")
    assert rows["MGT-7A"]["status"] == "overdue" and rows["MGT-7A"]["due_on"] == "2026-11-29"
    assert rows["MGT-7"]["status"] == "not_applicable"
    assert rows["MGT-7"]["notes"].startswith("Replaced by MGT-7A") and "preceding financial year" in rows["MGT-7"]["notes"]
    open_returns = [c for c, r in rows.items() if c in ("MGT-7", "MGT-7A") and r["status"] not in ("not_applicable",)]
    assert open_returns == ["MGT-7A"]

    history = await client.get(f"{API}/secretarial/compliance/items/{rows['MGT-7']['id']}/history", headers=headers)
    assert history.status_code == 200, history.text
    assert any(h.get("to_status") == "not_applicable" for h in _history_rows(history.json()))

    # The preceding year turns out larger: not a small company after all. MGT-7 comes back, MGT-7A goes.
    await _facts(client, headers, entity_id, "2024-25", paid_up_capital=2 * CR, turnover=150 * CR)
    await _generate(client, headers, entity_id, "2025-26")
    rows = await _rows(client, headers, entity_id, "2025-26")
    assert rows["MGT-7"]["status"] == "overdue" and not (rows["MGT-7"]["notes"] or "").startswith("Replaced")
    assert rows["MGT-7A"]["status"] == "not_applicable" and rows["MGT-7A"]["notes"].startswith("Replaced by MGT-7")


def _history_rows(payload):
    if isinstance(payload, dict):
        for key in ("items", "history", "status_history"):
            if isinstance(payload.get(key), list):
                return payload[key]
        return []
    return payload


async def test_d9_a_row_someone_is_working_on_is_never_closed(ctx):
    client, company, headers = ctx
    entity_id = await _entity(client, headers, "Worked Pvt Ltd", "U29100MH2016PTC500011", incorporated_on="2016-08-03")
    await _published(client, headers, company["id"], "MGT-7")
    await _published(client, headers, company["id"], "MGT-7A")
    await _facts(client, headers, entity_id, "2025-26", paid_up_capital=2 * CR, turnover=31 * CR)
    await _generate(client, headers, entity_id, "2025-26")  # no preceding year yet: MGT-7, flagged
    rows = await _rows(client, headers, entity_id, "2025-26")
    assert set(rows) == {"MGT-7"} and "preceding financial year is not entered" in rows["MGT-7"]["notes"]

    resp = await client.patch(
        f"{API}/secretarial/compliance/items/{rows['MGT-7']['id']}",
        json={"status": "in_progress", "notes": "Preparing MGT-7 with the client"},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    await _facts(client, headers, entity_id, "2024-25", turnover=28 * CR)
    await _generate(client, headers, entity_id, "2025-26")
    rows = await _rows(client, headers, entity_id, "2025-26")
    assert rows["MGT-7"]["status"] == "in_progress" and rows["MGT-7"]["notes"] == "Preparing MGT-7 with the client"
    assert rows["MGT-7A"]["status"] in ("overdue", "upcoming", "due")


# --- 0.4: the preceding year --------------------------------------------------------------------------


async def test_csr_follows_the_preceding_years_profit(ctx):
    """s.135(1): a net profit of Rs 5 crore or more during the immediately preceding financial year."""
    client, company, headers = ctx
    entity_id = await _entity(client, headers, "Profit Pvt Ltd", "U29100MH2016PTC500012", incorporated_on="2016-08-03")
    await _published(client, headers, company["id"], "CSR-2")

    # A big profit this year does not bring CSR in for this year...
    await _facts(client, headers, entity_id, "2024-25", net_profit=1 * CR, net_worth=15 * CR, turnover=30 * CR)
    await _facts(client, headers, entity_id, "2025-26", net_profit=8 * CR, net_worth=20 * CR, turnover=40 * CR)
    await _generate(client, headers, entity_id, "2025-26")
    assert "CSR-2" not in await _rows(client, headers, entity_id, "2025-26")

    # ...it brings it in for the next year.
    await _generate(client, headers, entity_id, "2026-27")
    rows = await _rows(client, headers, entity_id, "2026-27")
    assert "CSR-2" in rows and not rows["CSR-2"]["notes"]


async def test_a_company_in_its_first_year_has_no_csr_and_its_size_is_paid_up_alone(ctx):
    client, company, headers = ctx
    entity_id = await _entity(client, headers, "Newco Pvt Ltd", "U29100MH2025PTC500013", incorporated_on="2025-06-01")
    await _published(client, headers, company["id"], "CSR-2")
    await _published(client, headers, company["id"], "MGT-7")
    await _published(client, headers, company["id"], "MGT-7A")
    await _facts(client, headers, entity_id, "2025-26", paid_up_capital=1 * CR, net_profit=9 * CR, turnover=60 * CR)
    await _generate(client, headers, entity_id, "2025-26")
    rows = await _rows(client, headers, entity_id, "2025-26")
    assert "CSR-2" not in rows
    assert "MGT-7A" in rows and "MGT-7" not in rows


async def test_internal_audit_is_on_the_calendar_from_the_preceding_years_turnover(ctx):
    client, company, headers = ctx
    entity_id = await _entity(client, headers, "Big Turnover Pvt Ltd", "U29100MH2016PTC500014", incorporated_on="2016-08-03")
    await _published(client, headers, company["id"], "INTERNAL-AUDIT")
    await _facts(client, headers, entity_id, "2024-25", turnover=250 * CR, borrowings=10 * CR)
    await _generate(client, headers, entity_id, "2025-26")
    rows = await _rows(client, headers, entity_id, "2025-26")
    assert rows["INTERNAL-AUDIT"]["due_on"] == "2026-03-31" and not rows["INTERNAL-AUDIT"]["notes"]

    # FY 2025-26's own turnover decides FY 2026-27, and it is not entered: flagged, not dropped.
    await _generate(client, headers, entity_id, "2026-27")
    rows = await _rows(client, headers, entity_id, "2026-27")
    assert "preceding financial year not entered" in rows["INTERNAL-AUDIT"]["notes"]


async def test_the_applicability_screen_agrees_with_the_calendar(ctx):
    """'Why each obligation applies' used to run only each rule's own predicate, which says MGT-7 for every
    private company. It now makes the calendar's judgment."""
    client, company, headers = ctx
    entity_id = await _entity(client, headers, "Agree Pvt Ltd", "U29100MH2016PTC500015", incorporated_on="2016-08-03")
    await _published(client, headers, company["id"], "MGT-7")
    await _published(client, headers, company["id"], "MGT-7A")
    await _facts(client, headers, entity_id, "2025-26", paid_up_capital=1 * CR)
    await _facts(client, headers, entity_id, "2024-25", turnover=20 * CR)
    resp = await client.get(
        f"{API}/secretarial/entities/{entity_id}/applicability", params={"fy": "2025-26"}, headers=headers
    )
    assert resp.status_code == 200, resp.text
    verdicts = {r["rule_code"]: r["verdict"] for r in resp.json()}
    assert verdicts["MGT-7A"] == "applies" and verdicts["MGT-7"] == "not_applicable"
    await _generate(client, headers, entity_id, "2025-26")
    rows = await _rows(client, headers, entity_id, "2025-26")
    assert {c for c, r in rows.items() if r["status"] != "not_applicable"} == {"MGT-7A"}


async def test_entering_the_preceding_years_figures_settles_this_years_calendar(ctx):
    """Saving FY 2024-25's figures re-runs FY 2025-26's calendar, which reads them; a doubt it had raised
    is settled without anyone pressing Generate."""
    client, company, headers = ctx
    entity_id = await _entity(client, headers, "Order Pvt Ltd", "U29100MH2016PTC500016", incorporated_on="2016-08-03")
    await _published(client, headers, company["id"], "MGT-7")
    await _published(client, headers, company["id"], "MGT-7A")
    await _facts(client, headers, entity_id, "2025-26", paid_up_capital=1 * CR)
    rows = await _rows(client, headers, entity_id, "2025-26")
    assert set(rows) == {"MGT-7"} and rows["MGT-7"]["notes"].startswith("Applicability could not be decided")

    await _facts(client, headers, entity_id, "2024-25", turnover=20 * CR)
    rows = await _rows(client, headers, entity_id, "2025-26")
    assert rows["MGT-7"]["status"] == "not_applicable" and rows["MGT-7A"]["status"] != "not_applicable"
    # No calendar was opened for a year nobody started.
    assert await _rows(client, headers, entity_id, "2026-27") == {}
