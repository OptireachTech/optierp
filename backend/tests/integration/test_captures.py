"""Integration: document capture and visiting cards, and the business contacts list.

The two real readers are replaced by a scripted one (the real Clairic request/response mapping is
covered in tests/unit/test_capture_extraction.py); everything else runs for real: object storage,
the background job, row-level security, the invoice create services and idempotency.
"""

import base64
import io
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import func, select

from app.models.attachments import Attachment
from app.models.capture import BusinessContact
from app.models.selling import Contact, Customer
from app.services.capture import background
from app.services.capture import extractors as ex
from tests.integration.analytics_helpers import API, customer, supplier, tenant_session

pytestmark = pytest.mark.asyncio


def _png(tag: int = 0) -> str:
    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (60 + tag, 40), "white").save(out, format="PNG")
    return base64.b64encode(out.getvalue()).decode()


class Script:
    """What the fake reader returns next (or raises)."""

    result: ex.Extraction | None = None
    error: str | None = None


class FakeReader:
    name = "clairic"

    def available(self, settings):
        return None

    async def extract(self, doc, schema, **kw):
        if Script.error:
            raise ex.ExtractionFailed(Script.error)
        return Script.result


@pytest_asyncio.fixture(autouse=True)
async def _reader(monkeypatch):
    from app.services import storage

    try:
        await storage.ensure_bucket()
    except Exception:  # noqa: BLE001
        pytest.skip("Object storage not reachable — see docker compose up minio")
    Script.result, Script.error = None, None
    monkeypatch.setitem(ex.EXTRACTORS, "clairic", FakeReader())
    yield
    await background.drain()


def card(name="Asha Rao", company="Acme Works Pvt Ltd", mobile="+91 98765 43210", email="asha@acme.in", conf=0.95, **extra):
    fields = {"name": name, "designation": "Director", "company": company, "mobile": mobile, "phone": None,
              "email": email, "website": "acme.in", "address": "12 MG Road, Pune 411001", **extra}
    return ex.Extraction({k: ex.FieldResult(v, conf if k != "email" else 0.5) for k, v in fields.items()}, [], "clairic", "clairic-27b")


def bill(party="Shree Traders", gstin=None, no="B-100", total="1180", subtotal="1000", **extra):
    f = {"party_name": party, "party_gstin": gstin, "document_no": no, "document_date": "2026-12-01", "subtotal": subtotal,
         "cgst": "90", "sgst": "90", "igst": None, "grand_total": total, "irn": None, "place_of_supply": None, **extra}
    lines = [{"description": "Cement 50kg", "item_code": None, "hsn_sac_code": "2523", "qty": "10", "uom": None,
              "rate": "100", "amount": "1000", "confidence": 0.9}]
    return ex.Extraction({k: ex.FieldResult(v, 0.9) for k, v in f.items()}, lines, "clairic", "clairic-27b")


async def upload(client, headers, kind, tag=0, **kw):
    r = await client.post(f"{API}/captures", json={"kind": kind, "file_name": "scan.png", "content_type": "image/png",
                                                  "content_base64": _png(tag)}, headers=headers, **kw)
    assert r.status_code == 201, r.text
    await background.drain()
    return await get(client, headers, r.json()["id"])


