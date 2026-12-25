"""Extractors: turn a stored upload into field values with a confidence each.

``Extractor`` is the plan's section 4.4 interface, narrowed to what the app needs: the uploader
names the kind of document, so there is no classify step. Two implementations:

* :class:`ClairicExtractor` - typed fields in, ``value`` + ``confidence`` out. In preview, so never
  the only path.
* :class:`OpenAIVisionExtractor` - the existing OpenAI-compatible chat path in ``app/services/ocr.py``,
  asked for the same schema. It is the fallback and, until the bake-off shows Clairic's ``list``
  type returns rows, the source of invoice line items.

Both run behind ``app/services/ai_gateway.py``. Nothing here logs what was read.
"""

from __future__ import annotations

import asyncio
import base64
import uuid
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Protocol

from app.core.config import Settings
from app.core.exceptions import ValidationError
from app.core.logging import get_logger
from app.services import ai_gateway, ocr
from app.services.capture.images import prepare_pages
from app.services.capture.schemas import LINE_PROPERTIES, DocTypeSchema, FieldDef

logger = get_logger(__name__)


class ExtractionFailed(Exception):
    """This extractor could not read the document; the message is safe to show a user."""


@dataclass(slots=True)
class Document:
    """The main file, and any further pages of the same document (the back of a card, page 2 of a bill)."""

    raw: bytes
    content_type: str
    file_name: str
    extra: list["Document"] = field(default_factory=list)

    @property
    def all_parts(self) -> list["Document"]:
        return [self, *self.extra]


@dataclass(slots=True)
class FieldResult:
    value: Any
    confidence: float | None = None  # 0-1; None = the provider gave none
    p_null: float | None = None


@dataclass(slots=True)
class Extraction:
    fields: dict[str, FieldResult]
    lines: list[dict[str, Any]]
    provider: str
    model: str | None = None
    usage: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class CallContext:
    """Who the call is for; the gateway audits a refused Tier-3 attempt against it."""

    company_id: uuid.UUID
    user_id: uuid.UUID | None
    capture_id: uuid.UUID


class Extractor(Protocol):
    name: str

    def available(self, settings: Settings) -> str | None:
        """None when usable, otherwise why not (shown in the capture's attempt log)."""

    async def extract(
        self, doc: Document, schema: DocTypeSchema, *, reference_date: date, settings: Settings, ctx: CallContext
    ) -> Extraction: ...


def _number(value: Any) -> str | None:
    dec = ocr._to_decimal(value)  # noqa: SLF001 - the one shared number parser
    return None if dec is None else format(dec.normalize() if dec == dec.to_integral() else dec, "f")


def _text(value: Any) -> str | None:
    if value is None:
        return None
    out = str(value).strip()
    return out or None


def _date(value: Any) -> str | None:
    text = _text(value)
    if text is None:
        return None
    try:
        return date.fromisoformat(text[:10]).isoformat()
    except ValueError:
        return None


def _coerce(defn: FieldDef, value: Any) -> Any:
    if defn.type == "number":
        return _number(value)
    if defn.type == "date":
        return _date(value)
    return _text(value)


def _clean_line(raw: dict[str, Any]) -> dict[str, Any] | None:
    description = _text(raw.get("description") or raw.get("item_name"))
    code = _text(raw.get("item_code"))
    if not description and not code:
        return None
    return {
        "description": description, "item_code": code, "hsn_sac_code": _text(raw.get("hsn_sac_code")),
        "qty": _number(raw.get("qty")), "uom": _text(raw.get("uom")), "rate": _number(raw.get("rate")),
        "amount": _number(raw.get("amount")),
        "confidence": raw.get("confidence") if isinstance(raw.get("confidence"), (int, float)) else None,
    }


# ----------------------------------------------------------------------------- Clairic


