"""Integration: client request lists and their upload link (workbench plan 2.5).

What is pinned down here:

* the client answers through a link of its own, which cannot read the client portal, and the
  client portal's read-only link cannot answer a list;
* nothing the client sends changes a record until the firm accepts it; accepting a document moves
  the file to the entity's records, accepting a figure writes the entity's financial figures;
* a reply sent back carries its reason to the client, who can answer again;
* a file is checked against its own first bytes, not only against what the browser says it is;
* a company whose books are kept here is asked for documents only, because its figures come from the
  ledger;
* closing a list, or sending a fresh link, stops the old link at once.
"""

import base64
import uuid
from datetime import date, timedelta

import pytest
import pytest_asyncio

from tests.integration.analytics_helpers import tenant_session
from tests.integration.test_secretarial_compliance import API, _entity

pytestmark = pytest.mark.asyncio

FY = "2025-26"
PDF = b"%PDF-1.4\n1 0 obj << >> endobj\ntrailer << >>\n%%EOF\n"


@pytest_asyncio.fixture(autouse=True)
async def _schema(ctx):  # noqa: ARG001
    return None


@pytest_asyncio.fixture(autouse=True)
async def store(monkeypatch):
    """Object storage in memory: the bytes the client sent, by key."""
    from app.services import storage

    objects: dict[str, bytes] = {}

    async def put_object(key: str, data: bytes, content_type: str) -> None:  # noqa: ARG001
        objects[key] = data

    monkeypatch.setattr(storage, "put_object", put_object)
    return objects


def _token(link: str) -> str:
    return link.rsplit("/", 1)[-1]


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode()


