"""Document capture: Clairic request/response mapping, the fallback chain, image and PDF preparation.

No database or network: the Cloudflare call is replaced, and the fake readers stand in for the two
real extractors.
"""

import base64
import io
import uuid
from datetime import date

import pytest

from app.core.config import get_settings
from app.services import ai_gateway
from app.services.business_contacts import email_key, phone_key
from app.services.capture import extractors as ex
from app.services.capture.images import prepare_pages, shrink_image
from app.services.capture.schemas import CARD, PURCHASE_INVOICE

CTX = ex.CallContext(uuid.uuid4(), uuid.uuid4(), uuid.uuid4())
REF = date(2026, 12, 23)


def _png(size=(40, 30)) -> bytes:
    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", size, "white").save(out, format="PNG")
    return out.getvalue()


# --- Clairic request / response ---------------------------------------------------------------


def test_clairic_fields_are_built_from_the_schema():
    fields = ex.clairic_fields(CARD)
    assert set(fields) == {"name", "designation", "company", "mobile", "phone", "email", "website", "address"}
    assert all(f["type"] == "text" for f in fields.values())
    inv = ex.clairic_fields(PURCHASE_INVOICE)
    assert inv["document_date"]["type"] == "date" and inv["grand_total"]["decimals"] == 2
    assert inv["lines"]["type"] == "list" and inv["lines"]["items"]["type"] == "object"
    assert "pattern" in inv["party_gstin"]


def test_parse_clairic_keeps_confidence_and_row_confidences():
    data = {"model": "clairic-27b", "usage": {"input_tokens": 900, "passes": 3}, "truncated": False, "answers": {
        "party_name": {"type": "text", "value": "Shree Traders", "confidence": 0.97, "p_null": 0.01},
        "document_date": {"type": "date", "value": "2026-12-01", "confidence": 0.9},
        "grand_total": {"type": "number", "value": 1180, "confidence": 0.99},
        "irn": {"type": "text", "value": None, "guess": "abc", "confidence": 0.2},
        "lines": {"type": "list", "value": [
            {"description": "Cement 50kg", "qty": 10, "rate": 100, "amount": 1000, "hsn_sac_code": "2523"},
            {"description": None, "item_code": None}], "confidences": [0.8, 0.1]},
    }}
    got = ex.parse_clairic(data, PURCHASE_INVOICE)
    assert got.fields["party_name"].value == "Shree Traders" and got.fields["party_name"].confidence == 0.97
    assert got.fields["grand_total"].value == "1180"
    assert got.fields["irn"].value is None
    assert len(got.lines) == 1 and got.lines[0]["confidence"] == 0.8 and got.lines[0]["qty"] == "10"
    assert got.usage["passes"] == 3


@pytest.mark.asyncio
async def test_clairic_extractor_sends_images_reference_date_and_pdfs(monkeypatch):
    seen = []

    async def fake_run(body, settings):
        seen.append(body)
        return {"model": "clairic-27b", "answers": {"name": {"type": "text", "value": "Asha Rao", "confidence": 0.95}}}

    cfg = get_settings().model_copy(update={"clairic_account_id": "acc", "clairic_api_token": "tok", "clairic_vendor_approved": True})
    monkeypatch.setattr(ai_gateway, "clairic_run", fake_run)
    extractor = ex.ClairicExtractor()
    assert extractor.available(cfg) is None
    out = await extractor.extract(ex.Document(_png(), "image/png", "c.png"), CARD, reference_date=REF, settings=cfg, ctx=CTX)
    assert out.fields["name"].value == "Asha Rao" and out.provider == "clairic"
    body = seen[0]
    assert body["reference_date"] == "2026-12-23" and "documents" not in body
    assert body["images"][0]["content_type"] == "image/png" and base64.b64decode(body["images"][0]["base64"])
    assert body["fields"]["email"]["pattern"]


@pytest.mark.asyncio
async def test_both_sides_of_a_card_go_in_one_request_and_fill_each_others_blanks(monkeypatch):
    seen = []

    async def fake_run(body, settings):
        seen.append(body)
        # One reader pass over both photos: the answer is for the whole card.
        return {"model": "clairic-27b", "answers": {
            "name": {"type": "text", "value": "Asha Rao", "confidence": 0.97},
            "address": {"type": "text", "value": "12 MG Road, Pune", "confidence": 0.9}}}

    cfg = get_settings().model_copy(update={"clairic_account_id": "acc", "clairic_api_token": "tok", "clairic_vendor_approved": True})
    monkeypatch.setattr(ai_gateway, "clairic_run", fake_run)
    front = ex.Document(_png(), "image/png", "front.png", extra=[ex.Document(_png(), "image/png", "back.png")])
    out = await ex.ClairicExtractor().extract(front, CARD, reference_date=REF, settings=cfg, ctx=CTX)
    assert len(seen) == 1 and len(seen[0]["images"]) == 2
    assert out.fields["address"].value == "12 MG Road, Pune"