def clairic_fields(schema: DocTypeSchema) -> dict[str, dict[str, Any]]:
    """The schema as Clairic ``fields``."""
    out: dict[str, dict[str, Any]] = {}
    for f in schema.fields:
        if f.type == "lines":
            out[f.name] = {
                "type": "list", "instructions": f.instructions, "max_items": 100,
                "items": {"type": "object", "properties": {n: {"type": t} for n, t in LINE_PROPERTIES}},
            }
            continue
        spec: dict[str, Any] = {"type": f.type, "nullable": True}
        if f.instructions:
            spec["instructions"] = f.instructions
        if f.type == "text" and f.pattern:
            spec["pattern"] = f.pattern
        if f.type == "number" and f.decimals is not None:
            spec["decimals"] = f.decimals
        out[f.name] = spec
    return out


def _confidence(answer: dict[str, Any]) -> float | None:
    conf = answer.get("confidence")
    return float(conf) if isinstance(conf, (int, float)) and not isinstance(conf, bool) else None


def parse_clairic(data: dict[str, Any], schema: DocTypeSchema) -> Extraction:
    answers = data["answers"]
    fields: dict[str, FieldResult] = {}
    lines: list[dict[str, Any]] = []
    for f in schema.fields:
        answer = answers.get(f.name)
        if not isinstance(answer, dict):
            continue
        if f.type == "lines":
            value = answer.get("value")
            confs = answer.get("confidences") if isinstance(answer.get("confidences"), list) else []
            for i, row in enumerate(value if isinstance(value, list) else []):
                if isinstance(row, dict):
                    cleaned = _clean_line({**row, "confidence": confs[i] if i < len(confs) else _confidence(answer)})
                    if cleaned:
                        lines.append(cleaned)
            continue
        p_null = answer.get("p_null")
        fields[f.name] = FieldResult(
            _coerce(f, answer.get("value")), _confidence(answer),
            float(p_null) if isinstance(p_null, (int, float)) else None,
        )
    usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    warnings = ["Clairic marked some answers incomplete; check the highlighted fields."] if data.get("truncated") else []
    return Extraction(fields, lines, "clairic", str(data.get("model") or "clairic"), usage, warnings)


def merge_extractions(parts: list[Extraction]) -> Extraction:
    """Several requests for one document (a long PDF): per field the most confident non-empty answer;
    rows are concatenated in page order."""
    if len(parts) == 1:
        return parts[0]
    merged: dict[str, FieldResult] = {}
    for part in parts:
        for name, res in part.fields.items():
            cur = merged.get(name)
            if cur is None or (res.value is not None and (cur.value is None or (res.confidence or 0) > (cur.confidence or 0))):
                merged[name] = res
    usage = {k: sum(p.usage.get(k, 0) for p in parts if isinstance(p.usage.get(k), int)) for k in ("input_tokens", "passes")}
    return Extraction(merged, [row for p in parts for row in p.lines], parts[0].provider, parts[0].model, usage,
                      [w for p in parts for w in p.warnings])


def request_batches(pages: list[Any], per_request: int) -> list[list[Any]]:
    """Photos of one document go in one request, so the reader sees both sides of a card together
    (up to the per-request cap); a PDF run is a request of its own."""
    batches: list[list[Any]] = []
    images: list[Any] = []
    for pg in pages:
        if pg.is_pdf:
            if images:  # keep the pages in the order they were given
                batches.append(images)
                images = []
            batches.append([pg])
            continue
        images.append(pg)
        if len(images) >= max(1, per_request):
            batches.append(images)
            images = []
    if images:
        batches.append(images)
    return batches