async def get(client, headers, cid):
    r = await client.get(f"{API}/captures/{cid}", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


async def count(model, company_id, *where):
    async with tenant_session(company_id) as db:
        return await db.scalar(select(func.count()).select_from(model).where(*where))


# ------------------------------------------------------------------------------ cards


async def test_upload_returns_at_once_and_reading_happens_in_the_background(ctx):
    client, company, headers = ctx
    Script.result = card()
    r = await client.post(f"{API}/captures", json={"kind": "card", "file_name": "c.png", "content_type": "image/png",
                                                   "content_base64": _png()}, headers=headers)
    assert r.status_code == 201 and r.json()["status"] in ("uploaded", "processing")
    assert r.json()["fields"] == {} or r.json()["status"] != "uploaded"
    await background.drain()
    cap = await get(client, headers, r.json()["id"])
    assert cap["status"] == "ready" and cap["provider"] == "clairic"
    assert cap["fields"]["name"]["value"] == "Asha Rao" and cap["fields"]["name"]["confidence"] == 0.95
    assert cap["uncertain_fields"] == ["email"]  # 0.5 < the 0.8 threshold
    review = cap["review"]
    assert [o["save_as"] for o in review["save_options"]] == ["customer_contact", "supplier_contact", "lead", "business_contact"]
    assert review["default_save_as"] == "lead" and review["create_party_name"] == "Acme Works Pvt Ltd"
    # nothing is saved until the person confirms
    assert await count(BusinessContact, company["id"]) == 0
    inbox = (await client.get(f"{API}/captures", params={"status": "ready"}, headers=headers)).json()
    assert inbox["total"] == 1 and inbox["items"][0]["summary"] == "Asha Rao · Acme Works Pvt Ltd"
    # the stored image can be opened
    img = await client.get(f"{API}/captures/{cap['id']}/image", headers=headers)
    assert img.status_code == 200 and img.json()["url"].startswith("http")


async def test_both_sides_of_a_card_are_one_capture_with_two_stored_pages(ctx):
    client, company, headers = ctx
    Script.result = card()
    r = await client.post(f"{API}/captures", json={
        "kind": "card", "file_name": "front.png", "content_type": "image/png", "content_base64": _png(1),
        "extra_pages": [{"file_name": "back.png", "content_type": "image/png", "content_base64": _png(2)}],
    }, headers=headers)
    assert r.status_code == 201 and r.json()["page_count"] == 2
    await background.drain()
    cap = await get(client, headers, r.json()["id"])
    assert cap["status"] == "ready" and cap["page_count"] == 2
    for page in (0, 1):
        img = await client.get(f"{API}/captures/{cap['id']}/image", params={"page": page}, headers=headers)
        assert img.status_code == 200
    assert (await client.get(f"{API}/captures/{cap['id']}/image", params={"page": 2}, headers=headers)).status_code == 404
    bad = await client.post(f"{API}/captures", json={
        "kind": "card", "file_name": "front.png", "content_type": "image/png", "content_base64": _png(3),
        "extra_pages": [{"file_name": "x.txt", "content_type": "text/plain", "content_base64": base64.b64encode(b"hi").decode()}],
    }, headers=headers)
    assert bad.status_code == 422
    # saving the card moves both pages to the contact
    saved = await client.post(f"{API}/captures/{cap['id']}/save-contact", json={"save_as": "lead"},
                              headers={**headers, "Idempotency-Key": str(uuid.uuid4())})
    assert saved.status_code == 200, saved.text
    async with tenant_session(company["id"]) as db:
        rows = (await db.execute(select(Attachment.reference_doctype).where(
            Attachment.reference_id == uuid.UUID(saved.json()["contact_id"])))).scalars().all()
    assert len(rows) == 2


async def test_unsupported_file_and_empty_upload_are_refused(ctx):
    client, _, headers = ctx
    r = await client.post(f"{API}/captures", json={"kind": "card", "file_name": "a.txt", "content_type": "text/plain",
                                                   "content_base64": base64.b64encode(b"hello").decode()}, headers=headers)
    assert r.status_code == 422
    r = await client.post(f"{API}/captures", json={"kind": "passport", "file_name": "a.png", "content_base64": _png()}, headers=headers)
    assert r.status_code == 422


async def test_review_carries_duplicate_hints_and_party_candidates(ctx):
    client, company, headers = ctx
    cust = await customer(client, headers, "Acme Works Private Limited")
    async with tenant_session(company["id"]) as db:
        db.add(Contact(company_id=uuid.UUID(company["id"]), first_name="Asha", last_name="Rao", mobile_no="098765 43210",
                       customer_id=uuid.UUID(cust["id"])))
        db.add(BusinessContact(company_id=uuid.UUID(company["id"]), name="A. Rao", kind="lead", email="ASHA@acme.in",
                               email_key="asha@acme.in"))
        await db.commit()
    Script.result = card()
    cap = await upload(client, headers, "card")
    dups = {d["kind"]: d for d in cap["review"]["duplicates"]}
    assert dups["contact"]["matched_on"] == ["mobile"] and dups["contact"]["party_id"] == cust["id"]
    assert dups["contact"]["suggested_save_as"] == "customer_contact"
    assert dups["business_contact"]["matched_on"] == ["email"]
    assert cap["review"]["party_candidates"][0]["id"] == cust["id"]
    assert cap["review"]["default_save_as"] == "customer_contact"


async def test_save_as_lead_links_the_image_and_cannot_be_saved_twice(ctx):
    client, company, headers = ctx
    Script.result = card()
    cap = await upload(client, headers, "card")
    key = {"Idempotency-Key": f"card-{uuid.uuid4()}"}
    r = await client.post(f"{API}/captures/{cap['id']}/save-contact", json={"save_as": "lead"}, headers={**headers, **key})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["contact_doctype"] == "Business Contact" and out["capture"]["status"] == "approved"
    again = await client.post(f"{API}/captures/{cap['id']}/save-contact", json={"save_as": "lead"}, headers={**headers, **key})
    assert again.headers["idempotent-replayed"] == "true" and again.json()["contact_id"] == out["contact_id"]
    other = await client.post(f"{API}/captures/{cap['id']}/save-contact", json={"save_as": "lead"}, headers=headers)
    assert other.status_code == 409
    row = (await client.get(f"{API}/business-contacts/{out['contact_id']}", headers=headers)).json()
    assert row["kind"] == "lead" and row["source"] == "card" and row["website"] == "acme.in" and row["capture_id"] == cap["id"]
    assert await count(BusinessContact, company["id"]) == 1
    atts = (await client.get(f"{API}/attachments", params={"reference_doctype": "Business Contact",
                                                           "reference_id": out["contact_id"]}, headers=headers)).json()
    assert atts["total"] == 1
    locked = await client.patch(f"{API}/captures/{cap['id']}", json={"fields": {"name": "X"}}, headers=headers)
    assert locked.status_code == 409


async def test_save_as_customer_contact_creating_the_company_then_a_duplicate_is_refused(ctx):
    client, company, headers = ctx
    Script.result = card()
    cap = await upload(client, headers, "card")
    r = await client.post(f"{API}/captures/{cap['id']}/save-contact",
                          json={"save_as": "customer_contact", "create_party": True}, headers=headers)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["party_created"] and out["not_saved"] == ["website", "address"]
    async with tenant_session(company["id"]) as db:
        c = await db.get(Contact, uuid.UUID(out["contact_id"]))
        assert (c.first_name, c.last_name, c.mobile_no, c.customer_id) == ("Asha", "Rao", "+91 98765 43210", uuid.UUID(out["party_id"]))
        assert (await db.get(Customer, uuid.UUID(out["party_id"]))).customer_name == "Acme Works Pvt Ltd"

    # same person on a second card: 409 with the match; "add to existing" fills blanks only
    Script.result = card(name="Asha R", mobile="9876543210", email=None, designation=None)
    Script.result.fields["phone"] = ex.FieldResult("020 5555 1234", 0.9)
    cap2 = await upload(client, headers, "card", tag=1)
    body = {"save_as": "customer_contact", "customer_id": out["party_id"]}
    dup = await client.post(f"{API}/captures/{cap2['id']}/save-contact", json=body, headers=headers)
    assert dup.status_code == 409 and dup.json()["code"] == "ERR_DUPLICATE_CONTACT"
    assert dup.json()["duplicates"][0]["id"] == out["contact_id"]
    add = await client.post(f"{API}/captures/{cap2['id']}/save-contact",
                            json={**body, "existing_contact_id": out["contact_id"]}, headers=headers)
    assert add.status_code == 200 and add.json()["updated_existing"]
    async with tenant_session(company["id"]) as db:
        c = await db.get(Contact, uuid.UUID(out["contact_id"]))
        assert c.phone == "020 5555 1234" and c.first_name == "Asha"  # blank filled, name untouched
        assert await db.scalar(select(func.count()).select_from(Contact)) == 1


async def test_a_party_must_be_chosen_for_a_party_contact(ctx):
    client, _, headers = ctx
    Script.result = card()
    cap = await upload(client, headers, "card")
    r = await client.post(f"{API}/captures/{cap['id']}/save-contact", json={"save_as": "supplier_contact"}, headers=headers)
    assert r.status_code == 422 and r.json()["code"] == "ERR_PARTY_REQUIRED"
    assert (await get(client, headers, cap["id"]))["status"] == "ready"


async def test_failed_reading_stays_in_the_inbox_and_can_be_typed_in_or_retried(ctx):
    client, company, headers = ctx
    Script.error = "Clairic timed out."
    cap = await upload(client, headers, "card")
    assert cap["status"] == "failed" and "timed out" in cap["error"]
    assert [a["provider"] for a in cap["attempts"]] == ["clairic", "openai"] and cap["attempts"][1]["skipped"]
    assert (await client.get(f"{API}/captures", params={"status": "failed"}, headers=headers)).json()["total"] == 1

    # manual entry
    p = await client.patch(f"{API}/captures/{cap['id']}", json={"fields": {"name": "Vikram Shah", "mobile": "99887 76655"}}, headers=headers)
    assert p.status_code == 200 and p.json()["status"] == "ready"
    assert p.json()["fields"]["name"] == {"value": "Vikram Shah", "confidence": 1.0, "uncertain": False, "edited": True, "extracted_value": None}
    bad = await client.patch(f"{API}/captures/{cap['id']}", json={"fields": {"colour": "red"}}, headers=headers)
    assert bad.status_code == 422
    # edits are not thrown away by a retry
    assert (await client.post(f"{API}/captures/{cap['id']}/retry", headers=headers)).status_code == 409

    # a different capture: retry after the reader recovers
    cap2 = await upload(client, headers, "card", tag=2)
    assert cap2["status"] == "failed"
    Script.error, Script.result = None, card(name="Meera Iyer")
    r = await client.post(f"{API}/captures/{cap2['id']}/retry", headers=headers)
    assert r.status_code == 200 and r.json()["status"] in ("uploaded", "processing")
    await background.drain()
    assert (await get(client, headers, cap2["id"]))["fields"]["name"]["value"] == "Meera Iyer"


async def test_editing_a_field_keeps_what_the_reader_saw(ctx):
    client, _, headers = ctx
    Script.result = card(name="Asha Roa")
    cap = await upload(client, headers, "card")
    p = (await client.patch(f"{API}/captures/{cap['id']}", json={"fields": {"name": "Asha Rao"}}, headers=headers)).json()
    assert p["fields"]["name"]["value"] == "Asha Rao" and p["fields"]["name"]["extracted_value"] == "Asha Roa"
    v = (await client.post(f"{API}/captures/{cap['id']}/validate", headers=headers)).json()
    assert v["ok"] and v["checks"][0]["key"] == "name"
    rej = await client.post(f"{API}/captures/{cap['id']}/reject", headers=headers)
    assert rej.json()["status"] == "rejected"


# ------------------------------------------------------------------------------ invoices


async def test_bill_is_matched_validated_and_approved_into_a_draft_once(ctx):
    client, company, headers = ctx
    gstin = "27AAPFU0939F1ZV"
    sup = await supplier(client, headers, "Shree Traders Pvt Ltd", tax_id=gstin)
    Script.result = bill(party="SHREE TRADERS", gstin=gstin)
    cap = await upload(client, headers, "purchase_invoice")
    assert cap["status"] == "ready" and cap["review"]["party_id"] == sup["id"]  # matched on GSTIN
    assert cap["lines"][0]["description"] == "Cement 50kg" and cap["lines"][0]["matched_item_code"] is None

    v = (await client.post(f"{API}/captures/{cap['id']}/validate", headers=headers)).json()
    status = {c["key"]: c["status"] for c in v["checks"]}
    assert v["ok"] and status["party_match"] == "pass" and status["gstin_valid"] == "pass"
    assert status["lines_total"] == "pass" and status["grand_total"] == "pass" and status["duplicate_bill"] == "pass"

    key = {"Idempotency-Key": f"bill-{uuid.uuid4()}"}
    r = await client.post(f"{API}/captures/{cap['id']}/approve", json={}, headers={**headers, **key})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["document_doctype"] == "Purchase Invoice" and out["capture"]["status"] == "approved"
    inv = (await client.get(f"{API}/purchase-invoices/{out['document_id']}", headers=headers)).json()
    assert inv["docstatus"] == 0 and inv["bill_no"] == "B-100" and inv["supplier_id"] == sup["id"]
    assert len(inv["items"]) == 1 and inv["items"][0]["qty"] in ("10", "10.000000")
    again = await client.post(f"{API}/captures/{cap['id']}/approve", json={}, headers={**headers, **key})
    assert again.headers["idempotent-replayed"] == "true" and again.json()["document_id"] == out["document_id"]
    assert (await client.post(f"{API}/captures/{cap['id']}/approve", json={}, headers=headers)).status_code == 409
    atts = (await client.get(f"{API}/attachments", params={"reference_doctype": "Purchase Invoice",
                                                           "reference_id": out["document_id"]}, headers=headers)).json()
    assert atts["total"] == 1  # the scan opens from the invoice

    # the same bill again is a duplicate and blocks approval
    Script.result = bill(party="Shree Traders Pvt Ltd", gstin=gstin)
    cap2 = await upload(client, headers, "purchase_invoice", tag=3)
    v2 = (await client.post(f"{API}/captures/{cap2['id']}/validate", headers=headers)).json()
    assert not v2["ok"] and any(c["key"] == "duplicate_bill" and c["status"] == "fail" for c in v2["checks"])
    blocked = await client.post(f"{API}/captures/{cap2['id']}/approve", json={}, headers=headers)
    assert blocked.status_code == 422 and blocked.json()["code"] == "ERR_CAPTURE_INVALID"


async def test_bill_without_a_known_party_needs_a_choice_and_can_create_it(ctx):
    client, _, headers = ctx
    Script.result = bill(party="Brand New Vendor", gstin="27AAPFU0939F1ZV", no="N-1")
    cap = await upload(client, headers, "purchase_invoice")
    assert cap["review"]["party_id"] is None
    no_party = await client.post(f"{API}/captures/{cap['id']}/approve", json={}, headers=headers)
    assert no_party.status_code == 422 and "supplier" in no_party.json()["detail"]
    r = await client.post(f"{API}/captures/{cap['id']}/approve", json={"create_party": True}, headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["party_created"]
    sups = (await client.get(f"{API}/suppliers", headers=headers)).json()
    assert any(s["supplier_name"] == "Brand New Vendor" and s["tax_id"] == "27AAPFU0939F1ZV" for s in sups["items"])


async def test_totals_that_do_not_add_up_warn_but_do_not_block(ctx):
    client, _, headers = ctx
    sup = await supplier(client, headers, "Odd Totals Co", tax_id="27AAPFU0939F1ZV")
    Script.result = bill(party="Odd Totals Co", gstin="27AAPFU0939F1ZV", total="1500", no="T-1")
    cap = await upload(client, headers, "purchase_invoice")
    v = (await client.post(f"{API}/captures/{cap['id']}/validate", headers=headers)).json()
    totals = next(c for c in v["checks"] if c["key"] == "grand_total")
    assert v["ok"] and totals["status"] == "warn" and "1,500.00" in totals["message"]
    r = await client.post(f"{API}/captures/{cap['id']}/approve", json={"party_id": sup["id"]}, headers=headers)
    assert r.status_code == 200 and r.json()["warnings"]  # draft total differs from the printed one


async def test_invalid_gstin_is_flagged_and_lines_can_be_replaced(ctx):
    client, _, headers = ctx
    Script.result = bill(party="X", gstin="27AAPFU0939F1ZZ")
    cap = await upload(client, headers, "sales_invoice")
    assert cap["review"]["party_type"] == "customer"
    p = await client.patch(f"{API}/captures/{cap['id']}", json={"lines": [{"description": "Pump", "qty": 2, "rate": 500}]}, headers=headers)
    assert p.status_code == 200 and p.json()["lines"][0]["qty"] == "2" and p.json()["lines"][0]["edited"]
    v = (await client.post(f"{API}/captures/{cap['id']}/validate", headers=headers)).json()
    assert any(c["key"] == "gstin_valid" and c["status"] == "warn" for c in v["checks"])
    cust = await customer(client, headers, "X Customer")
    r = await client.post(f"{API}/captures/{cap['id']}/approve", json={"party_id": cust["id"]}, headers=headers)
    assert r.status_code == 200 and r.json()["document_doctype"] == "Sales Invoice"


# ------------------------------------------------------------------------------ contacts list


async def test_business_contacts_crud_search_and_phone_email_dedupe(ctx):
    client, company, headers = ctx
    mk = lambda **kw: client.post(f"{API}/business-contacts", json={"name": "Ravi Kumar", **kw}, headers=headers)  # noqa: E731
    first = await mk(mobile="+91 99001 12233", email="ravi@x.in", company_name="Kumar Steels", kind="lead")
    assert first.status_code == 201, first.text
    dup = await mk(mobile="099001-12233")
    assert dup.status_code == 409 and dup.json()["duplicates"][0]["matched_on"] == ["mobile"]
    assert (await mk(email="RAVI@x.in")).status_code == 409
    assert (await mk(mobile="099001-12233", allow_duplicate=True)).status_code == 201

    other = (await mk(name="Sunita Das", mobile="90000 00001")).json()
    hits = (await client.get(f"{API}/business-contacts", params={"q": "99001 12233"}, headers=headers)).json()
    assert hits["total"] == 2 and {h["name"] for h in hits["items"]} == {"Ravi Kumar"}
    assert (await client.get(f"{API}/business-contacts", params={"q": "steels"}, headers=headers)).json()["total"] == 1
    assert (await client.get(f"{API}/business-contacts", params={"kind": "lead"}, headers=headers)).json()["total"] == 1
    page = (await client.get(f"{API}/business-contacts", params={"page_size": 1, "page": 2}, headers=headers)).json()
    assert page["total"] == 3 and len(page["items"]) == 1

    # changing someone's number to one already taken is a duplicate; the person themselves is not
    clash = await client.patch(f"{API}/business-contacts/{other['id']}", json={"mobile": "9900112233"}, headers=headers)
    assert clash.status_code == 409
    ok = await client.patch(f"{API}/business-contacts/{other['id']}", json={"designation": "Buyer", "kind": "lead"}, headers=headers)
    assert ok.status_code == 200 and ok.json()["designation"] == "Buyer"
    assert (await client.patch(f"{API}/business-contacts/{other['id']}", json={"mobile": "90000 00001"}, headers=headers)).status_code == 200

    cust = await customer(client, headers, "Party Co")
    async with tenant_session(company["id"]) as db:
        db.add(Contact(company_id=uuid.UUID(company["id"]), first_name="Priya", last_name="Nair", customer_id=uuid.UUID(cust["id"])))
        await db.commit()
    allc = (await client.get(f"{API}/business-contacts", params={"include_party_contacts": True}, headers=headers)).json()
    assert {i["source"] for i in allc["items"]} == {"business", "customer"} and allc["total"] == 4
    priya = next(i for i in allc["items"] if i["name"] == "Priya Nair")
    assert priya["company_name"] == "Party Co" and priya["party_id"] == cust["id"]

    assert (await client.delete(f"{API}/business-contacts/{other['id']}", headers=headers)).status_code == 200
    assert (await client.get(f"{API}/business-contacts/{other['id']}", headers=headers)).status_code == 404


async def test_a_user_without_capture_rights_is_refused(ctx):
    client, company, headers = ctx
    from app.core.security import hash_password
    from app.models.core import Role, User, UserRole
    from tests.integration.conftest import PW

    async with tenant_session(company["id"]) as db:
        db.add(Role(name="Plain Reader"))
        u = User(email="plain@test.io", first_name="Plain", hashed_password=hash_password(PW))
        db.add(u)
        await db.flush()
        db.add(UserRole(user_id=u.id, role="Plain Reader", company_id=uuid.UUID(company["id"])))
        await db.commit()
    login = await client.post(f"{API}/auth/login", json={"email": "plain@test.io", "password": PW})
    h = {"Authorization": f"Bearer {login.json()['access_token']}"}
    assert (await client.get(f"{API}/captures", headers=h)).status_code == 403
    assert (await client.get(f"{API}/business-contacts", headers=h)).status_code == 403
    assert (await client.post(f"{API}/captures", json={"kind": "card", "file_name": "a.png", "content_base64": _png()}, headers=h)).status_code == 403
    _ = Attachment


# ------------------------------------------------------------------------------ switches, limits, retention


async def test_a_company_can_switch_capture_off_and_cap_its_month(ctx, monkeypatch):
    from app.core.config import get_settings

    client, _, headers = ctx
    Script.result = card()
    body = {"kind": "card", "file_name": "c.png", "content_type": "image/png", "content_base64": _png()}
    off = await client.put(f"{API}/settings/module-flags", json={"document_capture": False}, headers=headers)
    assert off.status_code == 200 and off.json()["document_capture"] is False
    refused = await client.post(f"{API}/captures", json=body, headers=headers)
    assert refused.status_code == 403 and "switched off" in refused.json()["detail"]
    await client.put(f"{API}/settings/module-flags", json={"document_capture": True}, headers=headers)

    monkeypatch.setattr(get_settings(), "capture_monthly_limit", 2)
    for tag in (1, 2):
        ok = await client.post(f"{API}/captures", json={**body, "content_base64": _png(tag)}, headers=headers)
        assert ok.status_code == 201
    over = await client.post(f"{API}/captures", json={**body, "content_base64": _png(3)}, headers=headers)
    assert over.status_code == 429 and "this month" in over.json()["detail"]


async def test_an_interrupted_approval_is_finished_not_repeated(ctx):
    client, company, headers = ctx
    sup = await supplier(client, headers, "Recover Traders", tax_id="27AAPFU0939F1ZV")
    Script.result = bill(party="Recover Traders", gstin="27AAPFU0939F1ZV", no="R-1")
    cap = await upload(client, headers, "purchase_invoice")
    first = await client.post(f"{API}/captures/{cap['id']}/approve", json={}, headers=headers)
    assert first.status_code == 200, first.text
    doc_id = first.json()["document_id"]
    # What a crash after the draft was committed, but before the capture was marked, leaves behind.
    from app.models.capture import DocumentCapture

    async with tenant_session(company["id"]) as db:
        row = await db.get(DocumentCapture, uuid.UUID(cap["id"]))
        row.status, row.target_doctype, row.target_id, row.approved_at = "ready", None, None, None
        await db.commit()
    again = await client.post(f"{API}/captures/{cap['id']}/approve", json={}, headers=headers)
    assert again.status_code == 200, again.text
    assert again.json()["document_id"] == doc_id and again.json()["capture"]["status"] == "approved"
    invoices = (await client.get(f"{API}/purchase-invoices", params={"page_size": 100}, headers=headers)).json()
    assert sum(1 for i in invoices["items"] if i.get("supplier_name") == sup["supplier_name"]) == 1


async def test_unsaved_captures_lose_their_images_after_the_retention_period(ctx, monkeypatch):
    from datetime import datetime, timedelta, timezone

    from app.core.config import get_settings
    from app.models.capture import DocumentCapture
    from app.services.capture import retention

    client, company, headers = ctx
    Script.result = card()
    stale = await upload(client, headers, "card", tag=1)
    saved = await upload(client, headers, "card", tag=2)
    kept = await client.post(f"{API}/captures/{saved['id']}/save-contact", json={"save_as": "lead"},
                             headers={**headers, "Idempotency-Key": str(uuid.uuid4())})
    assert kept.status_code == 200, kept.text
    fresh = await upload(client, headers, "card", tag=3)
    async with tenant_session(company["id"]) as db:
        for cid in (stale["id"], saved["id"]):
            (await db.get(DocumentCapture, uuid.UUID(cid))).creation = datetime.now(timezone.utc) - timedelta(days=40)
        await db.commit()
    settings = get_settings()
    monkeypatch.setattr(settings, "capture_unsaved_retention_days", 0)
    assert await retention.purge_unsaved_captures(settings=settings) == 0  # off by default
    monkeypatch.setattr(settings, "capture_unsaved_retention_days", 30)
    assert await retention.purge_unsaved_captures(settings=settings) == 1
    gone = await get(client, headers, stale["id"])
    assert gone["status"] == "rejected" and gone["fields"] == {} and gone["attachment_id"] is None
    assert (await client.get(f"{API}/captures/{stale['id']}/image", headers=headers)).status_code == 404
    assert (await get(client, headers, saved["id"]))["status"] == "approved"  # saved: untouched
    assert (await get(client, headers, fresh["id"]))["status"] == "ready"  # recent: untouched
