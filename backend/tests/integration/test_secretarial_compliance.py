"""Integration: the compliance calendar, end to end.

The engine is the product's differentiator, and every guarantee it makes is a *refusal to
guess*: a rule nobody has signed off does not generate obligations; a threshold that cannot
be evaluated does not quietly exempt a company; regenerating never overwrites work someone
started; a waiver needs a reason; a reminder goes out once. These tests pin each of those
through the public API (and, for the nightly job, the job's own entry point).

Rules are inserted as drafts and published through the review endpoint, so the publish gate
is exercised rather than bypassed -- the shipped catalogue is deliberately *not* used here,
because a test that passes only while the catalogue happens to say something is a test of
the catalogue.
"""

import uuid
from datetime import date, timedelta

import pytest
import pytest_asyncio

pytestmark = pytest.mark.asyncio

API = "/api/v1"
FY = "2025-26"  # closes 31 March 2026 for the default financial year end


@pytest_asyncio.fixture(autouse=True)
async def _schema(ctx):  # noqa: ARG001 — depended on for ordering; it builds the schema
    return None


# --- helpers -----------------------------------------------------------------------


async def _entity(client, headers, name="Kestrel Components Pvt Ltd", cin="U29100MH2016PTC500001", **extra) -> str:
    resp = await client.post(
        f"{API}/secretarial/entities",
        json={"entity_name": name, "kind": "company", "entity_class": "private", "cin": cin, **extra},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


async def _rule(company_id: str, code: str, *, due=None, applicability=None, title=None) -> str:
    """A draft rule, in the shared system catalogue (no owning tenant)."""
    from app.core.database import async_session_factory, set_company_context
    from app.models.secretarial import SecretarialComplianceRule

    async with async_session_factory() as db:
        await set_company_context(db, company_id)
        rule = SecretarialComplianceRule(
            company_id=None,
            code=code,
            title=title or f"Test obligation {code}",
            due_formula=due,
            applicability=applicability or {"kinds": ["company"]},
            is_system=True,
            review_status="draft",
        )
        db.add(rule)
        await db.commit()
        return str(rule.id)


async def _review(client, headers, rule_id: str, status: str, **extra):
    return await client.post(
        f"{API}/secretarial/compliance/rules/{rule_id}/review",
        json={"review_status": status, **extra},
        headers=headers,
    )


async def _publish(client, headers, rule_id: str) -> None:
    for status in ("reviewed", "approved"):
        resp = await _review(client, headers, rule_id, status)
        assert resp.status_code == 200, resp.text
    resp = await _review(
        client,
        headers,
        rule_id,
        "published",
        reviewer_name="A. Reviewer",
        reviewer_credential="ACS 00000",
        reviewed_on="2026-01-01",
    )
    assert resp.status_code == 200, resp.text


async def _generate(client, headers, entity_id: str, fy: str = FY) -> dict:
    resp = await client.post(
        f"{API}/secretarial/compliance/generate", json={"fy": fy, "entity_id": entity_id}, headers=headers
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


async def _items(client, headers, entity_id: str, fy: str = FY) -> list[dict]:
    resp = await client.get(
        f"{API}/secretarial/compliance/items",
        params={"entity_id": entity_id, "fy": fy},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["items"]


async def _set_facts(client, headers, entity_id: str, fy: str, **figures):
    resp = await client.put(
        f"{API}/secretarial/entities/{entity_id}/facts", json={"fy": fy, **figures}, headers=headers
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


# --- The publish gate --------------------------------------------------------------


async def test_a_rule_nobody_has_signed_off_generates_nothing(ctx):
    """Statutory wording is never published anonymously, and an unpublished rule is not
    allowed to tell a client what they owe."""
    client, company, headers = ctx
    entity_id = await _entity(client, headers)
    rule_id = await _rule(company["id"], "T-AGM", due={"anchor": "fy_end"})

    draft = await _generate(client, headers, entity_id)
    assert draft["items_created"] == 0
    assert draft["unpublished_rules_ignored"] == 1
    assert await _items(client, headers, entity_id) == []

    # The path is draft -> reviewed -> approved -> published; it cannot be skipped.
    jump = await _review(client, headers, rule_id, "published", reviewer_name="A. Reviewer", reviewed_on="2026-01-01")
    assert jump.status_code == 422, jump.text
    assert "draft → reviewed → approved → published" in jump.text

    assert (await _review(client, headers, rule_id, "reviewed")).status_code == 200
    assert (await _review(client, headers, rule_id, "approved")).status_code == 200
    anonymous = await _review(client, headers, rule_id, "published")
    assert anonymous.status_code == 422, anonymous.text
    assert "name of the person who reviewed" in anonymous.text

    counts = await client.get(f"{API}/secretarial/compliance/rules/review-status", headers=headers)
    assert counts.status_code == 200, counts.text
    assert counts.json().get("approved") == 1

    assert (
        await _review(
            client, headers, rule_id, "published", reviewer_name="A. Reviewer", reviewed_on="2026-01-01"
        )
    ).status_code == 200
    live = await _generate(client, headers, entity_id)
    assert live["items_created"] == 1
    [item] = await _items(client, headers, entity_id)
    assert item["rule_code"] == "T-AGM"
    assert item["due_on"] == "2026-03-31"
    assert item["status"] in ("upcoming", "due", "overdue")


async def test_an_event_based_rule_is_not_scheduled_by_the_year_sweep(ctx):
    """No formula means "created when the event is captured", not "invent a date"."""
    client, company, headers = ctx
    entity_id = await _entity(client, headers)
    await _publish(client, headers, await _rule(company["id"], "T-EVENT", due=None))
    result = await _generate(client, headers, entity_id)
    assert result["items_created"] == 0
    assert await _items(client, headers, entity_id) == []


# --- Regenerating is safe ----------------------------------------------------------


async def test_regenerating_is_idempotent_and_never_overwrites_work_in_progress(ctx):
    from sqlalchemy import update

    from app.core.database import async_session_factory, set_company_context
    from app.models.secretarial import SecretarialComplianceRule

    client, company, headers = ctx
    entity_id = await _entity(client, headers)
    for code in ("T-ONE", "T-TWO"):
        await _publish(client, headers, await _rule(company["id"], code, due={"anchor": "fy_end"}))

    first = await _generate(client, headers, entity_id)
    assert first["items_created"] == 2
    again = await _generate(client, headers, entity_id)
    assert (again["items_created"], again["items_refreshed"]) == (0, 0), "a second press changes nothing"
    assert len(await _items(client, headers, entity_id)) == 2

    # Somebody picks one up.
    worked = next(i for i in await _items(client, headers, entity_id) if i["rule_code"] == "T-ONE")
    started = await client.patch(
        f"{API}/secretarial/compliance/items/{worked['id']}",
        json={"status": "in_progress", "notes": "Draft with the client"},
        headers=headers,
    )
    assert started.status_code == 200, started.text

    # The rule's due date is corrected at source; both rows would move.
    async with async_session_factory() as db:
        await set_company_context(db, company["id"])
        await db.execute(
            update(SecretarialComplianceRule)
            .where(SecretarialComplianceRule.code.in_(("T-ONE", "T-TWO")))
            .values(due_formula={"anchor": "fy_end", "offset_days": 30})
        )
        await db.commit()

    fixed = await _generate(client, headers, entity_id)
    assert fixed["items_refreshed"] == 1, "only the row nobody had started is corrected"
    by_code = {i["rule_code"]: i for i in await _items(client, headers, entity_id)}
    assert by_code["T-TWO"]["due_on"] == "2026-04-30"
    assert by_code["T-ONE"]["due_on"] == "2026-03-31", "work in progress keeps the date it was started against"
    assert by_code["T-ONE"]["status"] == "in_progress"


# --- Applicability is decided from figures, and never silently exempts -------------


async def test_applicability_is_decided_from_the_figures_and_a_missing_one_is_flagged_not_exempted(ctx):
    client, company, headers = ctx
    entity_id = await _entity(client, headers)
    csr = {"all": [{"eq": ["entity.kind", "company"]}, {"gte": ["facts.net_profit", 50_000_000]}]}
    await _publish(client, headers, await _rule(company["id"], "T-CSR", due={"anchor": "fy_end"}, applicability=csr))

    # No figures at all: the rule cannot be evaluated, and a compliance tool must not read
    # that as "you owe nothing".
    unknown = await client.get(
        f"{API}/secretarial/entities/{entity_id}/applicability", params={"fy": FY}, headers=headers
    )
    assert unknown.status_code == 200, unknown.text
    [verdict] = unknown.json()
    assert verdict["verdict"] == "unknown"

    flagged = await _generate(client, headers, entity_id)
    assert (flagged["items_created"], flagged["applicability_unknown"]) == (1, 1)
    [row] = await _items(client, headers, entity_id)
    assert "could not be decided" in (row["notes"] or ""), "the row is created and flagged for a human"

    # Figures below the threshold: not applicable, and no row is created for a year that has none.
    await _set_facts(client, headers, entity_id, "2024-25", net_profit="1000000")
    below = await _generate(client, headers, entity_id, "2024-25")
    assert (below["items_created"], below["items_skipped_not_applicable"]) == (0, 1)
    decided = await client.get(
        f"{API}/secretarial/entities/{entity_id}/applicability", params={"fy": "2024-25"}, headers=headers
    )
    assert decided.json()[0]["verdict"] == "not_applicable"
    # Written for the person reading the calendar, in lakh and crore, not "clause 2 matched".
    assert any("net profit" in r and "10.00 L" in r and "5.00 Cr" in r for r in decided.json()[0]["reasons"])


async def test_saving_new_figures_adds_a_newly_applicable_obligation_without_pressing_generate(ctx):
    """A company that crosses the s.135 net-profit test should not find out at next year's
    review. The re-evaluation is additive: it never removes a row on the strength of a
    number moving."""
    client, company, headers = ctx
    entity_id = await _entity(client, headers)
    csr = {"gte": ["facts.net_profit", 50_000_000]}
    await _publish(client, headers, await _rule(company["id"], "T-CSR", due={"anchor": "fy_end"}, applicability=csr))
    await _publish(client, headers, await _rule(company["id"], "T-ALWAYS", due={"anchor": "fy_end"}))

    await _set_facts(client, headers, entity_id, FY, net_profit="1000000")
    assert [i["rule_code"] for i in await _items(client, headers, entity_id)] == ["T-ALWAYS"]

    await _set_facts(client, headers, entity_id, FY, net_profit="60000000")
    assert sorted(i["rule_code"] for i in await _items(client, headers, entity_id)) == ["T-ALWAYS", "T-CSR"]

    # ...and moving back under the line removes nothing: that is a conversation, not a delete.
    await _set_facts(client, headers, entity_id, FY, net_profit="2000000")
    assert sorted(i["rule_code"] for i in await _items(client, headers, entity_id)) == ["T-ALWAYS", "T-CSR"]

    # `reevaluate=false` saves the figures and leaves the calendar alone.
    other = await _entity(client, headers, name="Other Co Pvt Ltd", cin="U29100MH2016PTC500002")
    quiet = await client.put(
        f"{API}/secretarial/entities/{other}/facts",
        params={"reevaluate": "false"},
        json={"fy": FY, "net_profit": "60000000"},
        headers=headers,
    )
    assert quiet.status_code == 200, quiet.text
    assert await _items(client, headers, other) == []


async def test_the_undecided_flag_is_retired_once_the_figures_settle_it(ctx):
    """A row added because applicability could not be decided must stop saying so when it can be.
    If the figures say it applies the flag goes; if they say it does not, the row stays (nothing
    is removed on the strength of a number) but now says why it probably should not."""
    client, company, headers = ctx
    applies = await _entity(client, headers, name="Big Co Pvt Ltd", cin="U29100MH2016PTC500010")
    exempt = await _entity(client, headers, name="Small Co Pvt Ltd", cin="U29100MH2016PTC500011")
    csr = {"gte": ["facts.net_profit", 50_000_000]}
    await _publish(client, headers, await _rule(company["id"], "T-CSR", due={"anchor": "fy_end"}, applicability=csr))

    for entity_id in (applies, exempt):
        await _generate(client, headers, entity_id)
        [row] = await _items(client, headers, entity_id)
        assert "could not be decided" in row["notes"], "no figures yet: added and flagged"

    await _set_facts(client, headers, applies, FY, net_profit="60000000")
    [row] = await _items(client, headers, applies)
    assert row["notes"] is None, "it applies, so the doubt is gone"

    await _set_facts(client, headers, exempt, FY, net_profit="1000000")
    [row] = await _items(client, headers, exempt)
    assert row["rule_code"] == "T-CSR", "the row is not removed on the strength of a number"
    assert row["notes"].startswith("Now judged not applicable")
    assert "could not be decided" not in row["notes"]

    # A note a person wrote is never touched by the engine.
    typed = await client.patch(
        f"{API}/secretarial/compliance/items/{row['id']}", json={"notes": "Confirmed with the auditor"}, headers=headers
    )
    assert typed.status_code == 200, typed.text
    await _set_facts(client, headers, exempt, FY, net_profit="2000000")
    [row] = await _items(client, headers, exempt)
    assert row["notes"] == "Confirmed with the auditor"


# --- Statuses roll with the calendar, and only the ones nobody has touched ---------


async def test_statuses_roll_as_dates_pass_but_never_touch_work_someone_has_picked_up(ctx):
    from app.core.database import async_session_factory, set_company_context
    from app.models.secretarial import SecretarialComplianceItem

    client, company, headers = ctx
    entity_id = await _entity(client, headers)
    today = date.today()

    async with async_session_factory() as db:
        await set_company_context(db, company["id"])
        for code, offset, status in (
            ("FAR", 90, "upcoming"),
            ("NEAR", 10, "upcoming"),
            ("LATE", -1, "upcoming"),
            ("STARTED", -5, "in_progress"),
            ("FILED", -30, "filed"),
        ):
            db.add(
                SecretarialComplianceItem(
                    company_id=uuid.UUID(company["id"]),
                    entity_id=uuid.UUID(entity_id),
                    rule_code=code,
                    title=code,
                    fy=FY,
                    due_on=today + timedelta(days=offset),
                    status=status,
                )
            )
        await db.commit()

    rolled = await client.post(f"{API}/secretarial/compliance/refresh-statuses", headers=headers)
    assert rolled.status_code == 200, rolled.text
    assert rolled.json() == {"updated": 2}

    by_code = {i["rule_code"]: i["status"] for i in await _items(client, headers, entity_id)}
    assert by_code == {
        "FAR": "upcoming",
        "NEAR": "due",
        "LATE": "overdue",
        "STARTED": "in_progress",
        "FILED": "filed",
    }
    again = await client.post(f"{API}/secretarial/compliance/refresh-statuses", headers=headers)
    assert again.json() == {"updated": 0}, "rolling twice is a no-op"

    summary = await client.get(f"{API}/secretarial/compliance/summary", params={"entity_id": entity_id}, headers=headers)
    assert summary.status_code == 200, summary.text
    assert summary.json() == {"upcoming": 1, "due": 1, "overdue": 1, "in_progress": 1, "filed": 1}


# --- A waiver is a decision on the record ------------------------------------------


async def test_waiving_needs_a_reason_and_leaves_an_append_only_trail(ctx):
    client, company, headers = ctx
    entity_id = await _entity(client, headers)
    await _publish(client, headers, await _rule(company["id"], "T-WAIVE", due={"anchor": "fy_end"}))
    await _generate(client, headers, entity_id)
    [item] = await _items(client, headers, entity_id)

    bare = await client.patch(
        f"{API}/secretarial/compliance/items/{item['id']}", json={"status": "waived"}, headers=headers
    )
    assert bare.status_code == 422, bare.text
    assert "reason" in bare.text

    done = await client.patch(
        f"{API}/secretarial/compliance/items/{item['id']}",
        json={"status": "waived", "waived_reason": "Dormant company; exemption filed instead"},
        headers=headers,
    )
    assert done.status_code == 200, done.text
    assert done.json()["status"] == "waived"

    history = await client.get(f"{API}/secretarial/compliance/items/{item['id']}/history", headers=headers)
    assert history.status_code == 200, history.text
    [entry] = history.json()
    assert entry["to_status"] == "waived"
    assert "Dormant company" in entry["reason"]

    # A closed obligation drops out of the open calendar.
    open_now = await client.get(
        f"{API}/secretarial/compliance/items", params={"entity_id": entity_id, "open_only": "true"}, headers=headers
    )
    assert open_now.json()["items"] == []


async def test_completing_without_evidence_still_stamps_a_completion_date(ctx):
    """Completion with no date at all is how a calendar becomes fiction."""
    client, company, headers = ctx
    entity_id = await _entity(client, headers)
    await _publish(client, headers, await _rule(company["id"], "T-DONE", due={"anchor": "fy_end"}))
    await _generate(client, headers, entity_id)
    [item] = await _items(client, headers, entity_id)

    done = await client.patch(
        f"{API}/secretarial/compliance/items/{item['id']}", json={"status": "completed"}, headers=headers
    )
    assert done.status_code == 200, done.text
    assert done.json()["completed_on"] == date.today().isoformat()


# --- Reminders go out once ---------------------------------------------------------


async def test_a_reminder_is_sent_once_per_lead_time_and_a_second_run_sends_nothing(ctx):
    """Recorded against (item, lead time) under a unique constraint, so the nightly job can
    be re-run -- after a crash, or by two workers -- without chasing anyone twice."""
    from sqlalchemy import func, select

    from app.core.database import async_session_factory, set_company_context
    from app.jobs.secretarial_reminders import process_secretarial_reminders
    from app.models.secretarial import SecretarialComplianceItem, SecretarialComplianceReminder

    client, company, headers = ctx
    # The job walks tenants that have opened the module -- i.e. that have a settings row, which
    # the module's first screen creates on read. Creating an entity does not.
    assert (await client.get(f"{API}/secretarial/settings", headers=headers)).status_code == 200
    with_email = await _entity(client, headers, email="cs@kestrel.example")
    no_email = await _entity(client, headers, name="Silent Co Pvt Ltd", cin="U29100MH2016PTC500003")
    today = date.today()

    async with async_session_factory() as db:
        await set_company_context(db, company["id"])
        for entity_id, offset in ((with_email, 7), (with_email, 30), (no_email, 7), (with_email, 20)):
            db.add(
                SecretarialComplianceItem(
                    company_id=uuid.UUID(company["id"]),
                    entity_id=uuid.UUID(entity_id),
                    rule_code=f"R{offset}",
                    title=f"Obligation due in {offset} days",
                    fy=FY,
                    due_on=today + timedelta(days=offset),
                    status="upcoming",
                )
            )
        await db.commit()

    async def recorded() -> list[tuple[int, str]]:
        async with async_session_factory() as db:
            await set_company_context(db, company["id"])
            rows = await db.execute(
                select(SecretarialComplianceReminder.offset_days, SecretarialComplianceReminder.status)
                .order_by(SecretarialComplianceReminder.offset_days)
            )
            return [(o, s) for o, s in rows.all()]

    await process_secretarial_reminders(on_date=today)
    first = await recorded()
    # 7 and 30 are lead times; 20 is not. The entity with no address is *recorded* as a
    # failed attempt so the gap is visible, rather than skipped silently every night.
    assert sorted(o for o, _s in first) == [7, 7, 30]
    assert ("failed" in {s for _o, s in first}), "the address-less entity is recorded, not skipped"

    await process_secretarial_reminders(on_date=today)
    assert await recorded() == first, "a second run on the same day sends and records nothing"

    async with async_session_factory() as db:
        await set_company_context(db, company["id"])
        assert await db.scalar(select(func.count()).select_from(SecretarialComplianceReminder)) == 3