async def _create(client, headers, entity_id, **body):
    resp = await client.post(f"{API}/secretarial/client-requests", json={"entity_id": entity_id, **body}, headers=headers)
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _send(client, headers, request_id, email="finance@client.example", send_email=False):
    resp = await client.post(
        f"{API}/secretarial/client-requests/{request_id}/send",
        json={"recipient_email": email, "recipient_name": "Priya Sharma", "send_email": send_email},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def _by_label(items, label):
    return next(i for i in items if i["label"] == label)


async def _review(client, headers, request_id, item_id, action, **body):
    resp = await client.post(
        f"{API}/secretarial/client-requests/{request_id}/items/{item_id}/{action}", json=body, headers=headers
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


async def test_a_client_answers_the_list_and_accepted_replies_land_in_the_records(ctx, store):
    client, company, headers = ctx
    entity_id = await _entity(client, headers, name="Kestrel Foods Pvt Ltd", cin="U15400MH2020PTC111111")
    request = await _create(
        client, headers, entity_id, template="annual-filing", fy=FY, due_on=str(date.today() + timedelta(days=10))
    )
    assert request["status"] == "draft"
    assert request["title"].startswith("Papers and figures for the annual filing")
    kinds = [i["kind"] for i in request["items"]]
    assert kinds.count("document") == 3 and kinds.count("figure") == 6
    assert all(i["fy"] == FY for i in request["items"] if i["kind"] == "figure")
    assert request["progress"]["outstanding"] == 8  # deposits is not required

    sent = await _send(client, headers, request["id"])
    assert "/p/u/" in sent["link"]
    assert sent["request"]["status"] == "sent"
    token = _token(sent["link"])

    page = await client.get(f"{API}/portal/u/{token}")
    assert page.status_code == 200, page.text
    view = page.json()
    assert view["entity_name"] == "Kestrel Foods Pvt Ltd"
    assert view["firm_name"] == company["company_name"]
    items = {i["label"]: i for i in view["items"]}
    accounts = items["Audited financial statements, signed"]
    turnover = items["Turnover for the year"]
    profit = items["Net profit for the year"]
    # The client sees no internal fields.
    assert "landed_in" not in accounts and "attachment_id" not in accounts

    # A file is checked against its bytes.
    fake = await client.post(
        f"{API}/portal/u/{token}/items/{accounts['id']}/file",
        json={"file_name": "accounts.pdf", "content_type": "application/pdf", "content_base64": _b64(b"MZ\x90\x00binary")},
    )
    assert fake.status_code == 422 and "do not match" in fake.text
    wrong_end = await client.post(
        f"{API}/portal/u/{token}/items/{accounts['id']}/file",
        json={"file_name": "accounts.exe", "content_type": "application/pdf", "content_base64": _b64(PDF)},
    )
    assert wrong_end.status_code == 422
    # A figure item takes no file.
    on_figure = await client.post(
        f"{API}/portal/u/{token}/items/{turnover['id']}/file",
        json={"file_name": "a.pdf", "content_type": "application/pdf", "content_base64": _b64(PDF)},
    )
    assert on_figure.status_code == 422 and "figure" in on_figure.text

    sent_file = await client.post(
        f"{API}/portal/u/{token}/items/{accounts['id']}/file",
        json={"file_name": "Accounts FY25-26.pdf", "content_type": "application/pdf", "content_base64": _b64(PDF), "note": "Signed on 30 Aug"},
    )
    assert sent_file.status_code == 200, sent_file.text
    assert sent_file.json()["status"] == "received"
    assert list(store.values()) == [PDF]

    negative = await client.post(f"{API}/portal/u/{token}/items/{turnover['id']}/figure", json={"value": "-5"})
    assert negative.status_code == 422 and "cannot be negative" in negative.text
    ok = await client.post(f"{API}/portal/u/{token}/items/{turnover['id']}/figure", json={"value": "4,10,00,000"})
    assert ok.status_code == 200, ok.text
    assert float(ok.json()["response_value"]) == 41_000_000
    loss = await client.post(f"{API}/portal/u/{token}/items/{profit['id']}/figure", json={"value": "(25,000)"})
    assert float(loss.json()["response_value"]) == -25_000

    # Nothing has landed yet: the figures are still missing.
    facts = await client.get(f"{API}/secretarial/entities/{entity_id}/facts", params={"fy": FY}, headers=headers)
    assert facts.json()["turnover"] is None
    files = await client.get(f"{API}/secretarial/client-requests/files", params={"entity_id": entity_id}, headers=headers)
    assert files.json() == []

    detail = await client.get(f"{API}/secretarial/client-requests/{request['id']}", headers=headers)
    assert detail.json()["awaiting_review"] == 3
    assert _by_label(detail.json()["items"], "Audited financial statements, signed")["response_note"] == "Signed on 30 Aug"

    # Accept the document: the file moves to the entity's records.
    after = await _review(client, headers, request["id"], accounts["id"], "accept")
    landed = _by_label(after["items"], "Audited financial statements, signed")
    assert landed["status"] == "accepted"
    assert "Kestrel Foods Pvt Ltd's records, under financial statements" == landed["landed_in"]
    files = (await client.get(f"{API}/secretarial/client-requests/files", params={"entity_id": entity_id}, headers=headers)).json()
    assert [(f["file_name"], f["category"]) for f in files] == [("Accounts FY25-26.pdf", "financial_statements")]
    assert "From the client request" in files[0]["description"]

    # Accept the turnover: the entity's figures now carry it.
    after = await _review(client, headers, request["id"], turnover["id"], "accept")
    assert _by_label(after["items"], "Turnover for the year")["landed_in"] == "Financial figures 2025-26: turnover 4,10,00,000"
    facts = (await client.get(f"{API}/secretarial/entities/{entity_id}/facts", params={"fy": FY}, headers=headers)).json()
    assert facts["turnover"] == 41_000_000 and facts["source"] == "manual"

    # Send the loss back; the client sees why and answers again.
    await _review(client, headers, request["id"], profit["id"], "return", reason="This is the loss before tax; send the figure after tax.")
    back = {i["label"]: i for i in (await client.get(f"{API}/portal/u/{token}")).json()["items"]}
    assert back["Net profit for the year"]["status"] == "returned"
    assert back["Net profit for the year"]["review_note"].startswith("This is the loss before tax")
    again = await client.post(f"{API}/portal/u/{token}/items/{profit['id']}/figure", json={"value": "-30000"})
    assert again.json()["status"] == "received" and again.json()["review_note"] is None
    await _review(client, headers, request["id"], profit["id"], "accept")
    facts = (await client.get(f"{API}/secretarial/entities/{entity_id}/facts", params={"fy": FY}, headers=headers)).json()
    assert facts["net_profit"] == -30_000

    # A settled item cannot be answered again.
    late = await client.post(f"{API}/portal/u/{token}/items/{turnover['id']}/figure", json={"value": "1"})
    assert late.status_code == 422 and "already settled" in late.text

    # A note without an answer leaves the item open.
    deposits = items["Deposits accepted, outstanding at the year end"]
    noted = await client.post(f"{API}/portal/u/{token}/items/{deposits['id']}/note", json={"note": "We have never taken deposits."})
    assert noted.json()["status"] == "pending"
    waived = await _review(client, headers, request["id"], deposits["id"], "waive", reason="No deposits; confirmed by the client.")
    assert _by_label(waived["items"], "Deposits accepted, outstanding at the year end")["status"] == "waived"

    # An unanswered item can be taken off; an answered one cannot.
    auditor = items["Auditor's report, signed"]["id"]
    removed = await client.delete(f"{API}/secretarial/client-requests/{request['id']}/items/{auditor}", headers=headers)
    assert removed.status_code == 200
    refused = await client.delete(f"{API}/secretarial/client-requests/{request['id']}/items/{accounts['id']}", headers=headers)
    assert refused.status_code == 422

    closed = await client.post(f"{API}/secretarial/client-requests/{request['id']}/close", headers=headers)
    assert closed.json()["status"] == "closed"
    dead = await client.get(f"{API}/portal/u/{token}")
    assert dead.status_code == 403


async def test_the_upload_link_and_the_view_link_cannot_stand_in_for_each_other(ctx):
    client, _company, headers = ctx
    entity_id = await _entity(client, headers, name="Heron Traders Pvt Ltd", cin="U51100MH2021PTC222222")
    request = await _create(client, headers, entity_id, template="director-kyc")
    upload = _token((await _send(client, headers, request["id"]))["link"])
    invite = await client.post(
        f"{API}/secretarial/client-portal/users",
        json={"entity_id": entity_id, "email": "md@heron.example", "full_name": "Asha Rao"},
        headers=headers,
    )
    view = _token(invite.json()["link"])

    assert (await client.get(f"{API}/portal/v/{view}")).status_code == 200
    assert (await client.get(f"{API}/portal/u/{view}")).status_code == 403
    assert (await client.get(f"{API}/portal/v/{upload}")).status_code == 403

    # An item of another list is not reachable through this link.
    other = await _create(client, headers, entity_id, template="charge")
    stranger = other["items"][0]["id"]
    resp = await client.post(
        f"{API}/portal/u/{upload}/items/{stranger}/file",
        json={"file_name": "a.pdf", "content_type": "application/pdf", "content_base64": _b64(PDF)},
    )
    assert resp.status_code == 404


async def test_sending_again_stops_the_old_link_and_the_email_carries_the_new_one(ctx, monkeypatch):
    from app.services import email as email_service

    sent: list[tuple[list[str], str, str]] = []

    async def fake_send(to, subject, body, **_kw):
        sent.append((to, subject, body))
        return None

    monkeypatch.setattr(email_service, "send_email", fake_send)
    client, _company, headers = ctx
    entity_id = await _entity(client, headers, name="Osprey Labs Pvt Ltd", cin="U73100MH2022PTC333333")
    request = await _create(
        client, headers, entity_id, template="allotment", due_on=str(date.today() + timedelta(days=5))
    )
    first = await _send(client, headers, request["id"], send_email=True)
    assert first["email_status"] == "Sent"
    second = await _send(client, headers, request["id"], email="cfo@osprey.example", send_email=True)
    assert (await client.get(f"{API}/portal/u/{_token(first['link'])}")).status_code == 403
    assert (await client.get(f"{API}/portal/u/{_token(second['link'])}")).status_code == 200
    to, subject, body = sent[-1]
    assert to == ["cfo@osprey.example"]
    assert subject == "Osprey Labs Pvt Ltd: Papers for an allotment of shares"
    assert second["link"] in body and "Please answer by" in body


async def test_a_company_whose_books_are_here_is_asked_for_documents_only(ctx):
    client, company, headers = ctx
    entity_id = await _entity(client, headers, name="Linked Books Pvt Ltd", cin="U74999MH2023PTC444444")
    async with tenant_session(company["id"]) as db:
        from app.models.secretarial import SecretarialEntity

        entity = await db.get(SecretarialEntity, uuid.UUID(entity_id))
        entity.linked_company_id = uuid.UUID(company["id"])
        await db.commit()

    request = await _create(client, headers, entity_id, template="annual-filing", fy=FY)
    assert {i["kind"] for i in request["items"]} == {"document"}
    assert len(request["items"]) == 3
    refused = await client.post(
        f"{API}/secretarial/client-requests/{request['id']}/items",
        json={"kind": "figure", "label": "Turnover", "fact_field": "turnover"},
        headers=headers,
    )
    assert refused.status_code == 422 and "ledger" in refused.text


async def test_a_list_needs_items_and_a_year_for_its_figures(ctx):
    client, _company, headers = ctx
    entity_id = await _entity(client, headers, name="Plover Pvt Ltd", cin="U74999MH2023PTC555555")
    empty = await client.post(f"{API}/secretarial/client-requests", json={"entity_id": entity_id, "title": "Nothing"}, headers=headers)
    assert empty.status_code == 422
    no_year = await client.post(
        f"{API}/secretarial/client-requests",
        json={"entity_id": entity_id, "title": "Turnover", "items": [{"kind": "figure", "label": "Turnover", "fact_field": "turnover"}]},
        headers=headers,
    )
    assert no_year.status_code == 422 and "financial year" in no_year.text
    bad_field = await client.post(
        f"{API}/secretarial/client-requests",
        json={"entity_id": entity_id, "title": "x", "fy": FY, "items": [{"kind": "figure", "label": "Staff", "fact_field": "employees"}]},
        headers=headers,
    )
    assert bad_field.status_code == 422
    listed = await client.get(f"{API}/secretarial/client-requests", params={"entity_id": entity_id}, headers=headers)
    assert listed.json() == []