def test_photos_batch_up_to_the_cap_and_a_pdf_stands_alone():
    class P:
        def __init__(self, pdf=False):
            self.is_pdf = pdf

    pages = [P(), P(), P(), P(), P(), P(True), P()]
    sizes = [len(b) for b in ex.request_batches(pages, 4)]
    assert sizes == [4, 1, 1, 1]


@pytest.mark.asyncio
async def test_openai_reader_reads_each_file_and_merges(monkeypatch):
    calls = []

    async def one(self, doc, schema, **kw):
        calls.append(doc.file_name)
        value = "Asha Rao" if doc.file_name == "front.png" else None
        address = None if doc.file_name == "front.png" else "12 MG Road"
        return ex.Extraction({"name": ex.FieldResult(value, 0.9), "address": ex.FieldResult(address, 0.8)}, [], "openai")

    monkeypatch.setattr(ex.OpenAIVisionExtractor, "_extract_one", one)
    doc = ex.Document(b"x", "image/png", "front.png", extra=[ex.Document(b"y", "image/png", "back.png")])
    out = await ex.OpenAIVisionExtractor().extract(doc, CARD, reference_date=REF, settings=get_settings(), ctx=CTX)
    assert calls == ["front.png", "back.png"]
    assert out.fields["name"].value == "Asha Rao" and out.fields["address"].value == "12 MG Road"


@pytest.mark.asyncio
async def test_clairic_is_refused_until_cloudflare_is_on_the_register(monkeypatch):
    cfg = get_settings().model_copy(update={"clairic_account_id": "acc", "clairic_api_token": "tok", "clairic_vendor_approved": False})
    extractor = ex.ClairicExtractor()
    assert "register" in (extractor.available(cfg) or "")
    with pytest.raises(ex.ExtractionFailed):
        await extractor.extract(ex.Document(_png(), "image/png", "c.png"), CARD, reference_date=REF, settings=cfg, ctx=CTX)
    assert "cloudflare" not in ai_gateway.APPROVED_AI_VENDORS


@pytest.mark.asyncio
async def test_long_pdf_is_split_into_requests_and_merged(monkeypatch):
    from pypdf import PdfWriter

    writer = PdfWriter()
    for _ in range(9):
        writer.add_blank_page(200, 200)
    out = io.BytesIO()
    writer.write(out)
    calls = []

    async def fake_run(body, settings):
        calls.append(body)
        n = len(calls)
        return {"answers": {"document_no": {"type": "text", "value": f"INV-{n}", "confidence": 0.5 + n / 10},
                            "lines": {"type": "list", "value": [{"description": f"row {n}", "qty": 1, "rate": 5}]}}}

    cfg = get_settings().model_copy(update={"clairic_account_id": "a", "clairic_api_token": "t", "clairic_vendor_approved": True,
                                            "clairic_max_pages_per_request": 4})
    monkeypatch.setattr(ai_gateway, "clairic_run", fake_run)
    got = await ex.ClairicExtractor().extract(ex.Document(out.getvalue(), "application/pdf", "b.pdf"), PURCHASE_INVOICE,
                                              reference_date=REF, settings=cfg, ctx=CTX)
    assert len(calls) == 3 and all("documents" in c for c in calls)  # 4 + 4 + 1 pages
    assert [ln["description"] for ln in got.lines] == ["row 1", "row 2", "row 3"]
    assert got.fields["document_no"].value == "INV-3"  # the most confident answer


# --- OpenAI path and the chain ---------------------------------------------------------------


def test_openai_reply_without_confidence_is_still_usable():
    cfg = get_settings()
    got = ex.parse_openai({"name": {"value": "Asha", "confidence": 0.9}, "company": "Acme", "email": {"value": " "}}, CARD, cfg)
    assert got.fields["name"].confidence == 0.9
    assert got.fields["company"].value == "Acme" and got.fields["company"].confidence is None
    assert got.fields["email"].value is None


class _Fake:
    def __init__(self, name, result=None, error=None, why_not=None):
        self.name, self._result, self._error, self._why = name, result, error, why_not
        self.calls = 0

    def available(self, settings):
        return self._why

    async def extract(self, doc, schema, **kw):
        self.calls += 1
        if self._error:
            raise ex.ExtractionFailed(self._error)
        return self._result


