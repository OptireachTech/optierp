"""Supplier bills and sales invoice copies: match the party and items, validate, approve into a draft.

Approval only ever creates a *draft* through the same create services the screens use, so GST,
credit-limit and period rules apply exactly as for a document typed by hand. Nothing is submitted.
"""

from __future__ import annotations

import re
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError, PermissionDeniedError, ValidationError
from app.core.gst_states import gstin_problem
from app.core.permissions import has_permission
from app.core.security import CurrentUser
from app.models.accounts.invoicing import PurchaseInvoice, SalesInvoice
from app.models.attachments import Attachment
from app.models.buying import Supplier
from app.models.capture import DocumentCapture
from app.models.core import Company
from app.models.selling import Customer
from app.schemas.accounts.common import InvoiceItemIn
from app.schemas.accounts.invoicing import PurchaseInvoiceCreate, SalesInvoiceCreate
from app.schemas.capture import (
    ApproveResult, CaptureApprove, CheckOut, InvoiceReview, ValidationOut,
)
from app.services import ocr
from app.services.accounts_common import get_customer, get_supplier
from app.services.audit import log_audit
from app.services.capture import parties
from app.services.capture.extractors import _clean_line
from app.services.capture.schemas import DocTypeSchema
from app.services.purchase_invoice import create_purchase_invoice
from app.services.sales_invoice import create_sales_invoice

DOCTYPE = "Document Capture"
ROUNDING = Decimal("1.00")  # printed totals are rounded to the rupee; allow that much drift


def _dec(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value))
    except InvalidOperation:
        return None


def _fv(cap: DocumentCapture, name: str) -> Any:
    return ((cap.extracted or {}).get("fields", {}).get(name) or {}).get("value")


# --------------------------------------------------------------------------- lines and parties