class ClairicExtractor:
    name = "clairic"

    def available(self, settings: Settings) -> str | None:
        if not (settings.clairic_account_id.strip() and settings.clairic_api_token.strip()):
            return "Clairic is not configured"
        if not ai_gateway.vendor_approved("cloudflare", settings):
            return "Cloudflare is not on the AI vendor register (CLAIRIC_VENDOR_APPROVED)"
        return None

    async def extract(
        self, doc: Document, schema: DocTypeSchema, *, reference_date: date, settings: Settings, ctx: CallContext
    ) -> Extraction:
        try:
            await ai_gateway.check_call(
                vendor="cloudflare", sensitivity=schema.sensitivity, doctype="Document Capture",
                document_id=ctx.capture_id, user_id=ctx.user_id, company_id=ctx.company_id, settings=settings,
            )
            pages = []
            for part in doc.all_parts:
                pages += await asyncio.to_thread(
                    prepare_pages, part.raw, part.content_type,
                    pages_per_request=settings.clairic_max_pages_per_request,
                    max_pdf_pages=settings.capture_max_pdf_pages, max_bytes=settings.clairic_max_image_bytes,
                )
            fields = clairic_fields(schema)
            parts: list[Extraction] = []
            for batch in request_batches(pages, settings.clairic_max_pages_per_request):
                media = [{"content_type": pg.content_type, "base64": base64.b64encode(pg.data).decode("ascii")} for pg in batch]
                body: dict[str, Any] = {
                    "fields": fields, "reference_date": reference_date.isoformat(),
                    "documents" if batch[0].is_pdf else "images": media,
                }
                parts.append(parse_clairic(await ai_gateway.clairic_run(body, settings), schema))
        except (ai_gateway.AIGatewayRefusedError, ai_gateway.ClairicError) as exc:
            raise ExtractionFailed(str(exc)) from exc
        except ValidationError as exc:
            raise ExtractionFailed(exc.detail) from exc
        return merge_extractions(parts)


# ----------------------------------------------------------------------------- OpenAI-compatible


def openai_prompt(schema: DocTypeSchema, reference_date: date) -> str:
    rows = "\n".join(
        f'  "{f.name}": {{"value": <{f.type}|null>, "confidence": <0-1>}},  // {f.instructions}'
        for f in schema.fields if f.type != "lines"
    )
    lines = ""
    if any(f.type == "lines" for f in schema.fields):
        props = ", ".join(f'"{n}": <{t}|null>' for n, t in LINE_PROPERTIES)
        lines = (f'\n  "lines": [{{{props}, "confidence": <0-1>}}]  // one entry per item row; skip headers, '
                 "tax-summary, round-off and total rows; item_code is a printed SKU, never an HSN/SAC")
    return (
        f"Read this {schema.label.lower()} and return ONLY valid JSON (no markdown) of this shape:\n{{\n{rows}{lines}\n}}\n"
        "Rules: use null when a value is not printed; never guess. confidence is your honest 0-1 estimate that "
        "the value is exactly what is printed. Dates as YYYY-MM-DD; today is "
        f"{reference_date.isoformat()} (use it only to complete a date printed without a year). "
        "Numbers are plain digits with a decimal point, no currency symbols or thousands separators."
    )


class OpenAIVisionExtractor:
    name = "openai"

    def available(self, settings: Settings) -> str | None:
        return None if ocr.ocr_status(settings).configured else "OCR_API_KEY is not set"

    async def extract(
        self, doc: Document, schema: DocTypeSchema, *, reference_date: date, settings: Settings, ctx: CallContext
    ) -> Extraction:
        """One call per file (the chat API takes one image here); the answers are merged like pages of a PDF."""
        parts = [
            await self._extract_one(part, schema, reference_date=reference_date, settings=settings, ctx=ctx)
            for part in doc.all_parts
        ]
        return merge_extractions(parts)

    async def _extract_one(
        self, doc: Document, schema: DocTypeSchema, *, reference_date: date, settings: Settings, ctx: CallContext
    ) -> Extraction:
        try:
            raw, mime = doc.raw, doc.content_type
            if mime != "application/pdf":
                raw, mime = await asyncio.to_thread(
                    _shrink_for_chat, raw, mime, settings.ocr_max_bytes
                )
            elif len(raw) > settings.ocr_max_bytes:
                raise ExtractionFailed("That PDF is too large to read.")
            messages = [{"role": "user", "content": ocr.user_content(
                mime, base64.b64encode(raw).decode("ascii"), doc.file_name, openai_prompt(schema, reference_date))}]
            complete = ai_gateway.gated(
                ocr.openai_complete, vendor=(settings.ocr_provider or "").strip().lower(),
                sensitivity=schema.sensitivity, doctype="Document Capture", document_id=ctx.capture_id,
                user_id=ctx.user_id, company_id=ctx.company_id,
            )
            payload = ocr.parse_model_json(await complete(messages, settings))
        except ai_gateway.AIGatewayRefusedError as exc:
            raise ExtractionFailed(str(exc)) from exc
        except ValidationError as exc:
            raise ExtractionFailed(exc.detail) from exc
        return parse_openai(payload, schema, settings)