def _ext(provider, name="Asha", lines=()):
    return ex.Extraction({"name": ex.FieldResult(name, 0.9)}, list(lines), provider)


async def _chain(schema, fakes, order="clairic,openai"):
    cfg = get_settings().model_copy(update={"capture_provider_order": order})
    return await ex.run_chain(ex.Document(b"x", "image/png", "c.png"), schema, reference_date=REF, settings=cfg, ctx=CTX,
                              extractors={f.name: f for f in fakes})


@pytest.mark.asyncio
async def test_chain_falls_back_when_the_first_reader_fails():
    first, second = _Fake("clairic", error="Clairic timed out."), _Fake("openai", _ext("openai"))
    res = await _chain(CARD, [first, second])
    assert res.extraction.provider == "openai"
    assert [a["ok"] for a in res.attempts] == [False, True] and "timed out" in res.attempts[0]["error"]


@pytest.mark.asyncio
async def test_chain_skips_an_unavailable_reader_and_stops_at_the_first_success():
    skipped, ok, never = _Fake("clairic", why_not="not configured"), _Fake("openai", _ext("openai")), _Fake("third")
    res = await _chain(CARD, [skipped, ok, never], order="clairic,openai,third")
    assert res.attempts[0]["skipped"] and skipped.calls == 0 and never.calls == 0


@pytest.mark.asyncio
async def test_both_readers_failing_leaves_nothing_but_the_reasons():
    res = await _chain(CARD, [_Fake("clairic", error="down"), _Fake("openai", why_not="OCR_API_KEY is not set")])
    assert res.extraction is None and len(res.attempts) == 2


@pytest.mark.asyncio
async def test_invoice_with_no_rows_is_topped_up_from_the_next_reader():
    header_only = ex.Extraction({"party_name": ex.FieldResult("Shree", 0.9), "document_no": ex.FieldResult(None)}, [], "clairic")
    rows = ex.Extraction({"party_name": ex.FieldResult("SHREE TRADERS", 0.6), "document_no": ex.FieldResult("B-7", 0.7)},
                         [{"description": "Cement", "qty": "2"}], "openai")
    res = await _chain(PURCHASE_INVOICE, [_Fake("clairic", header_only), _Fake("openai", rows)])
    got = res.extraction
    assert got.provider == "clairic" and got.lines[0]["description"] == "Cement"
    assert got.fields["party_name"].value == "Shree" and got.fields["document_no"].value == "B-7"


# --- images and PDFs -------------------------------------------------------------------------


def test_phone_photo_is_shrunk_under_the_limit_and_rotated_upright():
    import random
    from PIL import Image

    random.seed(1)
    img = Image.effect_noise((3000, 4000), 90).convert("RGB")  # noisy: does not compress well
    exif = Image.Exif()
    exif[0x0112] = 6  # stored sideways
    out = io.BytesIO()
    img.save(out, format="JPEG", quality=98, exif=exif)
    raw = out.getvalue()
    assert len(raw) > 4 * 1024 * 1024
    data, ctype = shrink_image(raw, "image/jpeg", max_bytes=4 * 1024 * 1024)
    assert ctype == "image/jpeg" and len(data) <= 4 * 1024 * 1024
    shrunk = Image.open(io.BytesIO(data))
    assert max(shrunk.size) <= 2400 and shrunk.width > shrunk.height  # 3000x4000 rotated to landscape


def test_small_clean_image_is_sent_untouched():
    raw = _png()
    assert shrink_image(raw, "image/png", max_bytes=4 * 1024 * 1024) == (raw, "image/png")


def test_unreadable_image_and_encrypted_pdf_are_refused_with_a_reason():
    from pypdf import PdfWriter
    from app.core.exceptions import ValidationError

    with pytest.raises(ValidationError):
        shrink_image(b"not an image", "image/jpeg", max_bytes=1000)
    w = PdfWriter()
    w.add_blank_page(100, 100)
    w.encrypt("secret")
    buf = io.BytesIO()
    w.write(buf)
    with pytest.raises(ValidationError) as err:
        prepare_pages(buf.getvalue(), "application/pdf", pages_per_request=4, max_pdf_pages=12, max_bytes=4 * 1024 * 1024)
    assert err.value.code == "capture_pdf_encrypted"


def test_phone_and_email_keys_make_formatting_irrelevant():
    assert phone_key("+91 98765-43210") == phone_key("098765 43210") == "9876543210"
    assert phone_key("12") is None
    assert email_key(" Asha@Acme.IN ") == "asha@acme.in"
