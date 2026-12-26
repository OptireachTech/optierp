"""Integration: the read-only client portal.

What it is for: the standing question every practice fields — "where do we stand on
the AGM?" — currently answered by a phone call to somebody who has to go and look.

What these tests are actually pinning down is the set of things it deliberately does
*not* do, because that is what makes it safe to hand out. No account. No writes.
No cross-entity view. Revocation that bites on the next click.

The link is never asserted to be secret by inspection — it is checked by using it,
which is the only assertion that means anything.
"""

import uuid
from datetime import date, timedelta

import pytest
import pytest_asyncio

pytestmark = pytest.mark.asyncio

API = "/api/v1"


@pytest_asyncio.fixture(autouse=True)
async def _schema(ctx):  # noqa: ARG001 — depended on for ordering; it builds the schema
    return None


def _token(link: str) -> str:
    """The raw token out of the emailed URL — what the client's browser would send."""
    return link.rsplit("/", 1)[-1]


async def _entity(client, headers, name="Mango Appliances Pvt Ltd", cin="U29308MH2019PTC123456") -> str:
    resp = await client.post(
        f"{API}/secretarial/entities",
        json={"entity_name": name, "kind": "company", "entity_class": "private", "cin": cin},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


async def _invite(client, headers, entity_id: str, email: str) -> tuple[dict, str]:
    resp = await client.post(
        f"{API}/secretarial/client-portal/users",
        json={"entity_id": entity_id, "email": email, "full_name": "Priya Sharma", "role_label": "Director"},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["user"], resp.json()["link"]


async def _obligation(company_id: str, entity_id: str, *, title: str, due: date, status="upcoming"):
    from app.core.database import async_session_factory, set_company_context
    from app.models.secretarial import SecretarialComplianceItem

    async with async_session_factory() as db:
        await set_company_context(db, company_id)
        item = SecretarialComplianceItem(
            company_id=uuid.UUID(company_id),
            entity_id=uuid.UUID(entity_id),
            rule_code=title.split()[0],
            title=title,
            fy="2025-26",
            due_on=due,
            status=status,
        )
        db.add(item)
        await db.commit()
        return str(item.id)


async def test_a_client_sees_their_own_position_without_an_account(ctx):
    client, company, headers = ctx
    entity_id = await _entity(client, headers)
    await _obligation(company["id"], entity_id, title="AGM for FY 2025-26", due=date.today() + timedelta(days=60))  # always upcoming
    await _obligation(company["id"], entity_id, title="MSME-1 first half", due=date(2025, 10, 31))

    _user, link = await _invite(client, headers, entity_id, "priya@mango.example")
    assert "/p/v/" in link

    # No Authorization header anywhere below. That is the point.
    resp = await client.get(f"{API}/portal/v/{_token(link)}")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["entity_name"] == "Mango Appliances Pvt Ltd"
    assert body["viewer_name"] == "Priya Sharma"
    titles = [o["title"] for o in body["upcoming"]]
    assert "AGM for FY 2025-26" in titles
    # The same numbers the firm sees, not a softened version — a portal that quietly
    # omitted the overdue row would leave the firm trusting a screen that lies.
    assert body["overdue_count"] == 1
    late = next(o for o in body["upcoming"] if o["title"] == "MSME-1 first half")
    assert late["is_overdue"] is True


async def test_the_portal_has_no_way_to_change_anything(ctx):
    """The property that makes it safe to hand out. Checked against the routing
    table rather than by trying verbs one at a time, so a mutating route added later
    fails this test rather than shipping quietly."""
    from app.main import app

    def walk(routes):
        # FastAPI 0.139 keeps an included router as a wrapper in ``app.routes``; its own routes are
        # behind ``original_router`` (tests/unit/test_route_gating.py walks them the same way).
        for route in routes:
            inner = getattr(route, "original_router", None)
            if inner is not None:
                yield from walk(inner.routes)
            else:
                yield route

    client_routes = [
        r for r in walk(app.routes) if "/portal/v/" in getattr(r, "path", "")
    ]
    assert client_routes, "the client portal routes should be mounted"
    for route in client_routes:
        assert set(route.methods) <= {"GET", "HEAD"}, (route.path, route.methods)


async def test_a_client_link_cannot_be_used_as_a_consent_link(ctx):
    """Purpose is checked, not just validity. A portal token that worked anywhere
    would make the whole single-purpose design decorative."""
    client, _company, headers = ctx
    entity_id = await _entity(client, headers)
    _user, link = await _invite(client, headers, entity_id, "priya@mango.example")
    token = _token(link)

    # The consent and circulation routes take the same shape of token and must refuse.
    for path in (f"{API}/portal/r/{token}", f"{API}/portal/c/{token}"):
        resp = await client.get(path)
        assert resp.status_code == 403, (path, resp.status_code, resp.text)


async def test_a_client_sees_issued_documents_only(ctx):
    """A draft on a client's screen is a document they will quote back at you."""
    from app.core.database import async_session_factory, set_company_context
    from app.models.secretarial import SecretarialDocument

    client, company, headers = ctx
    entity_id = await _entity(client, headers)

    async with async_session_factory() as db:
        await set_company_context(db, company["id"])
        for title, status in (("Board minutes — 12 May", "issued"), ("Draft AGM notice", "draft")):
            db.add(
                SecretarialDocument(
                    company_id=uuid.UUID(company["id"]),
                    entity_id=uuid.UUID(entity_id),
                    title=title,
                    document_type="minutes",
                    fragment="minutes_narration",
                    status=status,
                    version=1,
                    is_current=True,
                    resolved_blocks=[{"type": "paragraph", "text": "Body."}],
                    document_date=date(2026, 5, 12),
                )
            )
        await db.commit()

    _user, link = await _invite(client, headers, entity_id, "priya@mango.example")
    resp = await client.get(f"{API}/portal/v/{_token(link)}/documents")
    assert resp.status_code == 200, resp.text
    titles = [d["title"] for d in resp.json()]
    assert titles == ["Board minutes — 12 May"], titles


async def test_a_client_cannot_reach_another_entitys_documents(ctx):
    """The token carries one entity_id, and that is the whole isolation story."""
    from app.core.database import async_session_factory, set_company_context
    from app.models.secretarial import SecretarialDocument

    client, company, headers = ctx
    mine = await _entity(client, headers)
    theirs = await _entity(client, headers, "Sunrise Textiles Pvt Ltd", "U17110MH2019PTC000111")

    async with async_session_factory() as db:
        await set_company_context(db, company["id"])
        other_doc = SecretarialDocument(
            company_id=uuid.UUID(company["id"]),
            entity_id=uuid.UUID(theirs),
            title="Sunrise board minutes",
            document_type="minutes",
            fragment="minutes_narration",
            status="issued",
            version=1,
            is_current=True,
            resolved_blocks=[{"type": "paragraph", "text": "Body."}],
        )
        db.add(other_doc)
        await db.commit()
        other_id = str(other_doc.id)

    _user, link = await _invite(client, headers, mine, "priya@mango.example")
    token = _token(link)

    listed = await client.get(f"{API}/portal/v/{token}/documents")
    assert listed.json() == []

    # And naming it directly is not found, rather than forbidden: that the other
    # company exists is not this client's business either.
    resp = await client.get(f"{API}/portal/v/{token}/documents/{other_id}")
    assert resp.status_code == 404, resp.text


async def test_revoking_stops_the_link_on_the_next_click(ctx):
    client, _company, headers = ctx
    entity_id = await _entity(client, headers)
    user, link = await _invite(client, headers, entity_id, "priya@mango.example")
    token = _token(link)

    assert (await client.get(f"{API}/portal/v/{token}")).status_code == 200

    revoked = await client.post(
        f"{API}/secretarial/client-portal/users/{user['id']}/revoke", headers=headers
    )
    assert revoked.status_code == 200, revoked.text
    assert revoked.json()["is_active"] is False
    assert revoked.json()["revoked_at"]

    assert (await client.get(f"{API}/portal/v/{token}")).status_code == 403


async def test_re_inviting_replaces_the_old_link_rather_than_adding_one(ctx):
    """"Send me a new link" has to mean the old one stops working — that is what
    somebody who forwarded an email to the wrong address expects to be able to fix."""
    client, _company, headers = ctx
    entity_id = await _entity(client, headers)
    first_user, first_link = await _invite(client, headers, entity_id, "priya@mango.example")
    second_user, second_link = await _invite(client, headers, entity_id, "priya@mango.example")

    # Same person, not a second row.
    assert second_user["id"] == first_user["id"]
    assert first_link != second_link

    assert (await client.get(f"{API}/portal/v/{_token(second_link)}")).status_code == 200
    assert (await client.get(f"{API}/portal/v/{_token(first_link)}")).status_code == 403


async def test_a_visit_is_recorded(ctx):
    """A firm asked "did you send it?" can answer "you opened it on the 14th"."""
    from sqlalchemy import select

    from app.core.database import async_session_factory, set_company_context
    from app.models.secretarial import SecretarialPortalEvent

    client, company, headers = ctx
    entity_id = await _entity(client, headers)
    user, link = await _invite(client, headers, entity_id, "priya@mango.example")

    assert (await client.get(f"{API}/portal/v/{_token(link)}")).status_code == 200

    async with async_session_factory() as db:
        await set_company_context(db, company["id"])
        events = (
            await db.execute(
                select(SecretarialPortalEvent).where(SecretarialPortalEvent.event == "client_view")
            )
        ).scalars().all()
    assert events, "the visit should be on the evidence trail"

    listed = await client.get(
        f"{API}/secretarial/client-portal/users", params={"entity_id": entity_id}, headers=headers
    )
    assert listed.status_code == 200, listed.text
    row = next(u for u in listed.json() if u["id"] == user["id"])
    assert row["last_seen_at"] is not None


async def test_an_invalid_link_says_nothing_useful_to_a_guesser(ctx):
    client, _company, _headers = ctx
    resp = await client.get(f"{API}/portal/v/not-a-real-token")
    assert resp.status_code == 403, resp.text
    # Whether it never existed, expired or was revoked is not something to disclose.
    assert "revoked" not in resp.text.lower()
    assert "expired" not in resp.text.lower()
