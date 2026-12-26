"""Integration: the s.179(3) check on hand-typed board items (workbench plan 1.1).

s.179(3) lists the powers a Board exercises only "by means of resolutions passed at meetings of the Board", and
s.117(3)(g) puts the resolutions under s.179(3) on MGT-14. Its proviso, read with G.S.R. 464(E) of 5 June 2015,
spares a private company. A library entry carries that answer; a hand-typed item is read from its wording, so
the panel names the clause it read and the filing says to confirm it.
"""

from datetime import datetime, timedelta, UTC

import pytest
import pytest_asyncio

from tests.integration.test_secretarial_compliance import API, _entity, _publish, _rule
from tests.integration.test_secretarial_event_filings import _all_items, _event_rows, _person_and_seat

pytestmark = pytest.mark.asyncio

TERM_LOAN = {
    "title": "Availing a term loan from State Bank",
    "resolution_kind": "board",
    "resolution_text": "RESOLVED THAT the Company avail a term loan of Rs 5 crore from State Bank of India.",
}
NOTING = {"title": "Noting the minutes of the last meeting", "resolution_kind": "board", "resolution_text": "RESOLVED THAT the minutes be noted."}


@pytest_asyncio.fixture(autouse=True)
async def _schema(ctx):  # noqa: ARG001
    return None


async def _board_meeting(client, headers, entity_id):
    for i in range(3):
        await _person_and_seat(client, headers, entity_id, din=f"3000000{i + 1}", on="2020-04-01", name=f"Dir {i}")
    meeting = await client.post(
        f"{API}/secretarial/meetings",
        json={
            "entity_id": entity_id,
            "meeting_type": "board",
            "scheduled_at": (datetime.now(UTC) + timedelta(days=20)).replace(microsecond=0).isoformat(),
            "venue": "Registered office",
        },
        headers=headers,
    )
    assert meeting.status_code == 201, meeting.text
    mid = meeting.json()["id"]
    agenda = await client.put(f"{API}/secretarial/meetings/{mid}/agenda", json=[TERM_LOAN, NOTING], headers=headers)
    assert agenda.status_code == 200, agenda.text
    return mid


async def _sign(client, headers, mid):
    for target, extra in (("scheduled", {}), ("held", {"on_date": "2026-11-20"}), ("minutes_draft", {}), ("minutes_signed", {})):
        step = await client.post(f"{API}/secretarial/meetings/{mid}/transition", json={"target": target, **extra}, headers=headers)
        assert step.status_code == 200, step.text


async def _panel(client, headers, mid):
    resp = await client.get(f"{API}/secretarial/meetings/{mid}/compliance", headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


async def test_a_typed_borrowing_resolution_of_a_public_company_is_flagged_and_filed(ctx):
    client, company, headers = ctx
    entity_id = await _entity(client, headers, name="Kestrel Industries Ltd", cin="U29100MH2016PLC500002", entity_class="public")
    await _publish(client, headers, await _rule(company["id"], "MGT-14", due=None, title="Filing of resolutions"))
    mid = await _board_meeting(client, headers, entity_id)

    [check] = (await _panel(client, headers, mid))["board_powers"]
    assert check["seq"] == 1 and check["title"] == TERM_LOAN["title"]
    assert "s.179(3)(d)" in [m["reference"] for m in check["matters"]]
    assert check["mgt14"] == "s.117(3)(g)" and check["note"].startswith("Read from the item's words")

    await _sign(client, headers, mid)
    [row] = _event_rows(await _all_items(client, headers, entity_id), "MGT-14")
    assert row["due_on"] == "2026-12-20", "30 days from the meeting, s.117(1)"
    assert TERM_LOAN["title"][:40] in row["title"]


async def test_a_private_company_is_told_the_matter_but_files_nothing(ctx):
    """Proviso to s.117(3)(g), read with G.S.R. 464(E): it does not apply to a private company."""
    client, company, headers = ctx
    entity_id = await _entity(client, headers)
    await _publish(client, headers, await _rule(company["id"], "MGT-14", due=None, title="Filing of resolutions"))
    mid = await _board_meeting(client, headers, entity_id)

    [check] = (await _panel(client, headers, mid))["board_powers"]
    assert check["mgt14"] is None and "s.179(3)(d)" in [m["reference"] for m in check["matters"]]

    await _sign(client, headers, mid)
    assert _event_rows(await _all_items(client, headers, entity_id), "MGT-14") == []