def clean_lines(raw: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for row in raw:
        cleaned = _clean_line(row)
        if cleaned is None:
            raise ValidationError("Each line needs a description or an item code", field="lines")
        cleaned["confidence"], cleaned["edited"] = 1.0, True
        out.append(cleaned)
    return out


async def match_lines(db: AsyncSession, company_id: uuid.UUID, lines: list[dict[str, Any]]) -> None:
    """Attach the item-master match (exact code, exact name, then fuzzy) to each row."""
    catalog = await ocr._load_catalog(db, company_id)  # noqa: SLF001 - the same catalogue OCR matches against
    for line in lines:
        hit, score = ocr.match_catalog_item(line.get("item_code"), line.get("description") or "", catalog)
        line["matched_item_code"] = hit.item_code if hit else None
        line["matched_item_name"] = hit.item_name if hit else None
        line["match_confidence"] = score if hit else 0


async def get_party(db: AsyncSession, party_type: str, party_id: uuid.UUID, company_id: uuid.UUID):
    return await (get_customer if party_type == "customer" else get_supplier)(db, party_id, company_id)


async def after_extraction(db: AsyncSession, cap: DocumentCapture, extracted: dict[str, Any], schema: DocTypeSchema) -> None:
    await match_lines(db, cap.company_id, extracted["lines"])
    fields = extracted["fields"]
    hints = await parties.candidates(
        db, cap.company_id, schema.party, name=(fields.get("party_name") or {}).get("value"),  # type: ignore[arg-type]
        gstin=(fields.get("party_gstin") or {}).get("value"),
    )
    top = hints[0] if hints else None
    # Only a certain match is pre-selected (the GSTIN, or the one exact name); a fuzzy one is offered.
    if top and (("gstin" in top.matched_on) or (parties.norm_name(top.name) == parties.norm_name(
            (fields.get("party_name") or {}).get("value")) and len(hints) == 1)):
        cap.party_id = top.id


# --------------------------------------------------------------------------- review

def _norm(name: str | None) -> str:
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


async def _is_own_company(db: AsyncSession, cap: DocumentCapture, name: str | None) -> bool:
    """The other party on a bill can never be our own company. Readers sometimes pick the 'bill to' name."""
    own = await db.scalar(select(Company.company_name).where(Company.id == cap.company_id))
    return bool(name) and _norm(own) == _norm(name)



async def review(db: AsyncSession, cap: DocumentCapture) -> InvoiceReview:
    party_type = "supplier" if cap.kind == "purchase_invoice" else "customer"
    name = _fv(cap, "party_name")
    if await _is_own_company(db, cap, name):
        name = None  # never offer to create our own company as the supplier or customer
    hints = await parties.candidates(db, cap.company_id, party_type, name=name, gstin=_fv(cap, "party_gstin"))
    twin = None
    if cap.file_sha256:
        twin = await db.scalar(select(DocumentCapture.id).where(
            DocumentCapture.company_id == cap.company_id, DocumentCapture.file_sha256 == cap.file_sha256,
            DocumentCapture.kind == cap.kind, DocumentCapture.id != cap.id, DocumentCapture.status != "rejected",
            DocumentCapture.creation < cap.creation,
        ).order_by(DocumentCapture.creation).limit(1))
    return InvoiceReview(party_type=party_type, party_id=cap.party_id, party_candidates=hints,
                         create_party_name=name, possible_duplicate_of=twin)


# --------------------------------------------------------------------------- validation


def _check(key: str, status: str, message: str, field: str | None = None, candidates: list | None = None) -> CheckOut:
    return CheckOut(key=key, status=status, message=message, field=field, candidates=candidates)  # type: ignore[arg-type]


async def run_checks(db: AsyncSession, cap: DocumentCapture) -> list[CheckOut]:
    party_type = "supplier" if cap.kind == "purchase_invoice" else "customer"
    checks: list[CheckOut] = []
    lines = (cap.extracted or {}).get("lines") or []

    # Party
    if await _is_own_company(db, cap, _fv(cap, "party_name")):
        who = "seller" if party_type == "supplier" else "buyer"
        checks.append(_check(
            "party_is_us", "fail",
            f"The name read as the {who} is your own company. Correct the party to the {who}'s name.", "party_name"))
    party = None
    if cap.party_id:
        party = await db.get(Supplier if party_type == "supplier" else Customer, cap.party_id)
        if party is not None and party.company_id != cap.company_id:
            party = None
    if party is not None:
        pname = party.supplier_name if party_type == "supplier" else party.customer_name
        checks.append(_check("party_match", "pass", f"{party_type.title()}: {pname}", "party_id"))
    else:
        hints = await parties.candidates(db, cap.company_id, party_type, name=_fv(cap, "party_name"),
                                         gstin=_fv(cap, "party_gstin"), limit=3)
        checks.append(_check(
            "party_match", "fail",
            f"Choose the {party_type}, or create it from this document.", "party_id",
            [h.model_dump(mode="json") for h in hints] or None,
        ))

    # GSTIN
    gstin = (_fv(cap, "party_gstin") or "").strip().upper()
    if gstin:
        problem = gstin_problem(gstin)
        if problem:
            checks.append(_check("gstin_valid", "warn", f"GSTIN {gstin}: {problem}.", "party_gstin"))
        else:
            checks.append(_check("gstin_valid", "pass", "GSTIN is well formed.", "party_gstin"))
        master = (party.tax_id or "").strip().upper() if party is not None else ""
        if master and master != gstin:
            checks.append(_check("gstin_matches_party", "warn",
                                 f"The document shows {gstin}, the {party_type} on file has {master}.", "party_gstin"))
    else:
        checks.append(_check("gstin_valid", "info", "No GSTIN was read from this document.", "party_gstin"))

    # Lines
    if not lines:
        checks.append(_check("lines_present", "fail", "No line items. Add at least one line.", "lines"))
    else:
        unpriced = sum(1 for ln in lines if _dec(ln.get("rate")) is None and _dec(ln.get("amount")) is None)
        checks.append(_check("lines_present", "pass", f"{len(lines)} line(s).", "lines"))
        if unpriced:
            checks.append(_check("lines_priced", "warn", f"{unpriced} line(s) have no rate or amount and will be 0.", "lines"))
        unmatched = sum(1 for ln in lines if not ln.get("matched_item_code"))
        if unmatched:
            checks.append(_check("items_matched", "info",
                                 f"{unmatched} line(s) are not in your item master and will be free-text lines.", "lines"))

    # Totals
    subtotal, grand = _dec(_fv(cap, "subtotal")), _dec(_fv(cap, "grand_total"))
    tax = sum((_dec(_fv(cap, n)) or Decimal(0) for n in ("cgst", "sgst", "igst")), Decimal(0))
    amounts = [_dec(ln.get("amount")) if _dec(ln.get("amount")) is not None else
               (_dec(ln.get("qty")) or Decimal(1)) * _dec(ln.get("rate")) if _dec(ln.get("rate")) is not None else None
               for ln in lines]
    if lines and subtotal is not None and None not in amounts:
        diff = abs(sum(amounts, Decimal(0)) - subtotal)  # type: ignore[arg-type]
        checks.append(_check("lines_total", "pass" if diff <= ROUNDING else "warn",
                             "Lines add up to the taxable total." if diff <= ROUNDING else
                             f"Lines add up to {sum(amounts, Decimal(0)):,.2f} but the taxable total is {subtotal:,.2f}.",  # type: ignore[arg-type]
                             "subtotal"))
    if subtotal is not None and grand is not None:
        diff = abs(subtotal + tax - grand)
        checks.append(_check("grand_total", "pass" if diff <= ROUNDING * 2 else "warn",
                             "Taxable total plus GST equals the grand total." if diff <= ROUNDING * 2 else
                             f"{subtotal:,.2f} + GST {tax:,.2f} is not {grand:,.2f} (off by {diff:,.2f}).", "grand_total"))
    elif grand is None:
        checks.append(_check("grand_total", "info", "No grand total was read, so totals could not be checked.", "grand_total"))
    irn = (_fv(cap, "irn") or "").strip()
    if irn and len(irn) != 64:
        checks.append(_check("irn_length", "warn", f"An IRN has 64 characters; this has {len(irn)}.", "irn"))

    # Duplicate bill number (purchases: the supplier's number is the identity of the bill)
    number = (_fv(cap, "document_no") or "").strip()
    if cap.kind == "purchase_invoice":
        if not number:
            checks.append(_check("duplicate_bill", "warn", "No bill number was read, so a duplicate cannot be ruled out.", "document_no"))
        elif party is not None:
            existing = await db.scalar(select(PurchaseInvoice.name).where(
                PurchaseInvoice.company_id == cap.company_id, PurchaseInvoice.supplier_id == party.id,
                func.lower(func.trim(PurchaseInvoice.bill_no)) == number.lower(), PurchaseInvoice.docstatus != 2,
            ).limit(1))
            checks.append(_check("duplicate_bill", "fail" if existing else "pass",
                                 f"Bill {number} from this supplier is already recorded as {existing}." if existing
                                 else f"Bill {number} has not been entered before.", "document_no"))
    return checks


async def validate(db: AsyncSession, cap: DocumentCapture) -> ValidationOut:
    checks = await run_checks(db, cap)
    out = ValidationOut(ok=not any(c.status == "fail" for c in checks), checks=checks, checked_at=datetime.now(timezone.utc))
    cap.validation = out.model_dump(mode="json")
    return out


# --------------------------------------------------------------------------- approval


def _items(cap: DocumentCapture, item_ids: dict[str, uuid.UUID]) -> list[InvoiceItemIn]:
    items = []
    for ln in (cap.extracted or {}).get("lines") or []:
        qty = _dec(ln.get("qty"))
        qty = qty if qty and qty > 0 else Decimal(1)
        rate = _dec(ln.get("rate"))
        if rate is None:
            amount = _dec(ln.get("amount"))
            rate = amount / qty if amount is not None else Decimal(0)
        text = (ln.get("description") or ln.get("item_code") or "Item").strip()
        code = ln.get("matched_item_code")
        hsn = re.sub(r"\D", "", ln.get("hsn_sac_code") or "")
        items.append(InvoiceItemIn(
            item_name=text[:140], description=text if len(text) > 140 else None, qty=qty,
            rate=max(rate, Decimal(0)), item_code=code, item_id=item_ids.get(code) if code else None,
            hsn_sac_code=hsn if 4 <= len(hsn) <= 8 else None,
        ))
    return items


async def _create_party(db: AsyncSession, cap: DocumentCapture, party_type: str, user: CurrentUser) -> uuid.UUID:
    name = (_fv(cap, "party_name") or "").strip()
    if not name:
        raise ValidationError("There is no name to create the party from. Enter it first.", field="party_name")
    if not await has_permission(db, user, party_type.title(), "create"):
        raise PermissionDeniedError(f"Insufficient permissions: requires 'create' on {party_type.title()}")
    model, col = (Supplier, Supplier.supplier_name) if party_type == "supplier" else (Customer, Customer.customer_name)
    if await db.scalar(select(model.id).where(model.company_id == cap.company_id, func.lower(col) == name.lower())):
        raise ValidationError(f"A {party_type} named '{name}' already exists. Pick it instead.", field="party_id",
                              code="ERR_PARTY_EXISTS")
    gstin = (_fv(cap, "party_gstin") or "").strip().upper() or None
    row = model(company_id=cap.company_id, owner=user.id, modified_by=user.id, tax_id=gstin,
                **({"supplier_name": name} if party_type == "supplier" else {"customer_name": name}))
    db.add(row)
    await db.flush()
    await log_audit(db, doctype=party_type.title(), document_id=row.id, action="INSERT", user_id=user.id,
                    company_id=cap.company_id, data_after={"source": "document capture"})
    return row.id


async def approve(db: AsyncSession, cap: DocumentCapture, body: CaptureApprove, user: CurrentUser) -> ApproveResult:
    from app.services.capture import service  # noqa: PLC0415

    assert user.company_id is not None
    if cap.status == "approved":
        raise ConflictError(f"Already approved: {cap.target_doctype} was created from it.", code="ERR_CAPTURE_APPROVED")
    service._require_editable(cap)  # noqa: SLF001
    schema = service.schema_of(cap)
    assert schema.target_doctype and schema.party
    if not await has_permission(db, user, schema.target_doctype, "create"):
        raise PermissionDeniedError(f"Insufficient permissions: requires 'create' on {schema.target_doctype}")

    party_created = False
    if body.party_id:
        await get_party(db, schema.party, body.party_id, user.company_id)
        cap.party_id = body.party_id
    elif body.create_party and cap.party_id is None:
        cap.party_id = await _create_party(db, cap, schema.party, user)
        party_created = True
    marker = f"[capture {cap.id}]"  # lets a crashed approval be recognised and finished, never repeated
    model = PurchaseInvoice if cap.kind == "purchase_invoice" else SalesInvoice
    doc = await db.scalar(select(model).where(model.company_id == user.company_id, model.remarks.like(f"%{marker}"))
                          .order_by(model.creation).limit(1))
    result = await validate(db, cap) if doc is None else None  # a draft already made would trip its own duplicate check
    if result is not None and not result.ok:
        await db.rollback()  # drops a party created a moment ago: nothing is half done
        raise ValidationError("; ".join(c.message for c in result.checks if c.status == "fail"),
                              code="ERR_CAPTURE_INVALID")

    codes = {ln["matched_item_code"] for ln in (cap.extracted or {}).get("lines") or [] if ln.get("matched_item_code")}
    item_ids = await service.known_item_ids(db, user.company_id, codes)
    doc_date = None
    try:
        doc_date = date.fromisoformat(_fv(cap, "document_date")) if _fv(cap, "document_date") else None
    except ValueError:
        pass
    posting = body.posting_date or doc_date or cap.reference_date
    number = (_fv(cap, "document_no") or "").strip() or None
    remarks = f"Captured from {cap.file_name}" + (f" (document no. {number})" if number else "") + f" {marker}"
    try:
        if doc is not None:
            pass  # the draft was made by an approval that died before it could mark the capture
        elif cap.kind == "purchase_invoice":
            doc = await create_purchase_invoice(db, PurchaseInvoiceCreate(
                supplier_id=cap.party_id, posting_date=posting, bill_no=number, bill_date=doc_date,
                remarks=remarks, items=_items(cap, item_ids)), user)
        else:
            doc = await create_sales_invoice(db, SalesInvoiceCreate(
                customer_id=cap.party_id, posting_date=posting, remarks=remarks, items=_items(cap, item_ids)), user)
    except Exception:
        await db.rollback()
        raise

    cap = await service.get_capture(db, cap.id, user.company_id)  # the service committed; reload cleanly
    cap.status, cap.target_doctype, cap.target_id = "approved", schema.target_doctype, doc.id
    cap.approved_at, cap.modified_by = datetime.now(timezone.utc), user.id
    if cap.attachment_id and (att := await db.get(Attachment, cap.attachment_id)) is not None:
        att.reference_doctype, att.reference_id = schema.target_doctype, doc.id  # the scan opens from the invoice
    for extra_id in cap.extra_attachment_ids or []:
        if (extra_att := await db.get(Attachment, uuid.UUID(extra_id))) is not None:
            extra_att.reference_doctype, extra_att.reference_id = schema.target_doctype, doc.id
    await log_audit(db, doctype=DOCTYPE, document_id=cap.id, action="UPDATE", user_id=user.id, company_id=user.company_id,
                    data_after={"status": "approved", "target_doctype": schema.target_doctype, "target_id": str(doc.id)})
    await db.commit()

    warnings: list[str] = []
    grand = _dec(_fv(cap, "grand_total"))
    drafted = _dec(getattr(doc, "grand_total", None))
    if grand is not None and drafted is not None and abs(grand - drafted) > ROUNDING * 2:
        warnings.append(f"The draft totals {drafted:,.2f} but the document shows {grand:,.2f}. GST on the draft follows "
                        "your tax settings; compare the two before submitting.")
    return ApproveResult(
        document_doctype=schema.target_doctype, document_id=doc.id, document_name=getattr(doc, "name", None),
        party_created=party_created, warnings=warnings,
        capture=await service.to_response(db, cap),
    )
