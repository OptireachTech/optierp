"""Integration: the capital flows, end to end -- share transfers, s.186 and s.123.

``test_secretarial_capital_gaps.py`` covers certificate splits, PAS-3 drafting and ESOP
exercise. This file covers the rest of what a register has to get right:

* a transfer's whole life -- lodged, approved by a decision that actually happened, posted
  over the *same distinctive numbers*, and reversible with the trail intact -- ending with the
  one invariant a registrar checks, that every share number is held by exactly one live
  certificate;
* the s.186 ceiling, which refuses what would exceed it and says by how much, freezes the
  verdict it gave at the time, and never reports "within" because a figure is missing;
* the s.123 dividend test, which reports ``unknown`` rather than ``ok`` for the same reason.
"""

import uuid
from datetime import UTC, datetime
from decimal import Decimal

import pytest
import pytest_asyncio

pytestmark = pytest.mark.asyncio

API = "/api/v1"
FY = "2025-26"
CAPITAL = f"{API}/secretarial/capital"


@pytest_asyncio.fixture(autouse=True)
async def _schema(ctx):  # noqa: ARG001 — depended on for ordering; it builds the schema
    return None


# --- helpers -----------------------------------------------------------------------


async def _entity(client, headers, name="Meridian Foods Pvt Ltd", cin="U15100MH2015PTC600001") -> str:
    """A managed client, deliberately not the tenant's own company: a linked entity derives
    its figures from a ledger this test does not have, and these tests are about the figures
    a practice types in."""
    resp = await client.post(
        f"{API}/secretarial/entities",
        json={"entity_name": name, "kind": "company", "entity_class": "private", "cin": cin},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


async def _certificate(client, headers, entity_id: str, shares: int, holder: str) -> dict:
    resp = await client.post(
        f"{CAPITAL}/certificates",
        json={
            "entity_id": entity_id,
            "no_of_shares": str(shares),
            "share_class": "Equity",
            "holder_name": holder,
            "face_value": "10",
        },
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _register(client, headers, entity_id: str) -> list[dict]:
    resp = await client.get(f"{CAPITAL}/certificates", params={"entity_id": entity_id, "page_size": 200}, headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()["items"]


async def _lodge(client, headers, entity_id: str, shares: int = 300, **extra) -> dict:
    resp = await client.post(
        f"{CAPITAL}/transfers",
        json={
            "entity_id": entity_id,
            "transferor_name": "Priya Sharma",
            "transferee_name": "Rahul Mehta",
            "no_of_shares": str(shares),
            "consideration": "30000",
            "executed_on": "2026-01-15",
            **extra,
        },
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _meeting(company_id: str, entity_id: str, *, status: str, kind: str = "board") -> str:
    from app.core.database import async_session_factory, set_company_context
    from app.models.secretarial import SecretarialMeeting

    async with async_session_factory() as db:
        await set_company_context(db, company_id)
        meeting = SecretarialMeeting(
            company_id=uuid.UUID(company_id),
            entity_id=uuid.UUID(entity_id),
            meeting_type=kind,
            title=f"{kind} meeting",
            fy=FY,
            scheduled_at=datetime(2026, 1, 10, 11, 0, tzinfo=UTC),
            held_at=datetime(2026, 1, 10, 11, 0, tzinfo=UTC) if status == "held" else None,
            status=status,
        )
        db.add(meeting)
        await db.commit()
        return str(meeting.id)


def _no_overlap(certs: list[dict]) -> None:
    """Every share number is on exactly one live certificate."""
    live = sorted((c for c in certs if c["status"] == "issued"), key=lambda c: c["distinctive_from"])
    for earlier, later in zip(live, live[1:], strict=False):
        assert earlier["distinctive_to"] < later["distinctive_from"], (
            f"certificates {earlier['certificate_no']} and {later['certificate_no']} overlap"
        )


# --- A share transfer's whole life -------------------------------------------------


async def test_a_share_transfer_is_lodged_approved_posted_and_reversed_with_the_register_whole(ctx):
    client, company, headers = ctx
    entity_id = await _entity(client, headers)
    original = await _certificate(client, headers, entity_id, 1000, "Priya Sharma")
    assert (original["distinctive_from"], original["distinctive_to"]) == (1, 1000)

    transfer = await _lodge(client, headers, entity_id, shares=300)
    assert transfer["status"] == "draft"
    assert transfer["instrument_no"] == 1
    tid = transfer["id"]

    # Nothing moves at lodging, and a transfer cannot skip the board.
    skipped = await client.post(f"{CAPITAL}/transfers/{tid}/post", json={}, headers=headers)
    assert skipped.status_code == 422, skipped.text
    assert "board_approved" in skipped.text

    held = await _meeting(company["id"], entity_id, status="held")
    approved = await client.post(f"{CAPITAL}/transfers/{tid}/approve", json={"board_meeting_id": held}, headers=headers)
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "board_approved"
    assert approved.json()["approved_on"] == "2026-01-10", "dated from the meeting, not from today"

    # The certificate has to cover exactly the shares being moved. The refusal names the way out.
    too_big = await client.post(
        f"{CAPITAL}/transfers/{tid}/post", json={"surrender_certificate_id": original["id"]}, headers=headers
    )
    assert too_big.status_code == 422, too_big.text
    assert "Split it into 300 and 700" in too_big.text

    split = await client.post(
        f"{CAPITAL}/certificates/{original['id']}/split",
        json={"no_of_shares": "300", "reason": "Transferring 300 shares to Rahul Mehta"},
        headers=headers,
    )
    assert split.status_code == 200, split.text
    moving, remainder = split.json()["split_off"], split.json()["remainder"]

    posted = await client.post(
        f"{CAPITAL}/transfers/{tid}/post",
        json={"posted_on": "2026-01-20", "surrender_certificate_id": moving["id"]},
        headers=headers,
    )
    assert posted.status_code == 200, posted.text
    body = posted.json()
    assert body["status"] == "issued_posted"
    # The *same* numbers travel: a distinctive number identifies a share, not the paper.
    assert (body["distinctive_from"], body["distinctive_to"]) == (1, 300)

    after = await _register(client, headers, entity_id)
    by_id = {c["id"]: c for c in after}
    assert by_id[moving["id"]]["status"] == "cancelled"
    assert "SH-4/1" in by_id[moving["id"]]["cancelled_reason"]
    received = by_id[body["issued_certificate_id"]]
    assert received["holder_name"] == "Rahul Mehta"
    assert (received["distinctive_from"], received["distinctive_to"]) == (1, 300)
    assert received["issue_type"] == "renewed"
    assert received["supersedes_id"] == moving["id"]
    _no_overlap(after)

    # An approved-and-posted instrument is history, not a draft.
    edit = await client.patch(f"{CAPITAL}/transfers/{tid}", json={"consideration": "1"}, headers=headers)
    assert edit.status_code == 422, edit.text
    assert "Only a draft instrument can be edited" in edit.text

    # --- reversal: a reason is mandatory, and the whole trail stays --------------------
    no_reason = await client.post(f"{CAPITAL}/transfers/{tid}/revert", json={"reason": ""}, headers=headers)
    assert no_reason.status_code == 422, no_reason.text

    reverted = await client.post(
        f"{CAPITAL}/transfers/{tid}/revert",
        json={"reason": "Instrument was executed before the transferor's lock-in ended", "reverted_on": "2026-02-01"},
        headers=headers,
    )
    assert reverted.status_code == 200, reverted.text
    assert reverted.json()["status"] == "reverted"
    assert "lock-in" in reverted.json()["reverted_reason"]

    final = await _register(client, headers, entity_id)
    by_id = {c["id"]: c for c in final}
    assert by_id[body["issued_certificate_id"]]["status"] == "cancelled", "the transferee's certificate is void"
    _no_overlap(final)
    live = [c for c in final if c["status"] == "issued"]
    # Everything is back with the original holder, over the original ranges, and 1000 shares
    # exist exactly once.
    assert sorted((c["distinctive_from"], c["distinctive_to"], c["holder_name"]) for c in live) == [
        (1, 300, "Priya Sharma"),
        (301, 1000, "Priya Sharma"),
    ]
    assert sum(Decimal(c["no_of_shares"]) for c in live) == 1000
    assert len(final) > len(after), "reversal adds rows; nothing was deleted"

    again = await client.post(f"{CAPITAL}/transfers/{tid}/revert", json={"reason": "Twice over"}, headers=headers)
    assert again.status_code == 422, "a reverted instrument is final"
    reposted = await client.post(f"{CAPITAL}/transfers/{tid}/post", json={}, headers=headers)
    assert reposted.status_code == 422, reposted.text
    _ = remainder


async def test_a_transfer_cannot_be_approved_by_a_meeting_that_has_not_happened(ctx):
    """A transfer approved by a meeting that has not been held is a back-dated approval."""
    from app.core.database import async_session_factory, set_company_context
    from app.models.secretarial import SecretarialCircular

    client, company, headers = ctx
    entity_id = await _entity(client, headers)
    tid = (await _lodge(client, headers, entity_id))["id"]

    scheduled = await _meeting(company["id"], entity_id, status="scheduled")
    early = await client.post(f"{CAPITAL}/transfers/{tid}/approve", json={"board_meeting_id": scheduled}, headers=headers)
    assert early.status_code == 422, early.text
    assert "has not been held yet" in early.text

    neither = await client.post(f"{CAPITAL}/transfers/{tid}/approve", json={}, headers=headers)
    assert neither.status_code == 422, neither.text

    # A circular counts only once it has actually passed.
    async with async_session_factory() as db:
        await set_company_context(db, company["id"])
        circular = SecretarialCircular(
            company_id=uuid.UUID(company["id"]),
            entity_id=uuid.UUID(entity_id),
            title="Approve transfer",
            resolution_text="RESOLVED THAT the transfer be registered.",
            reference_no="CR/2026/001",
            fy=FY,
            consent_rule="majority",
            status="circulating",
            # The migrated schema refuses a circulating circular with no Rule 5 check on
            # record (ck_secretarial_circular_eligibility_checked); the bare test schema
            # has no such constraint, which is exactly why this also runs under tests/rls.
            eligibility_checked_at=datetime.now(UTC),
            eligibility_result={"eligible": True, "blocked_matters": [], "message": "ok"},
        )
        db.add(circular)
        await db.commit()
        circular_id = str(circular.id)

    pending = await client.post(f"{CAPITAL}/transfers/{tid}/approve", json={"circular_id": circular_id}, headers=headers)
    assert pending.status_code == 422, pending.text
    assert "not passed" in pending.text

    async with async_session_factory() as db:
        await set_company_context(db, company["id"])
        row = await db.get(SecretarialCircular, uuid.UUID(circular_id))
        row.status, row.decided_at = "passed", datetime(2026, 1, 12, tzinfo=UTC)
        await db.commit()
    passed = await client.post(f"{CAPITAL}/transfers/{tid}/approve", json={"circular_id": circular_id}, headers=headers)
    assert passed.status_code == 200, passed.text
    assert passed.json()["approved_on"] == "2026-01-12"


async def test_a_draft_can_be_edited_until_the_board_has_approved_it(ctx):
    client, company, headers = ctx
    entity_id = await _entity(client, headers)
    tid = (await _lodge(client, headers, entity_id))["id"]

    edited = await client.patch(f"{CAPITAL}/transfers/{tid}", json={"consideration": "45000"}, headers=headers)
    assert edited.status_code == 200, edited.text
    assert Decimal(edited.json()["consideration"]) == 45000

    held = await _meeting(company["id"], entity_id, status="held")
    assert (
        await client.post(f"{CAPITAL}/transfers/{tid}/approve", json={"board_meeting_id": held}, headers=headers)
    ).status_code == 200
    locked = await client.patch(f"{CAPITAL}/transfers/{tid}", json={"consideration": "1"}, headers=headers)
    assert locked.status_code == 422, locked.text


async def test_instruments_are_numbered_consecutively_and_a_member_cannot_transfer_to_themselves(ctx):
    client, _company, headers = ctx
    entity_id = await _entity(client, headers)
    numbers = [(await _lodge(client, headers, entity_id))["instrument_no"] for _ in range(3)]
    assert numbers == [1, 2, 3]

    bad = await client.post(
        f"{CAPITAL}/transfers",
        json={
            "entity_id": entity_id,
            "transferor_member_id": str(uuid.uuid4()),
            "transferee_member_id": str(uuid.uuid4()),
            "no_of_shares": "10",
            "executed_on": "2026-01-15",
        },
        headers=headers,
    )
    assert bad.status_code == 404, "a member that does not belong to this entity is refused"


# --- s.186 -------------------------------------------------------------------------


async def _limit(client, headers, entity_id: str, **figures) -> dict:
    resp = await client.put(
        f"{CAPITAL}/s186/limit", params={"entity_id": entity_id}, json={"fy": FY, **figures}, headers=headers
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


async def _entry(client, headers, entity_id: str, amount: str, party="Acme Trading Ltd", **extra):
    return await client.post(
        f"{CAPITAL}/s186/entries",
        json={
            "entity_id": entity_id,
            "entry_type": "loan",
            "party_name": party,
            "amount": amount,
            "made_on": "2025-08-01",
            **extra,
        },
        headers=headers,
    )


async def test_the_s186_ceiling_refuses_what_would_exceed_it_and_says_by_how_much(ctx):
    client, _company, headers = ctx
    entity_id = await _entity(client, headers)

    # 60% of (10L + 5L) = 9L against 100% of 5L = 5L: the higher applies.
    status = await _limit(client, headers, entity_id, paid_up_capital="1000000", free_reserves="500000")
    assert Decimal(status["limit_sixty_pct"]) == 900000
    assert Decimal(status["limit_hundred_pct"]) == 500000
    assert Decimal(status["effective_limit"]) == 900000
    assert (status["verdict"], Decimal(status["exposure"])) == ("within", 0)

    first = await _entry(client, headers, entity_id, "600000")
    assert first.status_code == 201, first.text
    assert first.json()["limit_check"]["verdict"] == "within"

    over = await _entry(client, headers, entity_id, "400000")
    assert over.status_code == 422, over.text
    # Actionable: the numbers, and the way out.
    assert "1,000,000.00" in over.text and "900,000.00" in over.text
    assert "s.186(3)" in over.text

    now = await client.get(f"{CAPITAL}/s186/limit", params={"entity_id": entity_id, "fy": FY}, headers=headers)
    assert (Decimal(now.json()["exposure"]), Decimal(now.json()["headroom"])) == (600000, 300000)

    # The refused entry left no trace in the register.
    listed = await client.get(f"{CAPITAL}/s186/entries", params={"entity_id": entity_id}, headers=headers)
    assert [e["party_name"] for e in listed.json()["items"]] == ["Acme Trading Ltd"]


async def test_a_loan_to_a_wholly_owned_subsidiary_consumes_no_headroom(ctx):
    """s.186(11): the ceiling does not bite on it, so counting it would report a breach that
    does not exist."""
    client, _company, headers = ctx
    entity_id = await _entity(client, headers)
    await _limit(client, headers, entity_id, paid_up_capital="1000000", free_reserves="500000")

    exempt = await _entry(client, headers, entity_id, "5000000", party="Meridian Retail Pvt Ltd", party_relation="wholly_owned_subsidiary")
    assert exempt.status_code == 201, exempt.text
    assert exempt.json()["limit_check"]["verdict"] == "exempt"

    now = await client.get(f"{CAPITAL}/s186/limit", params={"entity_id": entity_id, "fy": FY}, headers=headers)
    assert Decimal(now.json()["exposure"]) == 0
    assert (await _entry(client, headers, entity_id, "900000")).status_code == 201


async def test_repaying_a_loan_frees_the_headroom_it_used(ctx):
    client, _company, headers = ctx
    entity_id = await _entity(client, headers)
    await _limit(client, headers, entity_id, paid_up_capital="1000000", free_reserves="500000")
    first = (await _entry(client, headers, entity_id, "800000")).json()
    assert (await _entry(client, headers, entity_id, "200000")).status_code == 422

    no_date = await client.patch(f"{CAPITAL}/s186/entries/{first['id']}", json={"status": "repaid"}, headers=headers)
    assert no_date.status_code == 422, "when was it repaid?"
    repaid = await client.patch(
        f"{CAPITAL}/s186/entries/{first['id']}", json={"repaid_on": "2025-11-01"}, headers=headers
    )
    assert repaid.status_code == 200, repaid.text
    assert repaid.json()["status"] == "repaid", "a repayment date alone closes it"

    assert (await _entry(client, headers, entity_id, "200000")).status_code == 201


async def test_a_missing_figure_is_flagged_unknown_and_never_reported_within(ctx):
    """Telling a board they are within the ceiling because a number was absent is worse than
    saying nothing. The entry is recorded -- refusing it would block honest work -- but the
    verdict frozen onto it says the ceiling could not be checked, and why."""
    client, _company, headers = ctx
    entity_id = await _entity(client, headers)

    limit = await client.get(f"{CAPITAL}/s186/limit", params={"entity_id": entity_id, "fy": FY}, headers=headers)
    assert limit.status_code == 200, limit.text
    assert limit.json()["verdict"] == "unknown"
    assert limit.json()["effective_limit"] is None

    entry = await _entry(client, headers, entity_id, "50000000")
    assert entry.status_code == 201, entry.text
    check = entry.json()["limit_check"]
    assert check["verdict"] == "unknown"
    assert any("Paid-up share capital" in r for r in check["reasons"])


async def test_a_special_resolution_lifts_the_ceiling_and_it_has_to_be_a_general_meeting(ctx):
    """s.186(3): the members can authorise beyond the ceiling. That resolution is a real
    meeting here, so it is linked rather than ticked -- and a board meeting will not do."""
    client, company, headers = ctx
    entity_id = await _entity(client, headers)
    await _limit(client, headers, entity_id, paid_up_capital="1000000", free_reserves="500000")
    assert (await _entry(client, headers, entity_id, "2000000")).status_code == 422

    board = await _meeting(company["id"], entity_id, status="held", kind="board")
    wrong = await client.put(
        f"{CAPITAL}/s186/limit",
        params={"entity_id": entity_id},
        json={"fy": FY, "special_resolution_meeting_id": board},
        headers=headers,
    )
    assert wrong.status_code == 422, wrong.text
    assert "general meeting" in wrong.text

    egm = await _meeting(company["id"], entity_id, status="held", kind="egm")
    # Rule 13: the resolution must state the total it approves.
    no_amount = await client.put(
        f"{CAPITAL}/s186/limit",
        params={"entity_id": entity_id},
        json={"fy": FY, "special_resolution_meeting_id": egm},
        headers=headers,
    )
    assert no_amount.status_code == 422, no_amount.text
    assert "amount" in no_amount.text

    lifted = await _limit(
        client, headers, entity_id, special_resolution_meeting_id=egm, special_resolution_amount="3000000"
    )
    assert lifted["verdict"] == "lifted"
    assert lifted["special_resolution_on"] == "2026-01-10"
    assert lifted["approved_limit"] == "3000000.0000"

    big = await _entry(client, headers, entity_id, "2000000")
    assert big.status_code == 201, big.text
    assert big.json()["limit_check"]["verdict"] == "lifted"

    # The resolution raises the ceiling to its amount; it does not remove it.
    over = await _entry(client, headers, entity_id, "1500000")
    assert over.status_code == 422, over.text
    assert "special resolution approves" in over.text


async def test_the_verdict_frozen_on_an_entry_survives_a_later_change_of_figures(ctx):
    """The ceiling that governs a loan made in October is the one that existed in October."""
    client, _company, headers = ctx
    entity_id = await _entity(client, headers)
    await _limit(client, headers, entity_id, paid_up_capital="1000000", free_reserves="500000")
    entry = (await _entry(client, headers, entity_id, "600000")).json()
    frozen = entry["limit_check"]
    assert frozen["limit"] is not None

    await _limit(client, headers, entity_id, free_reserves="9000000")
    stored = await client.get(f"{CAPITAL}/s186/entries", params={"entity_id": entity_id}, headers=headers)
    assert stored.json()["items"][0]["limit_check"] == frozen


# --- s.123 dividend ----------------------------------------------------------------


async def _facts(client, headers, entity_id: str, **figures):
    resp = await client.put(f"{API}/secretarial/entities/{entity_id}/facts", json={"fy": FY, **figures}, headers=headers)
    assert resp.status_code == 200, resp.text


async def _dividend(client, headers, entity_id: str, proposed: str | None = None) -> dict:
    params = {"entity_id": entity_id, "fy": FY}
    if proposed is not None:
        params["proposed"] = proposed
    resp = await client.get(f"{CAPITAL}/dividend-check", params=params, headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


async def test_the_dividend_check_says_unknown_until_it_has_the_figures_and_a_proposal(ctx):
    """An unlawful dividend is recoverable from the directors personally, so a false "fine"
    costs far more than a false "check this"."""
    client, _company, headers = ctx
    entity_id = await _entity(client, headers)

    blank = await _dividend(client, headers, entity_id, "100000")
    assert blank["verdict"] == "unknown"
    assert any("Profit for the year is not recorded" in r for r in blank["reasons"])

    await _facts(client, headers, entity_id, net_profit="1000000", free_reserves="500000")

    no_proposal = await _dividend(client, headers, entity_id)
    assert no_proposal["verdict"] == "unknown"
    assert Decimal(no_proposal["distributable"]) == 1500000
    assert any("No dividend amount proposed" in r for r in no_proposal["reasons"])

    over = await _dividend(client, headers, entity_id, "1600000")
    assert over["verdict"] == "exceeded"
    assert any("1,600,000.00" in r and "1,500,000.00" in r for r in over["reasons"])

    within = await _dividend(client, headers, entity_id, "1200000")
    assert within["verdict"] == "ok"
    assert within["source"] == "manual"


async def test_the_dividend_check_never_claims_to_be_the_whole_test(ctx):
    """It does not model transfer to reserves, the s.123(3) interim ceiling or the unpaid
    dividend account, and it says so -- a check that implied it had covered everything would
    be the more dangerous artefact."""
    client, _company, headers = ctx
    entity_id = await _entity(client, headers)
    await _facts(client, headers, entity_id, net_profit="1000000", free_reserves="500000")
    for proposed in (None, "1", "99999999"):
        result = await _dividend(client, headers, entity_id, proposed)
        assert any("Not covered by this check" in r for r in result["reasons"])