def _shrink_for_chat(raw: bytes, mime: str, max_bytes: int) -> tuple[bytes, str]:
    from app.services.capture.images import shrink_image  # noqa: PLC0415

    return shrink_image(raw, mime, max_bytes=max_bytes)


def parse_openai(payload: dict[str, Any], schema: DocTypeSchema, settings: Settings) -> Extraction:
    fields: dict[str, FieldResult] = {}
    for f in schema.fields:
        if f.type == "lines":
            continue
        answer = payload.get(f.name)
        if isinstance(answer, dict):
            value, conf = answer.get("value"), answer.get("confidence")
        else:  # a model that ignored the {value, confidence} shape
            value, conf = answer, None
        fields[f.name] = FieldResult(
            _coerce(f, value),
            float(conf) if isinstance(conf, (int, float)) and not isinstance(conf, bool) and 0 <= conf <= 1 else None,
        )
    lines = [c for raw in (payload.get("lines") or []) if isinstance(raw, dict) and (c := _clean_line(raw))]
    return Extraction(fields, lines, "openai", settings.ocr_model,
                      warnings=["Confidence from this reader is its own estimate, not a measured score."])


EXTRACTORS: dict[str, Extractor] = {"clairic": ClairicExtractor(), "openai": OpenAIVisionExtractor()}


# ----------------------------------------------------------------------------- the chain


@dataclass(slots=True)
class ChainResult:
    extraction: Extraction | None
    attempts: list[dict[str, Any]]


def _has_content(ex: Extraction) -> bool:
    return bool(ex.lines) or any(r.value is not None for r in ex.fields.values())


async def run_chain(
    doc: Document, schema: DocTypeSchema, *, reference_date: date, settings: Settings, ctx: CallContext,
    extractors: dict[str, Extractor] | None = None,
) -> ChainResult:
    """Try each configured extractor in order; the first that reads something wins.

    An invoice whose winner returned no rows is topped up from the next extractor: Clairic's ``list``
    type is unverified for tables, and a bill with no lines cannot become a draft.
    """
    registry = extractors or EXTRACTORS
    order = [n.strip() for n in settings.capture_provider_order.split(",") if n.strip()]
    wants_lines = schema.get("lines") is not None
    attempts: list[dict[str, Any]] = []
    result: Extraction | None = None
    for name in order:
        extractor = registry.get(name)
        if extractor is None:
            continue
        if result is not None and not (wants_lines and not result.lines):
            break
        why_not = extractor.available(settings)
        if why_not:
            attempts.append({"provider": name, "ok": False, "skipped": True, "error": why_not})
            continue
        try:
            got = await extractor.extract(doc, schema, reference_date=reference_date, settings=settings, ctx=ctx)
        except ExtractionFailed as exc:
            attempts.append({"provider": name, "ok": False, "error": str(exc)})
            continue
        except Exception:  # noqa: BLE001 - one bad provider must not lose the upload
            logger.exception("capture_extractor_crashed", provider=name)
            attempts.append({"provider": name, "ok": False, "error": "The reader failed unexpectedly."})
            continue
        if not _has_content(got):
            attempts.append({"provider": name, "ok": False, "error": "Nothing could be read from this file."})
            continue
        attempts.append({"provider": name, "ok": True, "usage": got.usage})
        if result is None:
            result = got
        else:  # topping up rows (and any blank header field) from a second reader
            result.lines = got.lines
            for fname, res in got.fields.items():
                cur = result.fields.get(fname)
                if cur is None or cur.value is None:
                    result.fields[fname] = res
            result.warnings += got.warnings + [f"Line items were read by {got.provider}."]
    return ChainResult(result, attempts)


__all__ = ["CallContext", "ClairicExtractor", "Document", "Extraction", "ExtractionFailed", "Extractor",
           "FieldResult", "OpenAIVisionExtractor", "run_chain"]
